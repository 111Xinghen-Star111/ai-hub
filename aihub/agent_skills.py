"""Read-only Skill inventories for locally configured coding agents."""
import os
import re
import stat
from collections import defaultdict
from pathlib import Path

import yaml

from .adapter_inventory import plugin_dirs, project_chain, skill_id, yaml_data
from .adapter_store import no_link
from .knowledge import digest
from .knowledge_content import extract, redact


# User roots and project roots of Agent Skills. Shared paths are reported separately.
AGENTS = {
    "codex": ("Codex", (), ()),
    "claude-code": ("Claude Code", (".claude/skills",), (".claude/skills",)),
    "cursor": ("Cursor", (".cursor/skills",), (".cursor/skills",)),
    "gemini-cli": ("Gemini CLI", (".gemini/skills",), (".gemini/skills",)),
    "github-copilot": ("GitHub Copilot", (".copilot/skills",), (".github/skills",)),
    "opencode": ("OpenCode", (".config/opencode/skills", ".config/opencode/skill"),
                 (".opencode/skills", ".opencode/skill")),
    "cline": ("Cline", (".cline/skills", "Documents/Cline/Skills"), (".cline/skills", ".clinerules/skills")),
    "windsurf": ("Windsurf", (".codeium/windsurf/skills", ".codeium/windsurf/global_skills"), (".windsurf/skills",)),
    "roo-code": ("Roo Code", (".roo/skills",), (".roo/skills",)),
    "antigravity": ("Antigravity", (".gemini/config/skills", ".gemini/antigravity/skills",
                                  ".gemini/antigravity/global_skills"), (".agent/skills",)),
    "kiro": ("Kiro", (".kiro/skills",), (".kiro/skills",)),
    "qwen-code": ("Qwen Code", (".qwen/skills",), (".qwen/skills",)),
    "openclaw": ("OpenClaw", (".openclaw/skills",), ()),
    "hermes": ("Hermes Agent", (".hermes/skills",), ()),
    "qoder": ("Qoder", (".qoder/skills", ".qoder-cn/skills"), (".qoder/skills",)),
    "deepseek-harness": ("DeepSeek Harness", (".dsh/skills",), (".dsh/skills",)),
    "workbuddy": ("WorkBuddy", (".workbuddy/skills",), (".workbuddy/skills",)),
    "shared": ("", (".agents/skills", ".config/agents/skills"), (".agents/skills",)),
}
SKIP = {"node_modules", "__pycache__", ".git"}
MAX_SKILL = 512 * 1024
MAX_DIRS = 1800
HEADER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.S)


def absolute_env(key):
    value = os.environ.get(key)
    return Path(value) if value and Path(value).is_absolute() else None


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def plain_dir(path):
    try:
        no_link(path)
        return path.is_dir()
    except (OSError, ValueError):
        return False


def roots(home, environments):
    projects = sorted({Path(e["project"]) for e in environments if e.get("project")})
    result = defaultdict(list)
    for key, (_, user, workspace) in AGENTS.items():
        result[key].extend((home / path, "user", "") for path in user)
        for project in projects:
            result[key].extend((project / path, "project", str(project)) for path in workspace)
    xdg = absolute_env("XDG_CONFIG_HOME")
    if xdg:
        result["opencode"].extend((xdg / "opencode" / name, "user", "") for name in ("skills", "skill"))
        result["shared"].append((xdg / "agents/skills", "user", ""))
    for key, setting, suffix in (
        ("claude-code", "CLAUDE_CONFIG_DIR", "skills"),
        ("opencode", "OPENCODE_CONFIG_DIR", "skills"),
        ("gemini-cli", "GEMINI_CLI_HOME", ".gemini/skills"),
        ("openclaw", "OPENCLAW_STATE_DIR", "skills"),
    ):
        location = absolute_env(setting)
        if location:
            result[key].append((location / suffix, "user", ""))
    for project in projects:
        result["shared"].extend((parent / ".agents/skills", "project", str(parent))
                                for parent in project_chain(project) if parent != project)
    if os.name == "nt":
        program_data = absolute_env("PROGRAMDATA") or Path("C:/ProgramData")
        result["shared"].append((program_data / "agents/skills", "admin", ""))
    claude = absolute_env("CLAUDE_CONFIG_DIR") or home / ".claude"
    for group, base in (("claude-code", claude), ("workbuddy", home / ".workbuddy")):
        if plain_dir(base / "plugins/cache"):
            try:
                for name, release in plugin_dirs({"home": str(base)}):
                    root = release if group == "workbuddy" and (release / "SKILL.md").is_file() else release / "skills"
                    result[group].append((root, "plugin", name))
            except (OSError, ValueError):
                continue
    gemini = absolute_env("GEMINI_CLI_HOME") or home
    for group, directory in (
        ("gemini-cli", gemini / ".gemini/extensions"),
        ("antigravity", home / ".gemini/config/plugins"),
    ):
        if plain_dir(directory):
            try:
                result[group].extend((plugin / "skills", "plugin", plugin.name)
                                     for plugin in sorted(directory.iterdir())[:100] if plain_dir(plugin))
            except OSError:
                continue
    result["antigravity"].append((home / ".gemini/antigravity/builtin/skills", "plugin", "Antigravity"))
    return result


