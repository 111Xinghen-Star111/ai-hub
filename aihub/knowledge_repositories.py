"""Classify public GitHub catalogs without installing or executing repository code."""
import json
import re
import time
from functools import lru_cache
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from . import knowledge_content as content
from .knowledge import short
from .knowledge_sources import (Fetcher, github_license_path, github_name, github_snapshot,
                                mit_notice, pinned_url, read_pinned, safe_url)


TYPES = {"skill": "Skill", "mcp": "MCP", "component": "组件"}
EXAMPLES = {"test", "tests", "__tests__", "fixtures", "example", "examples", "vendor", "node_modules"}
MCP_DESCRIPTION = re.compile(r"\bmcp servers?\b|\bmodel context protocol servers?\b|\bservers? (?:for|using) (?:the )?(?:mcp|model context protocol)\b|MCP\s*服务", re.I)
UI_DESCRIPTION = re.compile(r"\b(?:ui |web |react |vue |svelte )?components? (?:library|collection|registry|kit)\b|\b(?:library|collection|registry|kit) of (?:\w+ ){0,3}components\b|\b(?:ui|component) library\b|组件库|组件集合", re.I)


def repository_name(value):
    raw = value.strip() if isinstance(value, str) else ""
    if raw.lower().startswith("github.com/"):
        raw = "https://" + raw
    try:
        url = urlsplit(safe_url(raw))
        parts = url.path.strip("/").split("/")
        repo = github_name("/".join(parts[:2]), clone_url=True)
        if url.hostname == "github.com" and repo and (
                len(parts) == 2 or (len(parts) >= 4 and parts[2] in {"tree", "blob"} and all(parts[3:]))):
            return repo
    except ValueError:
        pass
    raise ValueError("请输入公开的 GitHub 仓库、目录或文件地址，例如 https://github.com/owner/repo。")


def regular_path(path):
    if not isinstance(path, str):
        return False
    # These specific Skill paths are detected by name. Other .codex contents stay out.
    safe = path.replace(".codex/skills/", "codex-skills/", 1) if path.lower().endswith("/skill.md") else path
    return content.safe_member(safe) and not (set(PurePosixPath(path.lower()).parts[:-1]) & EXAMPLES)


def read_manifest(fetcher, repo, revision, path):
    try:
        data = json.loads(read_pinned(fetcher, repo, revision, path))
        return data if isinstance(data, dict) else {}
    except (ValueError, UnicodeError):
        return {}


def mcp_manifest(path, doc):
    if path.lower().endswith(".mcp.json") or path.lower().endswith("mcp.json"):
        return isinstance(doc.get("mcpServers"), dict) and bool(doc["mcpServers"])
    schema = str(doc.get("$schema", ""))
    return bool(isinstance(doc.get("name"), str) and (
        doc.get("packages") or doc.get("remotes") or
        ("modelcontextprotocol.io" in schema and "server.schema.json" in schema)
    ))


def ui_manifest(doc):
    items = doc.get("items")
    return isinstance(items, list) and any(isinstance(item, dict) and item.get("type") in {
        "registry:component", "registry:ui", "registry:block"
    } for item in items)


