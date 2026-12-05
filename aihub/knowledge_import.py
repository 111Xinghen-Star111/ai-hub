"""Local documents, directories, bounded archives and portable resource packages."""
import json
import os
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from . import knowledge_content as content
from .knowledge import digest, dumps, ident, short


def empty():
    return {"items": [], "imported": 0, "unchanged": 0, "skipped": 0, "errors": []}


def report(result, pair):
    meta, change = pair
    result["items"].append(meta)
    result["unchanged" if change == "unchanged" else "imported"] += 1


def import_local(k, args):
    value = args.get("path")
    if not isinstance(value, str) or not value.strip() or value.startswith(("\\\\", "//")):
        raise ValueError("需要明确的本机文件或目录")
    path = Path(value).absolute()
    if any(content.sensitive_name(piece) for piece in path.parts):
        raise ValueError("不能导入凭据或受保护目录")
    if not path.exists() or any(content.is_link(x) for x in [path, *path.parents]):
        raise ValueError("路径不存在或包含链接")
    path = path.resolve()
    is_export = (k.data / "exports").resolve() in path.parents and path.is_file() and path.suffix.lower() == ".zip"
    if not is_export and (path == k.data or k.data in path.parents or path in k.data.parents):
        raise ValueError("不能把知识库数据目录或其上级目录作为导入来源")
    if path.is_file() and path.stat().st_size > content.MAX_BATCH:
        raise ValueError("文件过大")
    basekey = "local:" + digest(os.path.normcase(str(path)).encode())
    result = empty()
    options = {f: args[f] for f in ("category", "tags", "project", "type", "license", "author") if f in args}

    def add(name, raw):
        f = PurePosixPath(name)
        ext = f.suffix.lower()
        if ext not in content.EXTENSIONS:
            result["skipped"] += 1
            return
        meta = {**options, "title": f.stem, "filename": f.name, "ext": ext, "source": "local"}
        try:
            report(result, k.save(basekey + "/" + name, meta, raw))
        except (ValueError, OSError, KeyError, zipfile.BadZipFile) as exc:
            result["errors"].append(short(f.name + " · " + type(exc).__name__ + " " + str(exc), 260))

    if path.is_dir():
        count, size = 0, 0
        for current, dirs, files in os.walk(path, followlinks=False):
            base = Path(current)
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not content.sensitive_name(d)
                             and not content.is_link(base / d))
            for name in sorted(files):
                f = base / name
                count += 1
                if count > content.MAX_ENTRIES:
                    result["errors"].append("此批已达到文件数量上限")
                    return result
                if name.startswith(".") or content.sensitive_name(name) or content.is_link(f) or f.suffix.lower() not in content.EXTENSIONS:
                    result["skipped"] += 1
                    continue
                n = f.stat().st_size
                if n > content.MAX_FILE:
                    result["errors"].append(short(name, 160) + " · 文件超过单项限制")
                    continue
                if size + n > content.MAX_BATCH:
                    result["errors"].append("此批已达到文件总容量上限")
                    return result
                size += n
                if not f.resolve().is_relative_to(path):
                    raise ValueError("导入路径越界")
                add(f.relative_to(path).as_posix(), f.read_bytes())
    elif path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(path) as z:
                entries = content.archive_entries(z)
                if "manifest.json" in z.namelist():
                    manifest_raw = z.read("manifest.json")
                    manifest = json.loads(manifest_raw)
                    if isinstance(manifest, dict) and manifest.get("format") == "aihub-resources/1":
                        published = manifest.get("publication") == "dachuiai-2026-12-03"
                        if published:
                            trusted = Path(__file__).parent / "knowledge_seed" / "published-manifest.sha256"
                            if not trusted.is_file() or digest(manifest_raw) != trusted.read_text(encoding="ascii").strip():
                                raise ValueError("官方离线包的清单指纹不符")
                        return import_package(k, manifest, z.read, published=published)
                for e in entries:
                    add(e.filename, z.read(e))
        except zipfile.BadZipFile:
            raise ValueError("ZIP 损坏或格式有误") from None
    else:
        if path.suffix.lower() not in content.EXTENSIONS or path.stat().st_size > content.MAX_FILE:
            raise ValueError("不支持导入此文件")
        add(path.name, path.read_bytes())
    return result


def safe_origin(url):
    if not url:
        return ""
    u = urlsplit(str(url))
    if u.scheme not in {"http", "https"} or not u.hostname or u.username or u.password or u.query:
        return ""
    return u._replace(fragment="").geturl()[:1200]


