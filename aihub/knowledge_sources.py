"""License-aware discovery and cancellable, conditional source synchronization."""
import http.client
import ipaddress
import json
import posixpath
import re
import socket
import ssl
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath
from urllib import error, parse, request, robotparser
from xml.etree import ElementTree

from . import knowledge_content as content
from .knowledge import bounded, digest, dumps, ident, now, short


AGENT = "AIHub/1.0"
FIXED = {"www.dachuiai.com", "api.github.com", "raw.githubusercontent.com", "github.com"}
MAX_REMOTE = 4 * 1024 * 1024
MAX_DISCOVERY = 1200
KINDS = {"url", "llms", "skill", "github", "rss", "index"}
ACTIVE = ("queued", "running", "cancelling")
_START_LOCK = threading.Lock()
GITHUB_API = "https://api.github.com"
GITHUB_REPO = r"[a-z0-9][a-z0-9-]{0,38}/[a-z0-9_.-]{1,100}"
GITHUB_REDIRECTS = {301, 302, 307, 308}


def safe_url(value):
    value = str(value or "").strip()
    if len(value) > 1600 or any(ord(c) < 33 or c == "\\" for c in value):
        raise ValueError("公共 HTTPS URL 无效")
    u = parse.urlsplit(value)
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.port not in (443, None):
        raise ValueError("仅支持无凭证的公共 HTTPS 来源")
    host = u.hostname.lower().rstrip(".")
    if "." not in host or host.endswith((".localhost", ".local", ".lan", ".internal")) or u.query:
        raise ValueError("来源不支持本机地址、内部名称或查询凭据")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip and not ip.is_global:
        raise ValueError("禁止内部或保留地址")
    if any(p in {".", ".."} for p in parse.unquote(u.path).split("/")):
        raise ValueError("URL 路径越界")
    return u._replace(netloc=host, fragment="").geturl()


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _fetch(url, headers=None, *, method="GET", limit=MAX_REMOTE, repository_redirect=False):
    """External request only. Pin untrusted host DNS, including retries and redirects."""
    u = parse.urlsplit(url)
    check = safe_url(u._replace(query="").geturl())
    # One GitHub API route below is internally constructed with this fixed query.
    if u.query and not (u.hostname == "api.github.com" and u.query == "recursive=1"):
        raise ValueError("请求含意外的查询参数")
    hdr = {"User-Agent": AGENT, "Accept-Encoding": "identity", **(headers or {})}
    if u.hostname in FIXED:
        # The fixed HTTPS authorities may be routed through the user's Windows system proxy.
        # Preserve OS TLS certificate checks and reject all redirects.
        opener = request.build_opener(NoRedirect())
        try:
            response = opener.open(request.Request(url, headers=hdr, method=method), timeout=9)
        except error.HTTPError as exc:
            response = exc
        with response:
            data = response.read(limit + 1) if method != "HEAD" else b""
            status = response.code
            meta = {k.lower(): v for k, v in response.headers.items()}
    else:
        records = socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)
        ips = [record[4][0] for record in records]
        if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
            raise ValueError("来源域名解析到内网或保留地址")
        conn = http.client.HTTPSConnection(u.hostname, timeout=9, context=ssl.create_default_context())
        ip = ips[0]
        conn._create_connection = lambda address, timeout, source_address=None: socket.create_connection(
            (ip, 443), timeout, source_address)
        try:
            conn.request(method, parse.urlsplit(check).path or "/", headers=hdr)
            response = conn.getresponse()
            status, meta = response.status, {k.lower(): v for k, v in response.getheaders()}
            data = response.read(limit + 1) if method != "HEAD" else b""
        finally:
            conn.close()
    if len(data) > limit:
        raise ValueError("远程内容超过大小上限")
    if 300 <= status < 400 and status != 304 and not (repository_redirect and status in GITHUB_REDIRECTS):
        raise ValueError("远程地址重定向，请核实新地址后重新添加")
    return status, meta, data


@lru_cache(maxsize=1)
def _mit_body():
    path = Path(__file__).parent / "knowledge_seed" / "AIHUB-MIT.txt"
    text = " ".join(path.read_text(encoding="utf8").lower().split())
    return text[text.index("permission is hereby granted"):]