def files(root, approved):
    """Follow only explicit Skill directory aliases inside known Skill roots."""
    pending = [(root, root, 0)]
    visited = set()
    count = 0
    while pending and count < MAX_DIRS:
        current, display, depth = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        count += 1
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if entry.name in SKIP or (entry.name.startswith(".") and entry.name != ".system"):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                        name = Path(entry.path)
                        shown = display / entry.name
                        if entry.name.casefold() == "skill.md" and not linked(info) and stat.S_ISREG(info.st_mode):
                            yield name, shown
                        elif depth < 8 and stat.S_ISDIR(info.st_mode) and not linked(info):
                            pending.append((name, shown, depth + 1))
                        elif depth < 8 and linked(info):
                            resolved = name.resolve(strict=True)
                            if any(resolved == base or resolved.is_relative_to(base) for base in approved) and plain_dir(resolved):
                                pending.append((resolved, shown, depth + 1))
                    except (OSError, RuntimeError, ValueError):
                        continue
        except OSError:
            continue


def skill_bytes(path, limit):
    no_link(path)
    with path.open("rb") as stream:
        return stream.read(limit + 1)


def skill_text(path, header_only=False):
    raw = skill_bytes(path, 128 * 1024 if header_only else MAX_SKILL)
    if header_only:
        return raw[:128 * 1024].decode("utf-8-sig", "ignore")
    if len(raw) > MAX_SKILL:
        raise ValueError("Skill 正文超过本机预览上限。")
    return raw.decode("utf-8-sig")


def skill_metadata(path):
    try:
        header = HEADER.match(skill_text(path, header_only=True))
        metadata = yaml_data(header[1]) if header else {}
    except (OSError, ValueError, yaml.YAMLError, RecursionError, TypeError):
        metadata = {}
    name = metadata.get("name")
    description = metadata.get("description")
    valid = isinstance(name, str) and bool(name.strip()) and isinstance(description, str) and bool(description.strip())
    return {"id": skill_id(path), "name": redact(name)[:160] if valid else path.parent.name,
            "description": redact(description)[:1000] if valid else "", "valid_metadata": valid}


def add_skill_purposes(items, purposes):
    if not purposes:
        return
    lookup = {}
    for item in items:
        path = item.get("path")
        if not path:
            continue
        if path not in lookup:
            lookup[path] = ""
            try:
                raw = skill_bytes(Path(path), MAX_SKILL)
                if len(raw) <= MAX_SKILL:
                    archive, _ = extract(raw, ".md")
                    lookup[path] = purposes.get(digest(archive), "")
            except (OSError, ValueError):
                continue
        if lookup[path]:
            item["description_zh"] = lookup[path]


def discover_agents(adapter):
    home = Path.home()
    environments = [entry for entry in adapter.environments()["items"] if entry["exists"]]
    layout = roots(home, environments)
    approved = {path.resolve() for entries in layout.values() for path, _, _ in entries if plain_dir(path)}
    # The application data directory can sit next to the user's local shared Skill store.
    storage = adapter.data.parent
    approved.update(p.resolve() for p in (storage/"skills", storage/".agents/skills") if plain_dir(p))
    grouped = defaultdict(dict)
    cache = {}
    warnings = []

    def add(group, path, display, scope, project):
        if path not in cache:
            cache[path] = skill_metadata(path)
        doc = grouped[group].setdefault(cache[path]["id"], {**cache[path], "path": str(path), "locations": []})
        record = {"path": str(display), "scope": scope}
        if group == "codex":
            record["environment"] = project
        elif scope == "project":
            record["project"] = project
        elif project:
            record["plugin"] = project
        if record not in doc["locations"]:
            doc["locations"].append(record)

    for group, entries in layout.items():
        for root, scope, project in dict.fromkeys(entries):
            if not plain_dir(root):
                continue
            for path, display in files(root.resolve(), approved):
                add(group, path, display, scope, project)

    shared_roots = [path.resolve() for path, _, _ in layout["shared"] if plain_dir(path)]
    for env in environments:
        try:
            rows = adapter.inventory(env, "skill")["items"]
        except (OSError, ValueError):
            warnings.append(env["label"])
            continue
        for row in rows:
            path = Path(row["path"])
            if any(path.is_relative_to(base) for base in shared_roots):
                continue
            try:
                no_link(path)
                add("codex", path, path, row["scope"], env["label"])
            except (OSError, ValueError):
                continue

    groups = []
    for key, (label, _, _) in AGENTS.items():
        items = sorted(grouped[key].values(), key=lambda r: (r["name"].casefold(), r["path"].casefold()))
        if items or key == "codex":
            groups.append({"id": key, "label": label, "items": items, "total": len(items)})
    return {"groups": groups, "warnings": warnings, "supported": [spec[0] for spec in AGENTS.values() if spec[0]]}


def agent_detail(adapter, agent, id_):
    if not isinstance(agent, str) or agent not in AGENTS or not isinstance(id_, str) or not re.fullmatch(r"skill-[0-9a-f]{20}", id_):
        raise ValueError("无效的 Agent Skill 标识。")
    inventory = discover_agents(adapter)["groups"]
    for group in inventory:
        if agent == group["id"]:
            for item in group["items"]:
                if id_ == item["id"]:
                    return {**item, "content": redact(skill_text(Path(item["path"])))}
    raise ValueError("此 Agent 的 Skill 已移除或路径已变化，请重新扫描。")