def import_package(k, manifest, get, *, published=False):
    resources = manifest.get("items")
    if not isinstance(resources, list) or not 1 <= len(resources) <= content.MAX_ENTRIES:
        raise ValueError("资源包清单无效")
    staged = []
    for item in resources:
        key = ident(item["id"])
        sha = item.get("sha256")
        raw = None
        if sha:
            k.blob_path(sha)
            raw = get("blobs/" + sha)
            if digest(raw) != sha:
                raise ValueError("资源包正文校验失败")
            content.extract(raw, item.get("ext", ""))
        note_sha = item.get("notice_sha256")
        notice = None
        if note_sha:
            k.blob_path(note_sha)
            notice = get("licenses/" + note_sha + ".txt")
            if digest(notice) != note_sha:
                raise ValueError("资源包许可校验失败")
        src_url = safe_origin(item.get("source_url"))
        if published and (item.get("source") != "dachuiai" or not src_url.startswith("https://www.dachuiai.com/")
                          or uuid.uuid5(uuid.NAMESPACE_URL, src_url).hex != key):
            raise ValueError("公开发行清单的来源与资源 ID 不一致")
        original_id = ident(item.get("original_id") or key)
        meta = {**item, "source_url": src_url, "license_url": safe_origin(item.get("license_url")),
                "source": "dachuiai" if published else "package"}
        if not published:
            meta.update(original_source=short(item.get("original_source") or item.get("source"), 170),
                        original_id=original_id)
        origin = src_url if published else "package:" + original_id
        staged.append((origin, meta, raw, notice))
    result = empty()
    for origin, meta, raw, notice in staged:
        if notice:
            k.write_blob(notice)
        # Import is additive. Loading an older publication cannot overwrite a newer local version.
        pair = k.save(origin, meta, raw, keep=True)
        if pair[1] == "unchanged" and pair[0]["sha256"] != meta.get("sha256"):
            result["errors"].append(short(meta.get("title"), 160) + " · 已有不同的本地版本，已保留")
        if pair[1] == "added" and (meta.get("favorite") or meta.get("note")):
            pair = (k.annotate({"id": pair[0]["id"], "favorite": bool(meta.get("favorite")),
                                "note": short(meta.get("note"), 5000)}), pair[1])
        report(result, pair)
    if published:
        from .knowledge_sources import add_published_source
        add_published_source(k)
    return result


def export_resources(k, args):
    ids = args.get("ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 200:
        raise ValueError("请指定 1–200 个资源 ID")
    items = [k.metadata({"id": key}) for key in dict.fromkeys(ids)]
    folder = k.data / "exports"
    folder.mkdir(exist_ok=True)
    target = folder / ("resources-" + uuid.uuid4().hex[:12] + ".zip")
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as f:
        temp = Path(f.name)
    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as z:
            written, size = set(), 0
            for item in items:
                item.pop("local_path", None)
                for name, sha in (("blobs/{}", item["sha256"]), ("licenses/{}.txt", item.get("notice_sha256"))):
                    if sha and name.format(sha) not in written:
                        raw = k.load_blob(sha)
                        size += len(raw)
                        if size > content.MAX_BATCH - 1_000_000:
                            raise ValueError("导出总大小过大，请分批选择")
                        written.add(name.format(sha))
                        z.writestr(name.format(sha), raw)
            z.writestr("manifest.json", dumps({"format": "aihub-resources/1", "items": items}))
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return {"path": target.relative_to(k.data).as_posix(), "count": len(items), "sha256": digest(target.read_bytes())}


def install_seed(k, args):
    folder = Path(__file__).parent / "knowledge_seed"
    path = folder / "manifest.json"
    if not path.is_file():
        raise ValueError("此构建未附带示例资料。可以导入自己的本地文件或资源包。")
    manifest = json.loads(path.read_text(encoding="utf8"))
    result = empty()
    for item in manifest["items"]:
        raw = (folder / item["file"]).read_bytes()
        notice = (folder / item["notice"]).read_bytes()
        if digest(raw) != item["sha256"] or digest(notice) != item["notice_sha256"]:
            raise ValueError("内置资源或许可证校验失败")
        k.write_blob(notice)
        origin = item.get("source_url") if item["source"] == "dachuiai" else "builtin:" + item["file"]
        report(result, k.save(origin, item, raw, keep=True))
    from .knowledge_sources import add_published_source
    add_published_source(k)
    return result