def mit_notice(raw):
    text = " ".join(raw.decode("utf-8-sig", "replace").lower().split())
    prefix, marker, body = text.partition("permission is hereby granted")
    return bool(re.fullmatch(r"(?:the )?mit license(?: \(mit\))? copyright (?:\(c\) |© )?.{1,300}", prefix.strip())
                and marker and marker + body == _mit_body())


def _fetch_with_retry(url, headers=None, **kwargs):
    for attempt in range(2):
        try:
            response = _fetch(url, headers, **kwargs)
        except OSError:
            if attempt:
                raise
            time.sleep(.2)
            continue
        if response[0] in {502, 503, 504} and not attempt:
            time.sleep(.25)
            continue
        return response


class Fetcher:
    def __init__(self):
        self.rules = {}

    def get(self, url, headers=None, **kwargs):
        u = parse.urlsplit(url)
        origin = "https://" + u.netloc
        if origin not in self.rules:
            code, _, body = _fetch(origin + "/robots.txt", limit=512000)
            if code in {404, 410}:
                body = b""
            elif code != 200:
                raise ValueError(f"robots.txt 返回 HTTP {code}，同步暂停")
            rules = robotparser.RobotFileParser()
            rules.parse(body.decode("utf8", "replace").splitlines())
            delay = rules.crawl_delay(AGENT) or rules.crawl_delay("*") or 0
            if delay > 10:
                raise ValueError("来源要求更长抓取间隔，请使用离线导入")
            self.rules[origin] = (rules, delay, time.monotonic())
        rules, delay, last = self.rules[origin]
        if not rules.can_fetch(AGENT, url):
            raise ValueError("robots.txt 禁止此路径")
        if delay:
            time.sleep(max(0, last + delay - time.monotonic()))
        try:
            return _fetch_with_retry(url, headers, **kwargs)
        finally:
            self.rules[origin] = rules, delay, time.monotonic()

    def bytes(self, url, **kwargs):
        status, headers, raw = self.get(url, **kwargs)
        if status != 200:
            raise ValueError(f"来源请求失败 HTTP {status}")
        return raw


def sources(k, args):
    with k.db() as db:
        out = [dict(r) for r in db.execute("""SELECT s.*, (SELECT count(*) FROM resources r
            WHERE r.source=s.id) AS resource_count FROM sources s
            ORDER BY CASE WHEN s.id='dachuiai' THEN 0 ELSE 1 END,s.title""")]
        for r in db.execute("""SELECT source,count(*) FROM resources WHERE source NOT IN
                               (SELECT id FROM sources) GROUP BY source ORDER BY source"""):
            titles = {"manual": "手动笔记", "local": "本地文件", "package": "导入的资源包", "aihub": "AI Hub 离线示例"}
            out.append({"id": r[0], "title": titles.get(r[0], r[0]), "url": "", "kind": "local",
                        "license": "per_resource", "license_url": "", "policy": "local",
                        "interval_minutes": 0, "last_sync_at": None, "last_attempt_at": None, "resource_count": r[1]})
    return {"items": out, "total": len(out)}


