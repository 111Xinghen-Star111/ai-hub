"""Scoped discovery. Lookup never initializes a server or runs a skill script."""
import json
import os
import re
import shutil
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from .adapter_store import AdapterError, no_link, read_config, sha, short_id


NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
ENV = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")
SAFE_ARG = {"-B", "-m", "-y", "--stdio", "--help", "--version", "mcp", "stdio"}
SECRET_FLAG = re.compile(r"token|passw|secret|credential|api[_-]?key|auth|cookie", re.I)


def identifier(value):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise AdapterError("invalid_id", "资源标识无效。")
    return value


def skill_id(path):
    return short_id("skill", os.path.normcase(str(path.resolve())))


def mapping(value):
    return value if isinstance(value, Mapping) else {}


def string_list(value, limit=100):
    if not isinstance(value, (list, tuple)) or len(value) > limit:
        return []
    return [s for s in value if isinstance(s, str) and 0 < len(s) <= 256]


def project_chain(project):
    chain = []
    for folder in (project, *project.parents):
        chain.append(folder)
        if (folder / ".git").exists() or folder.parent == folder:
            break
    # Without a VCS root Codex scopes the project to cwd.
    if not (chain[-1] / ".git").exists():
        return [project]
    return list(reversed(chain))


def config_layers(env):
    home = Path(env["home"])
    path = home / "config.toml"
    raw, doc = read_config(path)
    layers = [(path, raw, doc, "user")]
    chain = project_chain(Path(env["project"])) if env.get("project") else []
    trusted = False
    for entry in reversed(chain):
        for location, settings in mapping(doc.get("projects")).items():
            if os.path.normcase(str(Path(location))) == os.path.normcase(str(entry)):
                level = mapping(settings).get("trust_level")
                if level in {"trusted","untrusted"}:
                    trusted = level == "trusted"
                    break
        else:
            continue
        break
    if trusted:
        for folder in chain:
            path = folder / ".codex" / "config.toml"
            raw, doc = read_config(path)
            layers.append((path, raw, doc, "project"))
    return layers, trusted


def layers_hash(layers):
    return sha("\n".join(str(path) + "|" + sha(raw) for path, raw, _, _ in layers).encode())


def deep_merge(dest, update):
    for key, item in update.items():
        if isinstance(item, Mapping) and isinstance(dest.get(key), dict):
            deep_merge(dest[key], item)
        else:
            dest[key] = item.unwrap() if hasattr(item, "unwrap") else item


def plugin_dirs(env):
    base = Path(env["home"]) / "plugins" / "cache"
    result = []
    if not base.is_dir():
        return result
    for plugin in sorted(base.glob("*/*")):
        if not plugin.is_dir():
            continue
        releases = [p for p in plugin.iterdir() if p.is_dir() and not p.name.startswith(".")]
        def version_key(p):
            return [tuple((1,int(s)) if s.isdigit() else (0,s) for s in re.split(r"(\d+)",p.name))]
        if releases:
            latest = max(releases, key=version_key)
            result.append((plugin.name+"@"+plugin.parent.name, latest))
    return result


def yaml_data(text):
    # YAML aliases add no value here and can create recursive or expanding trees.
    if len(text)>128*1024 or any(isinstance(x, (yaml.tokens.AnchorToken,yaml.tokens.AliasToken)) for x in yaml.scan(text)):
        raise ValueError("unsupported_yaml")
    return dict(mapping(yaml.safe_load(text)))


