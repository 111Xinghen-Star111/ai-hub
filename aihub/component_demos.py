"""Render prebuilt component examples in an opaque, offline sandbox."""
import base64
import hashlib
import json
import re

from .adapter_store import no_link


DIGEST = re.compile(r"[a-f0-9]{64}")


def _read(root, name, limit):
    path = root / "cache/component-demos" / name
    no_link(path)
    with path.open("rb") as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError("本地组件演示文件超出长度限制")
    return data


def details(root, resource):
    if resource["type"] != "component" or not resource.get("downloaded"):
        return {}
    try:
        entries = json.loads(_read(root, "index.json", 2_000_000))
        record = entries.get(resource["id"], {})
        if record.get("archive") != resource["sha256"]:
            return {}
        key = record.get("bundle", "")
        if not isinstance(key, str) or not DIGEST.fullmatch(key):
            return {}
        prompt = record.get("prompt", "")
        return {"url": "/component-preview/" + key, "prompt": prompt[:4000] if isinstance(prompt, str) else ""}
    except (OSError, ValueError, AttributeError):
        return {}


def document(root, key):
    if not DIGEST.fullmatch(key):
        raise ValueError("无效的演示编号")
    script = _read(root, key + ".js", 3_000_000)
    styles = _read(root, "utilities.css", 1_000_000)
    if hashlib.sha256(script).hexdigest() != key or b"</script" in script.lower() or b"</style" in styles.lower():
        raise ValueError("组件演示完整性校验失败")
    inline = base64.b64encode(bytes.fromhex(key)).decode("ascii")
    policy = ("sandbox allow-scripts; default-src 'none'; script-src 'sha256-" + inline +
              "'; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'none'; "
              "object-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'")
    html = (b'<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            b'<meta name="viewport" content="width=device-width,initial-scale=1"><title>AI Hub</title>'
            b'<style>' + styles +
            b'html,body,#demo{margin:0;min-height:100%;width:100%;}body{color-scheme:dark;background:#0b1017;color:#f4f5f7}</style>'
            b'<div id="demo"></div><script>' + script + b'</script></html>')
    return html, policy