def get_source(k, key):
    with k.db() as db:
        row = db.execute("SELECT * FROM sources WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("找不到可同步的知识源")
        return dict(row)


def add_published_source(k):
    with k.db() as db:
        db.execute("""INSERT OR IGNORE INTO sources(id,title,url,kind,license,license_url,policy)
            VALUES('dachuiai','大锤 Vibe Coding 知识库','https://www.dachuiai.com/llms.txt',
            'dachuiai','MIT','https://www.dachuiai.com/LICENSE.txt','scoped')""")


def add_source(k, args):
    url = safe_url(args.get("url"))
    kind = args.get("kind", "url")
    if kind not in KINDS:
        raise ValueError("不支持的知识源类别")
    title = short(args.get("title") or parse.urlsplit(url).hostname, 120)
    lic = str(args.get("license") or "unknown")
    lic_url = safe_url(args["license_url"]) if args.get("license_url") else ""
    if bool(lic_url) != (lic == "MIT") or (lic_url and parse.urlsplit(lic_url).netloc != parse.urlsplit(url).netloc):
        raise ValueError("下载模式需要同一来源的 MIT 许可证地址")
    if kind == "github" and (parse.urlsplit(url).hostname != "github.com" or
                             not github_name(parse.urlsplit(url).path.strip("/"), clone_url=True)):
        raise ValueError("GitHub 来源需要公开仓库根地址")
    key = uuid.uuid5(uuid.NAMESPACE_URL, kind + ":" + url).hex
    with k.db() as db:
        db.execute("""INSERT INTO sources(id,title,url,kind,license,license_url,policy)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,
            license=excluded.license,license_url=excluded.license_url,policy=excluded.policy""",
                   (key, title, url, kind, lic if lic_url else "unknown", lic_url, "scoped" if lic_url or kind == "github" else "links"))
    return get_source(k, key)


def make_item(title, url, typ="document", **kwargs):
    return {"title": short(title, 240), "url": safe_url(url), "type": typ, **kwargs}


def md_items(raw, source, closed=False):
    body = raw.decode("utf-8-sig")
    out, recorded, section = [], set(), ""
    for line in body.splitlines():
        if line.startswith("#"):
            section = line.strip("# ").split("（")[0]
            continue
        for name, href in re.findall(r"\[([^\]\n]{1,220})\]\(<?(https://[^ )>\n]+)>?\)", line):
            try:
                url = safe_url(href)
            except ValueError:
                continue
            if url in recorded:
                continue
            path = parse.urlsplit(url).path
            if closed:
                if parse.urlsplit(url).hostname != "www.dachuiai.com":
                    continue
                if not re.fullmatch(r"/(?:c|s|guides)/[\w-]+\.md|/SKILL\.md|/templates/[\w./-]+\.md", path):
                    continue
            typ = ("component" if path.startswith("/c/") else "skill" if path.startswith("/s/") or path.endswith("/SKILL.md")
                   else "template" if path.startswith("/templates/") and not path.endswith("/index.md") else "document")
            download = closed and not path.startswith("/templates/")
            item = make_item(name, url, typ, category=short(section, 100), download=download)
            if closed and typ == "component":
                item.update(dependencies=["React", "Tailwind CSS v4"], compatibility="组件说明与 TSX 源码，运行需 React 工程")
            out.append(item)
            recorded.add(url)
    return out


def github_name(value, *, clone_url=False):
    if isinstance(value, str) and re.fullmatch(GITHUB_REPO, value, re.ASCII | re.I):
        owner, name = value.lower().split("/")
        if clone_url:
            name = name.removesuffix(".git")
        if name and name not in {".", ".."}:
            return f"{owner}/{name}"
    return None


def github_rate_limit(status, headers, body):
    if status == 429 or (status == 403 and (headers.get("x-ratelimit-remaining") == "0" or
                         headers.get("retry-after") or b"rate limit" in body.lower())):
        raise ValueError(f"GitHub API 请求受到限流（HTTP {status}），请稍后重试。")


def github_json(url, *, repository_redirect=False):
    # These URLs are constructed for GitHub's public REST API, which has no robots.txt endpoint.
    status, headers, body = _fetch_with_retry(url, repository_redirect=repository_redirect)
    if repository_redirect and status in GITHUB_REDIRECTS:
        url = headers.get("location", "")
        if not re.fullmatch(rf"https://api\.github\.com/(?:repositories/[0-9]+|repos/{GITHUB_REPO})", url, re.ASCII | re.I):
            raise ValueError("GitHub 仓库重定向地址无效。")
        status, headers, body = _fetch_with_retry(url)
    github_rate_limit(status, headers, body)
    if status == 404:
        raise ValueError("GitHub 仓库或版本不存在，或当前不可公开访问（HTTP 404）。")
    if status != 200:
        raise ValueError(f"GitHub API 请求失败（HTTP {status}）。")
    return json.loads(body)


def github_snapshot(repo, *, allow_partial=False):
    info = github_json(GITHUB_API + "/repos/" + repo, repository_redirect=True)
    if info.get("private"):
        raise ValueError("此入口仅支持公开 GitHub 仓库。")
    canonical = github_name(info.get("full_name"))
    branch = info.get("default_branch")
    if not canonical or not isinstance(branch, str) or not branch:
        raise ValueError("GitHub 仓库信息不完整。")
    api = GITHUB_API + "/repos/" + canonical
    rev = github_json(api + "/commits/" + parse.quote(branch, safe="")).get("sha")
    if not isinstance(rev, str) or not re.fullmatch(r"[0-9a-f]{40}", rev):
        raise ValueError("GitHub 版本标识有误")
    url = api + "/git/trees/" + rev
    try:
        tree = github_json(url + "?recursive=1")
    except ValueError as exc:
        if not allow_partial or "超过大小上限" not in str(exc):
            raise
        tree = github_json(url)
        tree["truncated"] = True
    if tree.get("truncated") and not allow_partial:
        raise ValueError("仓库树超出 GitHub API 限制，请选用专用索引")
    return canonical, info, rev, tree


def pinned_url(repo, revision, path, raw=False):
    path = parse.quote(path, safe="/")
    if raw:
        return f"https://raw.githubusercontent.com/{repo}/{revision}/{path}"
    return f"https://github.com/{repo}/blob/{revision}/{path}"


def read_pinned(fetcher, repo, revision, path, limit=96000):
    try:
        return fetcher.bytes(pinned_url(repo, revision, path, raw=True), limit=limit)
    except (OSError, ValueError):
        return b""


def github_license_path(paths):
    names = {path.lower(): path for path in paths}
    return next((names[name] for name in ("license", "license.txt", "license.md", "copying") if name in names), None)


def github_items(fetcher, src):
    repo = github_name(parse.urlsplit(src["url"]).path.strip("/"), clone_url=True)
    if not repo:
        raise ValueError("GitHub 来源需要公开仓库根地址")
    repo, info, rev, tree = github_snapshot(repo)
    files = [node["path"] for node in tree.get("tree", [])
             if node.get("type") == "blob" and node.get("mode") != "120000" and content.safe_member(node["path"])]
    license_path = github_license_path(files)
    licence = b""
    if license_path and (info.get("license") or {}).get("spdx_id") == "MIT":
        licence = read_pinned(fetcher, repo, rev, license_path, limit=64000)
        if not mit_notice(licence):
            licence = b""
    entries = []
    for name in files:
        if PurePosixPath(name).suffix.lower() not in content.EXTENSIONS:
            continue
        path = parse.quote(name, safe="/")
        # Mixed repositories can include separately licensed assets or vendors. Retain links
        # for those, and only copy top-level README/CONTRIBUTING under a verified MIT notice.
        can = bool(licence) and name.lower() in {"readme.md", "contributing.md"}
        entries.append(make_item(name, pinned_url(repo, rev, name),
                                 content.infer_type(name), filename=PurePosixPath(name).name,
                                 download=can, fetch_url=pinned_url(repo, rev, name, raw=True),
                                 upstream_version=rev, origin=src["url"].rstrip("/") + "/path/" + path,
                                 author=repo.split("/")[0],
                                 license_url=pinned_url(repo, rev, license_path) if license_path else ""))
        if len(entries) > MAX_DISCOVERY:
            raise ValueError("仓库条目超出整库同步上限，请使用有范围的索引，或通过「导入 GitHub 仓库」只收录仓库。")
    return entries, licence


def discover(fetcher, src):
    kind, url = src["kind"], src["url"]
    if kind == "github":
        return github_items(fetcher, src)
    licence = b""
    if src["license"] == "MIT" and src["license_url"]:
        raw = fetcher.bytes(src["license_url"], limit=64000)
        if not mit_notice(raw):
            raise ValueError("上游 MIT 许可证未通过核验，已有内容保留")
        licence = raw
    if kind in {"url", "skill"}:
        return [make_item(src["title"], url, "skill" if kind == "skill" else content.infer_type(url),
                          download=bool(licence))], licence
    raw = fetcher.bytes(url)
    if kind == "dachuiai":
        body = raw.decode()
        if "MIT" not in body or "组件" not in body or "Skill" not in body:
            raise ValueError("上游索引授权范围已发生变化")
        entries = md_items(raw, src, closed=True)
        # The dedicated template index contains upstream-specific terms. Record its catalog only.
        index_url = "https://www.dachuiai.com/templates/index.md"
        extra = md_items(fetcher.bytes(index_url), src, closed=True)
        unique = {e["url"]: e for e in [*entries, *[i for i in extra if "/templates/" in i["url"]]]}
        return list(unique.values()), licence
    if kind == "llms":
        entries = md_items(raw, src)
    elif kind == "rss":
        if re.search(br"<!\s*(DOCTYPE|ENTITY)", raw, re.I):
            raise ValueError("不支持带实体的 RSS")
        root = ElementTree.fromstring(raw)
        entries = []
        for item in root.iter():
            if item.tag.rsplit("}", 1)[-1] not in {"item", "entry"}:
                continue
            fields = {c.tag.rsplit("}", 1)[-1]: c for c in item}
            link = fields.get("link")
            if link is not None:
                title = (fields["title"].text if "title" in fields else "") or "RSS"
                href = link.get("href") or link.text or ""
                try:
                    entries.append(make_item(title, parse.urljoin(url, href)))
                except ValueError:
                    continue
    else:
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError("自定义索引需要含 items 数组的 JSON 对象")
        entries = []
        for item in data["items"]:
            if not isinstance(item, dict) or not item.get("url"):
                raise ValueError("自定义索引条目缺少 URL")
            typ = item.get("type") or content.infer_type(item["url"])
            entries.append(make_item(item.get("title") or item["url"], parse.urljoin(url, item["url"]),
                                     typ, category=short(item.get("category"), 100),
                                     license=item.get("license"), dependencies=content_list(item.get("dependencies"))))
    base = posixpath.dirname(parse.urlsplit(url).path) + "/"
    for entry in entries:
        loc = parse.urlsplit(entry["url"])
        entry["download"] = (bool(licence) and loc.netloc == parse.urlsplit(url).netloc
                             and (base == "//" or loc.path.startswith(base))
                             and entry.get("license") in (None, "MIT"))
    return entries, licence


def content_list(value):
    return [short(x, 100) for x in value[:25]] if isinstance(value, list) else []


def _job(k, key):
    with k.db() as db:
        row = db.execute("SELECT * FROM jobs WHERE id=?", (ident(key),)).fetchone()
        if not row:
            raise ValueError("同步任务不存在")
        r = dict(row)
        r["errors"] = json.loads(r["errors"])
        r.pop("cancel", None)
        return r


def sync_status(k, args):
    return _job(k, args.get("id"))


def cancel_sync(k, args):
    key = ident(args.get("id"))
    with k.db() as db:
        db.execute("UPDATE jobs SET cancel=1,status='cancelling',updated_at=? WHERE id=?"
                   " AND status IN ('queued','running','cancelling')", (now(), key))
    return _job(k, key)


def sync_source(k, args, *, background=True):
    src = get_source(k, args.get("source", "dachuiai"))
    with _START_LOCK, k.db() as db:
        db.execute("BEGIN IMMEDIATE")
        stale = (datetime.now(timezone.utc) - timedelta(minutes=12)).isoformat()
        db.execute("""UPDATE jobs SET status='interrupted',errors='["上次同步进程已中断"]'
                   WHERE updated_at<? AND status IN ('running','queued','cancelling')""", (stale,))
        existing = db.execute("SELECT id FROM jobs WHERE source=? AND status IN ('running','queued','cancelling')",
                              (src["id"],)).fetchone()
        if existing:
            return _job(k, existing[0])
        if db.execute("SELECT count(*) FROM jobs WHERE status IN ('running','queued','cancelling')").fetchone()[0] >= 2:
            raise ValueError("已有两个同步任务正在运行")
        key, t = uuid.uuid4().hex, now()
        db.execute("INSERT INTO jobs(id,source,status,created_at,updated_at) VALUES(?,?,'queued',?,?)",
                   (key, src["id"], t, t))
        db.execute("UPDATE sources SET last_attempt_at=? WHERE id=?", (t, src["id"]))
    if background:
        threading.Thread(target=_work, args=(k, src, key), name="AIHub-Knowledge-Sync", daemon=True).start()
    else:
        _work(k, src, key)
    return _job(k, key)


def _work(k, src, key):
    counts = dict(total=0, processed=0, added=0, updated=0, unchanged=0, failed=0)
    problems, present = [], set()
    status = "running"

    def record(state):
        with k.db() as db:
            db.execute("""UPDATE jobs SET status=?,total=?,processed=?,added=?,updated=?,unchanged=?,
                       failed=?,errors=?,updated_at=? WHERE id=?""",
                       (state, *counts.values(), dumps(problems[:80]), now(), key))

    def cancelled():
        with k.db() as db:
            return bool(db.execute("SELECT cancel FROM jobs WHERE id=?", (key,)).fetchone()[0])

    try:
        record("running")
        fetcher = Fetcher()
        entries, licence = discover(fetcher, src)
        if len(entries) > MAX_DISCOVERY:
            raise ValueError("索引超出条目限制，请拆分")
        noticesha = k.write_blob(licence) if licence else None
        unique = {entry.get("origin", entry["url"]): entry for entry in entries}
        queue = list(unique.items())
        counts["total"] = len(queue)
        record("running")
        for path, entry in queue:
            if cancelled():
                break
            origin = path if src["kind"] == "dachuiai" else src["id"] + ":" + path
            rid = uuid.uuid5(uuid.NAMESPACE_URL, origin).hex
            present.add(rid)
            try:
                action = sync_item(k, fetcher, src, entry, origin, rid, noticesha)
                counts[action] += 1
                if src["kind"] == "dachuiai" and re.match(r"^https://www\.dachuiai\.com/(c|s)/", path):
                    doc = k._contents({"id": rid})[2]
                    assets = re.findall(r"https://www\.dachuiai\.com/(?:code/[\w-]+\.(?:tsx|jsx|css)|skills/[\w-]+/SKILL\.md)", doc)
                    for url in dict.fromkeys(assets):
                        if url in unique:
                            continue
                        sub = make_item(entry["title"] + " · " + ("原始组件" if "/code/" in url else "SKILL.md"),
                                        url, entry["type"], category=entry.get("category", ""), download=True,
                                        dependencies=entry.get("dependencies", []), compatibility=entry.get("compatibility", ""))
                        unique[url] = sub
                        queue.append((url, sub))
                        counts["total"] += 1
            except Exception as exc:
                counts["failed"] += 1
                problems.append(short(entry["title"] + " · " + clean_error(exc), 350))
            counts["processed"] += 1
            record("running")
        if cancelled():
            status = "cancelled"
        else:
            status = "partial" if counts["failed"] else "completed"
            with k.db() as db:
                if status == "completed":
                    for old in db.execute("SELECT id FROM resources WHERE source=?", (src["id"],)).fetchall():
                        if old["id"] not in present:
                            db.execute("UPDATE resources SET state='upstream_removed',last_checked_at=? WHERE id=?",
                                       (now(), old["id"]))
                    db.execute("UPDATE sources SET last_sync_at=? WHERE id=?", (now(), src["id"]))
    except Exception as exc:
        status = "cancelled" if cancelled() else "failed"
        counts["failed"] += 1
        problems.append(clean_error(exc))
    finally:
        record(status)


def clean_error(exc):
    if isinstance(exc, (ValueError, UnicodeError, KeyError)):
        return short(str(exc), 250)
    if isinstance(exc, OSError):
        return "网络或文件访问失败 · " + type(exc).__name__ + " (" + str(getattr(exc, "errno", "")) + ")"
    return type(exc).__name__


def sync_item(k, fetcher, src, entry, origin, rid, notice):
    url = entry["url"]
    filename = entry.get("filename") or PurePosixPath(parse.urlsplit(url).path).name or "index.html"
    ext = PurePosixPath(filename).suffix.lower() or ".html"
    allow = bool(entry.get("download") and notice and ext in content.EXTENSIONS)
    meta = dict(title=entry["title"], author=entry.get("author") or ("大锤师傅" if src["kind"] == "dachuiai" else ""),
                type=entry["type"], source=src["id"], source_url=url, category=entry.get("category", ""),
                ext=ext, filename=filename, license="MIT" if allow else "unknown",
                license_url=entry.get("license_url") or (src["license_url"] if allow else ""),
                notice_sha256=notice if allow else None, dependencies=entry.get("dependencies", []),
                compatibility=entry.get("compatibility", ""), upstream_version=entry.get("upstream_version", ""))
    if not allow:
        return k.save(origin, meta)[1]
    with k.db() as db:
        cache = db.execute("SELECT * FROM remote WHERE id=?", (rid,)).fetchone()
        old = db.execute("SELECT sha256 FROM resources WHERE id=?", (rid,)).fetchone()
    headers = {}
    if cache and old and old["sha256"]:
        try:
            k.load_blob(old["sha256"])
        except ValueError:
            pass
        else:
            if cache["etag"]:
                headers["If-None-Match"] = cache["etag"]
            if cache["last_modified"]:
                headers["If-Modified-Since"] = cache["last_modified"]
    try:
        status, hdr, raw = fetcher.get(entry.get("fetch_url") or url, headers)
    except Exception:
        if not old:
            k.save(origin, meta)
        with k.db() as db:
            db.execute("UPDATE resources SET state='download_failed',last_checked_at=? WHERE id=?", (now(), rid))
        raise
    if status == 304 and headers:
        with k.db() as db:
            db.execute("UPDATE resources SET state='downloaded',last_checked_at=? WHERE id=?", (now(), rid))
        return "unchanged"
    if status != 200:
        reason = "upstream_removed" if status in {404, 410} else "download_failed"
        if not old:
            k.save(origin, meta)
        with k.db() as db:
            db.execute("UPDATE resources SET state=?,last_checked_at=? WHERE id=?", (reason, now(), rid))
        raise ValueError(f"HTTP {status}")
    meta["upstream_updated_at"] = hdr.get("last-modified", "")
    meta["upstream_version"] = meta["upstream_version"] or hdr.get("etag", "")
    if (ext in content.TEXT and ext not in {".htm", ".html"} and
            (raw.lstrip().lower().startswith(b"<!doctype html") or "text/html" in hdr.get("content-type", ""))):
        raise ValueError("返回了 HTML 错误页，未覆盖正文")
    result = k.save(origin, meta, raw)[1]
    with k.db() as db:
        db.execute("INSERT OR REPLACE INTO remote VALUES(?,?,?)",
                   (rid, short(hdr.get("etag"), 256), short(hdr.get("last-modified"), 128)))
    return result


def set_schedule(k, args):
    src = get_source(k, args.get("source"))
    interval = int(args.get("interval_minutes", 0))
    if interval != 0 and not 15 <= interval <= 30 * 24 * 60:
        raise ValueError("同步周期可设为 15–43200 分钟，0 为关闭")
    with k.db() as db:
        db.execute("UPDATE sources SET interval_minutes=? WHERE id=?", (interval, src["id"]))
    return get_source(k, src["id"])


def run_due(k, args):
    with k.db() as db:
        rows = db.execute("""SELECT id FROM sources WHERE interval_minutes>0 AND
            (last_attempt_at IS NULL OR (julianday('now')-julianday(last_attempt_at))*1440>=interval_minutes)
            ORDER BY last_attempt_at LIMIT 2""").fetchall()
    jobs = []
    for row in rows:
        try:
            jobs.append(sync_source(k, {"source": row["id"]}))
        except ValueError:
            break
    return {"items": jobs}


def check_links(k, args):
    src = get_source(k, args.get("source", "dachuiai"))
    rows = k.resources({"source": src["id"], "limit": bounded(args.get("limit"), 10, 1, 30),
                        "offset": args.get("offset", 0)})
    fetcher, result = Fetcher(), []
    for item in rows["items"]:
        try:
            code, _, _ = fetcher.get(safe_url(item["source_url"]), method="HEAD")
            result.append({"id": item["id"], "status": code, "ok": 200 <= code < 300})
        except Exception as exc:
            result.append({"id": item["id"], "ok": False, "error": clean_error(exc)})
    return {"items": result, "total": rows["total"]}