def read_skill(path, with_content=False):
    meta, text, problems, refs = {}, "", [], []
    tools, commands, declared_conflicts = [], [], []
    try:
        if path.stat().st_size > 512*1024:
            raise ValueError()
        text = path.read_text(encoding="utf-8-sig")
        parts = re.match(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
        if not parts:
            raise ValueError()
        meta = yaml_data(parts.group(1))
        if not all(isinstance(meta.get(k),str) and meta[k].strip() for k in ("name","description")):
            raise ValueError()
        agent = path.parent / "agents" / "openai.yaml"
        if agent.is_file():
            no_link(agent)
            if agent.stat().st_size > 128*1024:
                raise ValueError()
            deps = mapping(yaml_data(agent.read_text(encoding="utf-8-sig")).get("dependencies"))
            tools.extend(str(v["value"]) for v in deps.get("tools",[]) if isinstance(v,dict) and v.get("type")=="mcp" and isinstance(v.get("value"),str))
        custom = mapping(mapping(meta.get("metadata")).get("dependencies"))
        commands = string_list(custom.get("commands"))
        tools.extend(string_list(custom.get("mcp")))
        refs = string_list(custom.get("files"))
        declared_conflicts = string_list(mapping(meta.get("metadata")).get("conflicts"))
        refs.extend(re.findall(r"\]\((?:\./)?((?:scripts|references|assets)/[^()\s#]{1,200})(?:#[^)]*)?\)",text))
        refs.extend(re.findall(r"(?:^|\s)\x60((?:scripts|references|assets)/[\w./-]{1,200})\x60",text))
    except (OSError, ValueError, yaml.YAMLError, RecursionError, TypeError):
        problems.append("SKILL.md 格式或依赖声明无效")
    missing = []
    for ref in set(refs):
        dest = (path.parent / ref).resolve()
        if not dest.is_relative_to(path.parent.resolve()) or not dest.is_file():
            missing.append(ref)
    missing += [c for c in commands if not shutil.which(c)]
    metadata = mapping(meta.get("metadata"))
    result = {"name":str(meta.get("name",path.parent.name))[:160],"description":str(meta.get("description",""))[:1200],
              "version":str(metadata.get("version",meta.get("version","")))[:80],"errors":problems,
              "dependencies":{"commands":commands,"mcp":sorted(set(tools))[:80],"files":sorted(set(refs))[:120],"missing":sorted(set(missing))},
              "conflicts":declared_conflicts,"path":str(path)}
    if with_content:
        result["content"] = text
    return result


def skill_paths(root):
    if not root.is_dir():
        return
    for current, dirs, files in os.walk(root, followlinks=False):
        base = Path(current)
        dirs[:] = [] if len(base.relative_to(root).parts)>=8 else [
            d for d in sorted(dirs) if (not d.startswith(".") or d==".system")
            and d not in {"node_modules","__pycache__",".git"} and not (base/d).is_symlink()
            and not getattr((base/d).stat(follow_symlinks=False),"st_file_attributes",0) & 0x400]
        if "SKILL.md" in files and not (base/"SKILL.md").is_symlink():
            yield base/"SKILL.md"


def mcp_config(layers):
    configs, scopes = {}, {}
    for _,_,doc,scope in layers:
        for name, value in mapping(doc.get("mcp_servers")).items():
            if isinstance(value, Mapping):
                deep_merge(configs.setdefault(name,{}),value)
                scopes[name]=scope
    return configs,scopes


def safe_cmd(value):
    if not isinstance(value,str):
        return ""
    executable = Path(value).name
    if not NAME.fullmatch(executable) or SECRET_FLAG.search(executable) or re.search(r"[A-Za-z0-9_-]{38,}",executable):
        return "[已隐藏]"
    return executable


def public_config(config):
    result = {"enabled":config.get("enabled",True)}
    if "command" in config:
        result["command"] = safe_cmd(config["command"])
        result["args"]=[s if isinstance(s,str) and (s in SAFE_ARG or re.fullmatch(r"--[a-z][a-z-]{0,25}",s) and not SECRET_FLAG.search(s)) else "[已隐藏]" for s in config.get("args",[])[:80]] if isinstance(config.get("args",[]),list) else []
    if isinstance(config.get("url"),str):
        try:
            u = urlsplit(config["url"])
            result["url"] = f"{u.scheme}://{u.hostname or ''}" + (f":{u.port}" if u.port else "") + ("/[已隐藏]" if u.path not in {"","/"} or u.query or u.fragment else "")
        except ValueError:
            result["url"]="[已隐藏]"
    for key in ("enabled_tools","disabled_tools","env_vars"):
        if key in config:
            result[key]=string_list(config[key])
    if isinstance(config.get("bearer_token_env_var"),str) and ENV.fullmatch(config["bearer_token_env_var"]):
        result["bearer_token_env_var"]=config["bearer_token_env_var"]
    result["env_names"]=sorted(str(k) for k in mapping(config.get("env")) if ENV.fullmatch(str(k)))[:80]
    result["requires_credentials"]=bool(config.get("env") or config.get("http_headers") or config.get("env_http_headers") or config.get("bearer_token_env_var"))
    return result


def mcp_row(name,config,scope,source="config",can_write=True):
    enabled=config.get("enabled",True)
    stdio, http = isinstance(config.get("command"),str) and bool(config["command"]), isinstance(config.get("url"),str) and bool(config["url"])
    clean=public_config(config)
    issues=[]
    if bool(stdio)==bool(http) or not isinstance(enabled,bool):
        issues.append("服务传输或启用字段无效")
    if stdio and (not isinstance(config.get("args",[]),list) or any(not isinstance(s,str) for s in config.get("args",[]))):
        issues.append("启动参数必须是数组")
    missing=[]
    if stdio and not shutil.which(config["command"]):
        missing.append("command")
    if http:
        try:
            parsed=urlsplit(config["url"])
            if parsed.scheme not in {"https","http"} or not parsed.hostname:
                issues.append("HTTP 地址无效")
        except ValueError:
            issues.append("HTTP 地址无效")
    return {"id":name,"name":name,"kind":"mcp","scope":scope,"source":source,"enabled":enabled if isinstance(enabled,bool) else None,
            "managed":source=="aihub","mutable":can_write and bool(NAME.fullmatch(name)),"protected":name=="aihub","transport":"stdio" if stdio else "streamable_http" if http else "unknown",
            "errors":issues,"dependencies":{"missing":missing},"config":clean,"state":"invalid" if issues else "disabled" if enabled is False else "dependency_missing" if missing else "configured",
            "client_state":"unknown","description":"","conflicts":[],"favorite":False}


def list_servers(env,layers,store):
    cfg,scopes=mcp_config(layers)
    rows = [mcp_row(name,value,scopes[name],"aihub" if store.get("mcp_owned",env["id"]+"|"+name) else "config",env["writable"]) for name,value in cfg.items()]
    plugins={}
    for _,_,doc,_ in layers:
        deep_merge(plugins,mapping(doc.get("plugins")))
    for plugin,path in plugin_dirs(env):
        mcp_path=path/".mcp.json"
        if not mcp_path.is_file() or mcp_path.stat().st_size>512*1024:
            continue
        try:
            no_link(mcp_path)
            spec=mapping(json.loads(mcp_path.read_text(encoding="utf-8-sig")))
            for name,v in mapping(spec.get("mcpServers",spec)).items():
                if not isinstance(v,Mapping) or not isinstance(name,str):
                    continue
                options=mapping(plugins.get(plugin))
                policy=mapping(mapping(options.get("mcp_servers")).get(name))
                allowed=v.get("enabled",True) is True
                enabled=policy.get("enabled") if allowed else False
                row=mcp_row(name,v,"plugin","plugin_cache",False)
                row.update(id="plugin:"+plugin+":"+name,plugin=plugin,enabled=enabled,
                           state="discovered" if enabled is None else "configured" if enabled else "disabled",
                           toggle_supported=allowed and bool(NAME.fullmatch(name)))
                rows.append(row)
        except (OSError,ValueError,UnicodeError):
            continue
    return rows


def skill_roots(env,store):
    home=Path(env["home"])
    roots=[(home/"skills","user","codex",True)]
    if env.get("system_profile"):
        roots.append((Path.home()/".agents"/"skills","user","agents",True))
        if os.name=="nt":
            roots.append((Path(os.environ.get("PROGRAMDATA","C:/ProgramData"))/"agents"/"skills","admin","admin",False))
    if env.get("project"):
        for parent in project_chain(Path(env["project"])):
            roots.extend([(parent/".agents"/"skills","project","agents",True),(parent/".codex"/"skills","project","codex",True)])
    for plugin,path in plugin_dirs(env):
        roots.append((path/"skills","plugin",plugin,False))
    for extra in env.get("roots",[]):
        roots.append((Path(extra),"custom","catalog",False))
    return roots


def list_skills(env, layers, store, detailed_id=None):
    toggles, by_name={},{}
    user_toggles={}
    for _,_,doc,scope in layers:
        rows=mapping(doc.get("skills")).get("config",[])
        if isinstance(rows,list):
            for row in rows:
                row=mapping(row)
                if isinstance(row.get("path"),str):
                    path=os.path.normcase(str(Path(row["path"])))
                    toggles[path]=row.get("enabled",True)
                    if scope=="user":
                        user_toggles[path]=toggles[path]
                elif isinstance(row.get("name"),str):
                    by_name[row["name"]]=row.get("enabled",True)
    configs,_=mcp_config(layers)
    result,seen=[],set()
    for base,scope,source,mutable in skill_roots(env,store):
        for p in skill_paths(base):
            id_=skill_id(p)
            if id_ in seen:
                continue
            seen.add(id_)
            entry=read_skill(p,detailed_id==id_)
            owner=store.get("skill_owned",env["id"]+"|"+id_)
            path=os.path.normcase(str(p))
            enabled=user_toggles.get(path,toggles.get(path,by_name.get(entry["name"],True)))
            unknown=scope in {"plugin","custom"}
            if scope=="plugin" and path in toggles:
                unknown=False
            writable=mutable and ".system" not in p.relative_to(base).parts
            for dep in entry["dependencies"]["mcp"]:
                if dep not in configs or not configs[dep].get("enabled",True):
                    entry["dependencies"]["missing"].append("mcp:"+dep)
            pending=store.get("pending",env["id"]+"|"+id_)
            state="invalid" if entry["errors"] else "discovered" if unknown else "disabled" if not enabled else "dependency_missing" if entry["dependencies"]["missing"] else "enabled"
            favorite=store.get("favorite",env["id"]+"|"+id_)
            if favorite is None:
                favorite=entry["name"] in store.get("settings","portable_favorites",[])
            entry.update(id=id_,kind="skill",scope=scope,source="aihub" if owner else source,enabled=None if unknown else enabled,
                         managed=bool(owner),mutable=writable and env["writable"],protected=False,installed=scope!="custom",state=state,
                         toggle_supported=scope!="custom",
                         client_state="pending_reload" if pending else "unknown",favorite=bool(favorite))
            result.append(entry)
    names=Counter(x["name"] for x in result)
    installed=set(names)
    for x in result:
        x["conflicts"]=[v for v in x["conflicts"] if v in installed]
        if names[x["name"]]>1:
            x["conflicts"].append("duplicate_name")
    return result
