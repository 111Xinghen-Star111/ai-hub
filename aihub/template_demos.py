"""Serve archived template previews without access to the workspace or network."""
import hashlib
import json
import re

from .adapter_store import no_link


DIGEST = re.compile(r"[a-f0-9]{64}")
MEDIA = re.compile(r"(data:[^;\s,\"']+;base64,)([A-Za-z0-9+/=]{1024,})")
MAX_DOCUMENT = 40_000_000
MAX_VISIBLE_CODE = 180_000
POLICY = ("sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' data: blob:; "
          "style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; "
          "connect-src 'none'; object-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'")


def _read(root, filename, limit):
    path = root / "cache/template-demos" / filename
    no_link(path)
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("本地模板文件超出长度限制")
    return raw


def _artifact(root, key, extension):
    if not isinstance(key, str) or not DIGEST.fullmatch(key):
        raise ValueError("无效的模板编号")
    raw = _read(root, key + extension, MAX_DOCUMENT)
    if hashlib.sha256(raw).hexdigest() != key:
        raise ValueError("本地模板完整性校验失败")
    return raw


def _entry(root, resource):
    if resource["type"] != "template" or not resource.get("downloaded"):
        return {}
    try:
        index = json.loads(_read(root, "index.json", 2_000_000))
        record = index.get(resource["id"], {})
        if record.get("archive") == resource["sha256"]:
            return record
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def details(root, resource):
    record = _entry(root, resource)
    key = record.get("bundle", "")
    result = {"prompt": str(record.get("prompt", ""))[:8000], "filename": str(record.get("filename", ""))[:180]}
    if isinstance(key, str) and DIGEST.fullmatch(key):
        result["url"] = "/template-preview/" + key
    return result


def source(root, resource, full=False):
    record = _entry(root, resource)
    text = _artifact(root, record.get("code", ""), ".code").decode("utf-8-sig")
    body = text if full else MEDIA.sub(lambda match: match[1] + "[内嵌资源已折叠]", text)[:MAX_VISIBLE_CODE]
    return {"filename": str(record.get("filename") or "template.html")[:180], "body": body, "abbreviated": body != text}


def document(root, key):
    return _artifact(root, key, ".html"), POLICY