@lru_cache(maxsize=24)
def inspect_repository(knowledge, repo, time_window):
    fetcher = Fetcher()
    try:
        repo, info, revision, tree = github_snapshot(repo, allow_partial=True)
    except (ValueError, OSError) as exc:
        raise ValueError(f"无法读取公开 GitHub 仓库。{exc}") from exc
    files = sorted({node["path"] for node in tree.get("tree", [])
                    if node.get("type") == "blob" and node.get("mode") != "120000"
                    and regular_path(node.get("path"))}, key=lambda p: (p.count("/"), p.casefold()))
    paths = {path.casefold(): path for path in files}
    description = short(info.get("description"), 500)
    topics = {v.lower() for v in (info.get("topics") or []) if isinstance(v, str)}
    evidence = {kind: [] for kind in TYPES}
    for path in files:
        if PurePosixPath(path).name.upper() == "SKILL.MD" and len(evidence["skill"]) < 6:
            evidence["skill"].append(path)
    topic_signals = {"skill": {"agent-skills", "codex-skills", "claude-skills", "agent-skill"},
                     "mcp": {"mcp-server", "mcp-servers", "model-context-protocol-server"},
                     "component": {"ui-components", "component-library", "ui-library", "react-component-library",
                                   "shadcn-registry", "react-components", "vue-components", "web-components"}}
    for kind, signals in topic_signals.items():
        evidence[kind].extend(f"GitHub topic: {topic}" for topic in sorted(topics & signals))
    if MCP_DESCRIPTION.search(description):
        evidence["mcp"].append("GitHub 描述中声明 MCP Server")
    if UI_DESCRIPTION.search(description):
        evidence["component"].append("GitHub 描述中声明组件库")
    candidates = {
        "mcp": [p for p in files if PurePosixPath(p.casefold()).name in {".mcp.json", "mcp.json", "server.json"}][:4],
        "component": [p for p in files if PurePosixPath(p.casefold()).name == "registry.json"][:3],
    }
    for kind, manifests in candidates.items():
        if evidence[kind]:
            continue
        for path in manifests:
            doc = read_manifest(fetcher, repo, revision, path)
            if (mcp_manifest(path, doc) if kind == "mcp" else ui_manifest(doc)):
                evidence[kind].append(path)
    if not evidence["mcp"] and "package.json" in paths:
        manifest = read_manifest(fetcher, repo, revision, paths["package.json"])
        deps = manifest.get("dependencies") or {}
        name = short(manifest.get("name"), 100)
        if isinstance(deps, dict) and "@modelcontextprotocol/sdk" in deps and (
                MCP_DESCRIPTION.search(short(manifest.get("description"), 500)) or
                re.search(r"(?:^|[/_-])mcp[-_]server(?:$|[-_])", name, re.I)):
            evidence["mcp"].append(paths["package.json"])
    license_info = info.get("license") or {}
    license_field = license_info.get("spdx_id") or "unknown"
    return {
        "repo": repo, "url": f"https://github.com/{repo}", "revision": revision,
        "description": description, "default_branch": info["default_branch"], "license": license_field,
        "detected": [kind for kind in TYPES if evidence[kind]], "evidence": evidence,
        "partial": bool(tree.get("truncated")), "readme": paths.get("readme.md"),
        "license_path": github_license_path(files),
    }


def repository_scan(knowledge, args):
    return inspect_repository(knowledge, repository_name(args.get("url")), int(time.monotonic() / 120))


def repository_import(knowledge, args):
    kinds = args.get("types")
    if not isinstance(kinds, list) or not kinds or len(kinds) > len(TYPES) or any(
            not isinstance(kind, str) or kind not in TYPES for kind in kinds) or len(set(kinds)) != len(kinds):
        raise ValueError("请选择 Skill、MCP 或组件中的归类板块。")
    review = repository_scan(knowledge, args)
    if args.get("revision") != review["revision"]:
        raise ValueError("仓库版本已变更，请重新识别后收录。")
    repo, revision = review["repo"], review["revision"]
    notice, readme = b"", b""
    lic_path = review["license_path"]
    if review["license"] == "MIT" and lic_path and review["readme"]:
        fetcher = Fetcher()
        candidate = read_pinned(fetcher, repo, revision, lic_path, limit=64000)
        if mit_notice(candidate):
            notice = candidate
            readme = read_pinned(fetcher, repo, revision, review["readme"], limit=320000)
    notice_sha = knowledge.write_blob(notice) if notice else None
    archived = []
    for kind in kinds:
        signals = review["evidence"][kind]
        body = [
            f"# {repo}", "", review["description"], "",
            f"- 上游：[GitHub 仓库]({review['url']})",
            f"- 归类：{TYPES[kind]}",
            f"- 分支：{review['default_branch']}",
            f"- 版本：{revision}",
            f"- GitHub 许可标注：{review['license']}",
            "", "## 识别依据", "",
            *([f"- {signal}" for signal in signals] or ["- 用户手动选择此类别。"]),
        ]
        if not readme and review["readme"]:
            upstream = pinned_url(repo, revision, review["readme"])
            body.extend(["", f"[打开上游 README]({upstream})"])
        elif readme:
            upstream = pinned_url(repo, revision, review["readme"])
            body.extend(["", f"## [上游 README]({upstream})", "", readme.decode("utf-8-sig", "replace")])
        meta = {"type": kind, "source": "github-repository", "source_url": review["url"], "title": repo,
                "category": "GitHub 仓库", "description": review["description"], "upstream_version": revision,
                "notice_sha256": notice_sha, "license": review["license"], "author": repo.split("/")[0],
                "license_url": pinned_url(repo, revision, lic_path) if lic_path else "",
                "tags": ["GitHub", TYPES[kind]], "ext": ".md", "filename": "repository.md"}
        resource, status = knowledge.save(f"github-repository:{repo}:{kind}", meta, "\n".join(body).encode())
        archived.append({**resource, "change": status})
    return {"items": archived, "readme_downloaded": bool(readme)}

