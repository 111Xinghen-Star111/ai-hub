"""Local client adapter contract. Only this adapter knows Codex's TOML layout."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from .adapter_config import apply, current, open_ops, private_ops, spec, state
from .adapter_diagnostics import SAFE_TESTS, diagnose, fingerprint
from .adapter_inventory import (ENV, NAME, SECRET_FLAG, config_layers, identifier,
    layers_hash, list_servers, list_skills, mcp_config, public_config, read_skill, skill_id)
from .adapter_skills import digest_bundle, skill_operation
from .adapter_store import (AdapterError, Store, config_bytes, no_link, now, read_config,
    replace_config, require_authorization, sha, short_id)


class ClientAdapter(Protocol):
    def dispatch(self, action:str, args:dict) -> dict: ...


def token():
    return uuid.uuid4().hex


def target_path(env):
    if env.get("project") and not env.get("skill_user_target"):
        return Path(env["project"])/".codex"/"config.toml"
    return Path(env["home"])/"config.toml"


def toggle_supported(row,env):
    return row.get("toggle_supported",bool(NAME.fullmatch(row["id"]))) and env["writable"]


def blocked_enable(row,single=False):
    conflicts=[conflict for conflict in row["conflicts"] if not single or conflict!="duplicate_name"]
    return row["errors"] or conflicts or (row["dependencies"]["missing"] if not single or not row.get("plugin") else [])


def instance_env(root):
    """A clean subprocess profile for version and isolated Codex checks."""
    home=root/"profile"
    temp=root/"tmp"
    for directory in (home,temp):
        directory.mkdir(parents=True,exist_ok=True)
    keep=("PATH","SystemRoot","WINDIR","COMSPEC","PATHEXT","SYSTEMDRIVE","PROCESSOR_ARCHITECTURE","NUMBER_OF_PROCESSORS")
    result={k:v for k,v in os.environ.items() if k.upper() in {n.upper() for n in keep}}
    result.update({key:str(home) for key in ("HOME","USERPROFILE","APPDATA","LOCALAPPDATA","XDG_CACHE_HOME","XDG_CONFIG_HOME","CODEX_HOME")})
    result.update(TEMP=str(temp),TMP=str(temp),PYTHONDONTWRITEBYTECODE="1",GIT_CONFIG_NOSYSTEM="1",NO_COLOR="1")
    return result


class CodexAdapter:
    def __init__(self,data:Path):
        self.data=Path(data).resolve()
        self.root=self.data/"adapters"/"codex"
        self.store=Store(self.root)
        (self.root/"home").mkdir(exist_ok=True)

    def environments(self):
        isolated={"id":"isolated","label":"AI Hub 独立 Codex","home":str(self.root/"home"),
                  "scope":"isolated","project":None,"writable":True,"system_profile":False}
        user_home=Path(os.environ.get("CODEX_HOME") or Path.home()/".codex").resolve()
        user={"id":"user","label":"当前用户 Codex","home":str(user_home),"scope":"user","project":None,
              "writable":bool(self.store.get("write_grant","user")),"system_profile":True}
        items=[isolated,user]+self.store.all("environment")
        selected=self.store.get("settings","selected","isolated")
        for env in items:
            env["config_path"]=str(target_path(env))
            env["exists"]=Path(env["home"]).is_dir()
        return {"items":items,"selected":selected}

    def env(self,id_=None):
        options=self.environments()
        choice=id_ or options["selected"]
        for row in options["items"]:
            if row["id"]==choice:
                return row
        raise AdapterError("unknown_environment","未找到指定的 Codex 配置环境。")

    def environment_action(self,action,args):
        if action=="add":
            raw=Path(str(args.get("home","")))
            if not raw.is_absolute() or not raw.is_dir():
                raise AdapterError("invalid_environment","请选择现有的 CODEX_HOME 绝对目录。")
            home=raw.resolve()
            project=None
            if args.get("project"):
                raw_project=Path(str(args["project"]))
                if not raw_project.is_absolute() or not raw_project.is_dir():
                    raise AdapterError("invalid_environment","项目目录无效。")
                project=str(raw_project.resolve())
            for e in self.environments()["items"]:
                if Path(e["home"])==home and e.get("project")==project:
                    return e
            id_=short_id("env",str(home)+"|"+str(project))
            user=self.env("user")
            system=home==Path(user["home"])
            row={"id":id_,"label":str(args.get("label") or (Path(project).name if project else home.name))[:120],
                 "home":str(home),"project":project,"scope":"project" if project else "custom",
                 "writable":not system or bool(project),"system_profile":system}
            self.store.put("environment",id_,row)
            return row
        env=self.env(args.get("environment"))
        if action=="select":
            self.store.put("settings","selected",env["id"])
            return env
        if action=="authorize":
            require_authorization(args)
            if env["id"]!="user":
                raise AdapterError("unsupported","此设置仅用于真实用户配置环境。")
            self.store.put("write_grant","user",args.get("writable") is True)
            return self.env("user")
        if action=="roots":
            require_authorization(args)
            key=env["id"]
            roots=args.get("roots")
            if not isinstance(roots,list) or len(roots)>8 or any(not isinstance(p,str) or not Path(p).is_absolute() or not Path(p).is_dir() for p in roots):
                raise AdapterError("invalid_environment","仅支持最多八个本地 Skill 目录。")
            self.store.put("roots",key,[str(Path(p).resolve()) for p in roots])
            return {"environment":key,"roots":self.store.get("roots",key)}
        raise AdapterError("unsupported","未实现的配置环境操作。")

    def write_access(self,env,args,shared=False):
        if not env["writable"] or (env.get("skill_user_target") and env.get("system_profile") and not self.env("user")["writable"]):
            raise AdapterError("read_only","此环境为只读，请先在客户端设置中授权目标配置。")
        no_link(target_path(env))
        if env.get("project") and not config_layers(env)[1]:
            raise AdapterError("project_untrusted","Codex 尚未信任该项目，项目层配置不会生效。")
        if (shared or env["scope"]!="isolated") and args.get("ack_shared") is not True:
            raise AdapterError("shared_scope","此配置可被其他 Codex 进程共享，需要确认影响范围。")

    def inventory(self,env,kind=None,id_=None):
        env=dict(env,roots=self.store.get("roots",env["id"],[]))
        layers,trusted=config_layers(env)
        skills=list_skills(env,layers,self.store,id_) if kind!="mcp" else []
        mcp=list_servers(env,layers,self.store) if kind!="skill" else []
        for row in skills+mcp:
            row["toggle_writable"]=bool(toggle_supported(row,env) and (not env.get("project") or trusted))
        if env.get("project") and env.get("system_profile") and not self.env("user")["writable"]:
            for row in skills:
                row["toggle_writable"]=False
        for m in mcp:
            if self.store.get("pending",env["id"]+"|"+m["id"]):
                m["client_state"]="pending_reload"
        observed=self.store.get("client_observation",env["id"])
        if observed and observed.get("config_hash")==layers_hash(layers):
            earlier={s["id"]:s for s in observed["skills"]}
            for item in skills:
                prior=earlier.get(item["id"])
                if prior and sha(Path(item["path"]).read_bytes())==prior["file_hash"]:
                    item.update(client_state="recognized_in_probe",client_enabled=prior["enabled"],client_observed_at=observed["observed_at"],desktop_session="unknown")
            visible={s["id"] for s in observed["mcp"] if s["tools"]}
            for item in mcp:
                if item["id"] in visible:
                    item.update(client_state="recognized_in_probe",client_observed_at=observed["observed_at"],desktop_session="unknown")
        return {"environment":env["id"],"skills":skills,"mcp":mcp,"items":skills+mcp}

    def find(self,kind,env,id_,detailed=False):
        if not isinstance(id_,str):
            raise AdapterError("invalid_id","需要资源标识。")
        rows=self.inventory(env,kind,id_ if detailed else None)["items"]
        match=next((r for r in rows if r["id"]==id_),None)
        if match is None:
            raise AdapterError("not_found","目标资源在该环境中不存在。")
        if detailed:
            if kind=="mcp":
                match["last_probe"]=self.store.get("probe",env["id"]+"|"+id_)
            else:
                owner=self.store.get("skill_owned",env["id"]+"|"+id_,{})
                match["versions"]=owner.get("history",[])
        return match

    def capabilities(self,args):
        client=str(args.get("client","codex")).lower()
        if client!="codex":
            return {"client":client[:80],"installed":None,"compatible":False,"state":"unsupported","capabilities":{}}
        binary=shutil.which("codex")
        version,protocol=None,None
        if binary:
            cached=self.store.get("cli_version",binary)
            signature=os.stat(binary).st_mtime_ns
            if cached and cached["signature"]==signature:
                version=cached["version"]
                protocol=cached.get("protocol")
            else:
                try:
                    proc=subprocess.run([binary,"--version"],capture_output=True,timeout=5,env=instance_env(self.root/"runtime"),
                                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                    match=re.fullmatch(rb"codex-cli ([0-9A-Za-z.+-]{1,80})\s*",proc.stdout)
                    version=match[1].decode() if not proc.returncode and match else None
                except (OSError,subprocess.TimeoutExpired):
                    pass
        verified=version=="0.173.0-alpha.4.1"
        if binary and version and not verified and protocol is None:
            runtime=self.root/"runtime"
            environment=instance_env(runtime)
            with tempfile.TemporaryDirectory(prefix="schema-",dir=runtime) as temp:
                try:
                    p=subprocess.run([binary,"app-server","generate-json-schema","--out",temp],env=environment,cwd=temp,
                                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                    schema=Path(temp)/"ClientRequest.json"
                    if p.returncode or not schema.is_file():
                        protocol="missing"
                    elif schema.stat().st_size<=12*1024*1024:
                        protocol_doc=json.loads(schema.read_bytes())
                        declared={v for s in protocol_doc.get("oneOf",[]) for v in s.get("properties",{}).get("method",{}).get("enum",[])}
                        required={"config/read","skills/list","mcpServerStatus/list","mcpServer/tool/call"}
                        protocol="present" if required<=declared else "missing"
                except (OSError,ValueError,subprocess.TimeoutExpired):
                    protocol="unknown"
        if binary and (not cached or cached.get("version")!=version or cached.get("protocol")!=protocol or cached.get("signature")!=signature):
            self.store.put("cli_version",binary,{"signature":signature,"version":version,"protocol":protocol})
        incompatible=protocol=="missing"
        return {"client":"codex","installed":bool(binary),"version":version,"compatible":True if verified else False if incompatible or not binary else None,
                "state":"verified" if verified else "incompatible_protocol" if incompatible else "unverified_version" if binary else "not_installed","executable":binary,
                "tested_version":"0.173.0-alpha.4.1","observability":"文件与单独启动的 App Server；当前桌面会话不可观测",
                "capabilities":{"config_layers":["user","trusted_project"],"transports":["stdio","streamable_http"],"tool_filters":True if verified else None,
                                "desktop_hot_reload":None,"project_isolation":"仅受信任项目层；同一项目共享",
                                "app_server":True if verified or protocol=="present" else False if incompatible or not binary else None}}

    def sync(self,env):
        layers,trusted=config_layers(env)
        digest=layers_hash(layers)
        previous=self.store.get("observed",env["id"])
        local=self.store.get("last_write",env["id"])
        changed=previous is not None and previous!=digest
        self.store.put("observed",env["id"],digest)
        return {"environment":env["id"],"hash":digest,"changed":changed,"origin":"aihub" if digest==local else "external" if changed else "disk",
                "observed_at":now(),"project_trusted":trusted,"layers":[{"path":str(p),"scope":s,"hash":sha(r),"exists":p.exists()} for p,r,_,s in layers],
                "session":"unknown"}

    def plan(self,env,args):
        mode=args.get("mode","incremental")
        single=mode=="single"
        changes=args.get("changes",[])
        if mode not in {"incremental","whitelist","single"} or not isinstance(changes,list) or len(changes)>512:
            raise AdapterError("invalid_plan","变更列表或模式无效。")
        raw_scope=args.get("managed_scope")
        if single and (len(changes)!=1 or raw_scope is not None or args.get("permissions")):
            raise AdapterError("invalid_plan","单项开关只能修改一个 Skill 或 MCP。")
        if mode=="whitelist" and not isinstance(raw_scope,list):
            raise AdapterError("scope_required","白名单预设须显式选择管理范围。")
        if raw_scope is not None and (not isinstance(raw_scope,list) or len(raw_scope)>512):
            raise AdapterError("invalid_plan","管理范围无效。")
        def key(entry):
            if not isinstance(entry,dict) or entry.get("kind") not in {"skill","mcp"} or not isinstance(entry.get("id"),str):
                raise AdapterError("invalid_plan","管理范围或变更项目无效。")
            return entry["kind"],entry["id"]
        scope=set(map(key,raw_scope if raw_scope is not None else changes))
        skill_user_target=bool(single and env.get("project") and next(iter(scope))[0]=="skill")
        if skill_user_target:
            env=dict(env,skill_user_target=True)
        targets={}
        for item in changes:
            k=key(item)
            if k not in scope or type(item.get("enabled")) is not bool or k in targets:
                raise AdapterError("invalid_plan","变更越界、重复或启停值无效。")
            targets[k]=item["enabled"]
        if mode=="whitelist":
            for k in sorted(scope):
                targets.setdefault(k,False)
        permissions=args.get("permissions",{})
        if not isinstance(permissions,dict) or len(permissions)>128:
            raise AdapterError("invalid_permissions","工具权限必须按受管服务标识列出。")
        if permissions and self.capabilities({})["compatible"] is not True:
            raise AdapterError("unsupported","当前 Codex 版本的工具过滤能力尚未核实。")
        layers,trusted=config_layers(env)
        if env.get("project") and not trusted:
            raise AdapterError("project_untrusted","Codex 尚未信任该项目。")
        rows={(r["kind"],r["id"]):r for r in self.inventory(env)["items"]}
        ops,summary,warnings=[],[],[]
        for (kind,id_),desired in targets.items():
            row=rows.get((kind,id_))
            if not row:
                raise AdapterError("not_found","管理范围内有未发现的资源。",id=id_)
            if row["protected"] and not desired and not single:
                if mode=="whitelist" and (kind,id_) not in {key(i) for i in changes}:
                    warnings.append("保留受保护的 AI Hub 基础 MCP。")
                    continue
                raise AdapterError("protected","AI Hub 基础 MCP 受保护，普通预设不能停用。")
            if row["enabled"] is desired:
                continue
            if not (row["toggle_writable"] if single else row["mutable"]):
                raise AdapterError("unmanaged","目标受插件、系统或只读环境管理。",id=id_)
            if desired and blocked_enable(row,single):
                raise AdapterError("dependency_conflict","目标存在格式、依赖或名称冲突。",id=id_,missing=row["dependencies"]["missing"],conflicts=row["conflicts"])
            op=spec(kind,id_,"enabled",state(desired),row.get("path"))
            if single and kind=="mcp" and row.get("plugin"):
                op.update(plugin=row["plugin"],server=row["name"])
            ops.append(op)
            summary.append({"kind":kind,"id":id_,"name":row["name"],"field":"enabled","before":row["enabled"],"after":desired,"enabled":desired})
        effective,_=mcp_config(layers)
        for name,requested in permissions.items():
            identifier(name)
            row=rows.get(("mcp",name))
            if raw_scope is None or ("mcp",name) not in scope or not row or not row["managed"] or not row["mutable"] or row["protected"]:
                raise AdapterError("unmanaged","工具权限须限定于明确选定的 AI Hub 受管非核心 MCP。")
            fields=self.permission_fields(requested,effective[name])
            for field,values in fields.items():
                if effective[name].get(field)==values:
                    continue
                ops.append(spec("mcp",name,field,state(values)))
                summary.append({"kind":"mcp","id":name,"name":name,"field":field,"before":effective[name].get(field),"after":values})
        if summary:
            warnings.append("共享同一配置文件的其他任务可能在重载或新会话时读取这些变更。")
        if skill_user_target:
            warnings.append("Codex 从客户端主配置读取 Skill 开关。此路径的 Skill 在共享该配置的会话中也会采用新状态。")
        plan={"id":token(),"environment":env["id"],"base_hash":layers_hash(layers),"changes":summary,
              "requires_shared_ack":bool(summary),"warnings":warnings,"label":str(args.get("label","配置变更"))[:100],"created":now(),"ops":ops,"single":single,
              "skill_user_target":skill_user_target,"config_path":str(target_path(env))}
        self.store.put("plan",plan["id"],plan)
        return {k:v for k,v in plan.items() if k!="ops"}

    def _settle(self,env,record,actual):
        key=str(target_path(env))
        writes=[]
        deletes=[("inflight",key)]
        if actual==record["after_hash"]:
            record["status"]="applied"
            writes.extend([("last_write",env["id"],actual),*record["bookkeeping"]])
            for name,owner in record.get("ownership_after",{}).items():
                owner_key=env["id"]+"|"+name
                if owner is None:
                    deletes.append(("mcp_owned",owner_key))
                else:
                    writes.append(("mcp_owned",owner_key,owner))
            if record.get("plan_id"):
                writes.append(("committed",record["plan_id"],self._receipt(record)))
        else:
            record["status"]="rolled_back" if actual==record["before_hash"] else "conflict"
        writes.append(("snapshot",record["id"],record))
        self.store.update_many(writes,deletes)

    @staticmethod
    def _receipt(s):
        return {"status":"pending_reload","snapshot_id":s["id"],"environment":s["environment"],"hash":s["after_hash"],
                "verified":"config_readback","client_state":"pending_reload"}

    def _recover_write(self,env):
        prior=self.store.get("inflight",str(target_path(env)))
        if prior:
            record=self.store.get("snapshot",prior)
            if record and record["status"]=="prepared":
                self._settle(env,record,layers_hash(config_layers(env)[0]))

    def transact(self,env,ops,base,label,plan_id=None,ownership=None):
        self._recover_write(env)
        layers,_=config_layers(env)
        if layers_hash(layers)!=base:
            raise AdapterError("config_conflict","配置与预览不一致，请刷新并重新生成计划。")
        path=target_path(env)
        raw,doc=read_config(path)
        inverse=apply(doc,ops)
        if not inverse:
            return {"status":"unchanged","snapshot_id":None,"environment":env["id"]}
        output=config_bytes(doc,raw)
        post=layers_hash([(p,output if p==path else r,d,s) for p,r,d,s in layers])
        bookkeeping=[]
        for op in ops:
            key=env["id"]+"|"+op["id"]
            bookkeeping.append(("pending",key,True))
            if op["field"]=="enabled":
                name=op["id"]
                if op["kind"]=="skill" and op.get("path") and Path(op["path"]).is_file():
                    name=read_skill(Path(op["path"]))["name"]
                if NAME.fullmatch(name):
                    bookkeeping.append(("switch_target",key,{"kind":op["kind"],"id":op["id"],"name":name,"environment":env["id"]}))
        previous_owners={n:self.store.get("mcp_owned",env["id"]+"|"+n) for n in ownership or {}}
        snapshot={"id":token(),"environment":env["id"],"label":label,"created":now(),"status":"prepared",
                  "origin":"aihub","before_hash":base,"after_hash":post,"inverse":private_ops(inverse),"plan_id":plan_id,
                  "bookkeeping":bookkeeping,"ownership_before":previous_owners,"ownership_after":ownership or {},
                  "skill_user_target":bool(env.get("skill_user_target"))}
        self.store.update_many([("snapshot",snapshot["id"],snapshot),("inflight",str(path),snapshot["id"])])
        # Re-read all effective inputs immediately before the atomic target replacement.
        if layers_hash(config_layers(env)[0])!=base:
            raise AdapterError("config_conflict","提交期间配置层发生变化。")
        try:
            replace_config(path,raw,output)
            fresh,_=config_layers(env)
            verified=read_config(path)[1]
            if not all(current(verified,op)==op["desired"] for op in ops):
                raise AdapterError("verify_failed","配置写后读回校验未通过。")
            if any(sha(r)!=sha(old[1]) for (p,r,_,_),old in zip(fresh,layers) if p!=path):
                raise AdapterError("config_conflict","写后校验发现上层配置发生了变化。")
        except Exception:
            # Restore only when our exact bytes still own the target.
            if path.exists() and sha(path.read_bytes())==sha(output):
                replace_config(path,output,raw)
                snapshot["status"]="rolled_back"
            else:
                snapshot["status"]="conflict"
            self.store.update_many([("snapshot",snapshot["id"],snapshot)],[("inflight",str(path))])
            raise
        self._settle(env,snapshot,post)
        return self._receipt(snapshot)

    def commit(self,args):
        require_authorization(args)
        plan=self.store.get("plan",str(args.get("plan_id","")))
        if not plan:
            raise AdapterError("unknown_plan","变更计划不存在。")
        env=self.env(plan["environment"])
        if plan.get("skill_user_target"):
            env=dict(env,skill_user_target=True)
        self.write_access(env,args,plan["requires_shared_ack"])
        with self.store.lock(str(target_path(env))):
            self._recover_write(env)
            result=self.store.get("committed",plan["id"])
            if result:
                return result
            # Dependencies/files can change independently of TOML between preview and approval.
            if plan["ops"]:
                actual=self.inventory(env)
                rows={(r["kind"],r["id"]):r for r in actual["items"]}
                single=plan.get("single",False)
                for op in plan["ops"]:
                    row=rows.get((op["kind"],op["id"]))
                    permissions_op=op["field"] in {"enabled_tools","disabled_tools"}
                    writable=row and (row["toggle_writable"] if single else row["mutable"])
                    if not writable or (op["field"]=="enabled" and op["desired"]["value"] and blocked_enable(row,single)) or permissions_op and (not row["managed"] or row["protected"]):
                        raise AdapterError("config_conflict","资源权限、依赖或文件在预览后发生变化。")
            result=self.transact(env,plan["ops"],plan["base_hash"],plan["label"],plan_id=plan["id"])
            if result["status"]=="unchanged":
                self.store.put("committed",plan["id"],result)
            return result

    def snapshot(self,env,args):
        require_authorization(args)
        with self.store.lock(str(target_path(env))):
            layers,_=config_layers(env)
            doc=read_config(target_path(env))[1]
            ops=[]
            for row in self.inventory(env)["items"]:
                if row["mutable"] and not row["protected"]:
                    op=spec(row["kind"],row["id"],"enabled",None,row.get("path"))
                    op["desired"]=current(doc,op)
                    ops.append(op)
            digest=layers_hash(layers)
            record={"id":token(),"environment":env["id"],"label":"受管开关快照","created":now(),"origin":"aihub",
                    "before_hash":digest,"after_hash":digest,"status":"checkpoint","inverse":private_ops(ops)}
            self.store.put("snapshot",record["id"],record)
            return {"id":record["id"],"snapshot_id":record["id"],"status":"checkpoint","count":len(ops),"environment":env["id"]}

    def restore(self,args):
        require_authorization(args)
        entry=self.store.get("snapshot",str(args.get("snapshot_id","")))
        if not entry or entry["status"] not in {"applied","checkpoint"}:
            raise AdapterError("unknown_snapshot","快照不存在或没有可恢复的已提交事务。")
        env=self.env(entry["environment"])
        if entry.get("skill_user_target"):
            env=dict(env,skill_user_target=True)
        self.write_access(env,args,True)
        with self.store.lock(str(target_path(env))):
            current_hash=layers_hash(config_layers(env)[0])
            expected=entry["after_hash"]
            if entry["status"]=="checkpoint":
                reachable={expected}
                for item in reversed(self.store.all("snapshot")):
                    if item["environment"]==env["id"] and item.get("before_hash") in reachable and item.get("status")=="applied":
                        reachable.add(item.get("after_hash"))
                if current_hash in reachable:
                    expected=current_hash
            if expected!=current_hash:
                raise AdapterError("config_conflict","创建快照后配置已被其他来源修改，请手动核对差异。")
            ops=open_ops(entry["inverse"])
            result=self.transact(env,ops,expected,"恢复配置快照",ownership=entry.get("ownership_before",{}))
            result["restored_snapshot"]=entry["id"]
            return result

    def validated_config(self,raw):
        allowed={"command","args","cwd","env_vars","url","bearer_token_env_var","env_http_headers","enabled_tools","disabled_tools",
                 "enabled","startup_timeout_sec","tool_timeout_sec"}
        if not isinstance(raw,dict) or not raw or not set(raw)<=allowed:
            raise AdapterError("invalid_config","仅接受支持的 MCP 字段，凭据须通过环境变量名称引用。")
        if len(json.dumps(raw,ensure_ascii=False))>20000:
            raise AdapterError("too_large","配置超过长度限制。")
        cfg=dict(raw)
        for field in ("command","cwd","url"):
            if field in cfg and (not isinstance(cfg[field],str) or not 0<len(cfg[field])<=2048 or any(ord(c)<32 for c in cfg[field])):
                raise AdapterError("invalid_config","命令、目录或 URL 无效。")
        if "cwd" in cfg and not Path(cfg["cwd"]).is_absolute():
            raise AdapterError("invalid_config","工作目录需要绝对路径。")
        if "enabled" in cfg and not isinstance(cfg["enabled"],bool):
            raise AdapterError("invalid_config","启用值应为布尔值。")
        for key in ("args","env_vars","enabled_tools","disabled_tools"):
            if key in cfg:
                vals=cfg[key]
                if not isinstance(vals,list) or len(vals)>80 or any(not isinstance(s,str) or len(s)>2048 or "\0" in s for s in vals):
                    raise AdapterError("invalid_config","配置数组中存在无效值。")
                if key=="args" and any(SECRET_FLAG.search(s) and (s.startswith("-") or "=" in s) or re.search(r"(?i)^(bearer\s|sk-[a-z0-9]{12})",s) or "[已隐藏]" in s for s in vals):
                    raise AdapterError("credential_literal","启动参数中含有凭据字段或隐藏值，请使用环境变量。")
                pattern=ENV if key=="env_vars" else NAME
                if key!="args" and any(not pattern.fullmatch(v) for v in vals):
                    raise AdapterError("invalid_config","配置中的变量名或工具名无效。")
        if "bearer_token_env_var" in cfg and (not isinstance(cfg["bearer_token_env_var"],str) or not ENV.fullmatch(cfg["bearer_token_env_var"])):
            raise AdapterError("invalid_config","授权环境变量名称无效。")
        if "env_http_headers" in cfg:
            headers=cfg["env_http_headers"]
            if not isinstance(headers,dict) or len(headers)>24 or any(not isinstance(k,str) or not NAME.fullmatch(k) or not isinstance(v,str) or not ENV.fullmatch(v) for k,v in headers.items()):
                raise AdapterError("invalid_config","HTTP 头必须引用现有环境变量名。")
        if "url" in cfg:
            try:
                u=urlsplit(cfg["url"])
                if u.scheme not in {"http","https"} or not u.hostname or u.username or u.password or u.query or u.fragment or "[已隐藏]" in cfg["url"]:
                    raise ValueError()
                _=u.port
            except ValueError:
                raise AdapterError("invalid_endpoint","HTTP 端点须使用无凭据、无查询串的 HTTP(S) 地址。") from None
        for t in ("startup_timeout_sec","tool_timeout_sec"):
            if t in cfg and (type(cfg[t]) not in {int,float} or not 0<cfg[t]<=300):
                raise AdapterError("invalid_config","超时必须在 0 至 300 秒之间。")
        return cfg

    def permission_fields(self,fields,existing):
        if not isinstance(fields,dict) or not fields or set(fields)-{"enabled_tools","disabled_tools"}:
            raise AdapterError("invalid_permissions","请明确提供允许或禁用的工具名单。")
        valid=self.validated_config(fields)
        effective=dict(existing,**valid)
        if set(effective.get("enabled_tools",[])) & set(effective.get("disabled_tools",[])):
            raise AdapterError("permission_conflict","允许和禁用的工具名单有交集。")
        return valid

    def edit_mcp(self,env,action,args,core=False):
        require_authorization(args)
        self.write_access(env,args)
        name=identifier(args.get("id"))
        if name=="aihub" and not core:
            raise AdapterError("protected","请通过 AI Hub 专用服务设置管理基础 MCP。")
        with self.store.lock(str(target_path(env))):
            layers,_=config_layers(env)
            effective,_=mcp_config(layers)
            old=effective.get(name)
            cfg=None
            if action=="remove":
                if old is None:
                    raise AdapterError("not_found","服务不存在。")
                if not self.store.get("mcp_owned",env["id"]+"|"+name):
                    raise AdapterError("unmanaged","仅可删除 AI Hub 明确管理的注册项。")
                if any(k in old for k in ("env","http_headers","bearer_token")):
                    raise AdapterError("credential_boundary","此配置含内联凭据，请在来源端管理它。")
                ops=[spec("mcp",name,"section",state(None,False))]
            elif action=="permissions":
                if old is None:
                    raise AdapterError("not_found","服务不存在。")
                cfg=self.permission_fields({k:args[k] for k in ("enabled_tools","disabled_tools") if k in args},old)
            else:
                cfg=self.validated_config(args.get("config"))
            if cfg is not None:
                new=dict(old or {},**cfg)
                if bool(new.get("command"))==bool(new.get("url")):
                    raise AdapterError("invalid_transport","配置须且只能指定一种启动命令或 HTTP 端点。")
                if new.get("command") and any(k in new for k in ("bearer_token_env_var","env_http_headers")) or new.get("url") and any(k in new for k in ("args","env_vars","cwd")):
                    raise AdapterError("invalid_transport","所选传输包含不适用的字段。")
                if set(new.get("enabled_tools",[])) & set(new.get("disabled_tools",[])):
                    raise AdapterError("permission_conflict","允许和禁用的工具名单有交集。")
                ops=[spec("mcp",name,k,state(v)) for k,v in cfg.items()] if old is not None else [spec("mcp",name,"section",state(new))]
            owner=self.store.get("mcp_owned",env["id"]+"|"+name)
            if action=="remove" and owner and not owner.get("created",True):
                raise AdapterError("unmanaged","此注册由外部来源创建，仅可编辑已授权字段。")
            ownership={name:None if action=="remove" else {"id":name,"environment":env["id"],"created":old is None or bool(owner and owner.get("created",True))}}
            result=self.transact(env,ops,layers_hash(layers),"MCP 服务配置",ownership=ownership)
            return dict(result,id=name)

    def export_mcp(self,env,id_):
        row=self.find("mcp",env,id_)
        config=dict(row["config"])
        config.pop("env_names",None)
        needs=bool(config.pop("requires_credentials",False))
        if row["transport"]=="stdio":
            original=mcp_config(config_layers(env)[0])[0].get(id_,{}).get("command","")
            # Absolute binaries and directory arguments require new machine-specific paths.
            needs=needs or original!=config.get("command")
        needs=needs or "[已隐藏]" in json.dumps(config,ensure_ascii=False)
        return {"id":row["name"],"config":config,"requires_input":needs,"version":1}

    def bootstrap(self,env,args):
        require_authorization(args)
        self.write_access(env,args)
        guide=Path(__file__).resolve().parent/"guide"/"ai-hub"/"SKILL.md"
        running=Path(sys.executable).resolve()
        if getattr(sys,"frozen",False) and running.name.casefold()=="aihubdesk.exe":
            cli=running.with_name("AIHub.exe")
            no_link(cli)
            if not cli.is_file():
                raise AdapterError("missing_cli","安装目录缺少 AIHub.exe，无法注册 stdio 服务。")
            running=cli
        exe=str(running)
        launch=Path(__file__).resolve().parent.parent/"launcher.py"
        params=([] if getattr(sys,"frozen",False) else ["-B",str(launch)])+["mcp","--data",str(self.data)]
        if env["id"]!="isolated": params.extend(["--environment",env["id"]])
        if Path(str(args.get("command",exe))).resolve()!=Path(exe) or args.get("args",params)!=params or Path(str(args.get("skill_source",guide))).resolve()!=guide:
            raise AdapterError("untrusted_registration","基础注册只接受本机 AI Hub 入口和随附引导 Skill。")
        cfg={"command":exe,"args":params,"enabled":True}
        current=mcp_config(config_layers(env)[0])[0].get("aihub")
        signature=self.store.get("core_signature",env["id"])
        if current and current!=cfg and fingerprint(current)!=signature:
            raise AdapterError("name_collision","已有不同来源的 aihub 注册，已保留。")
        if not guide.is_file():
            raise AdapterError("missing_guide","安装中缺少 ai-hub 引导 Skill。")
        folder=Path(env["project"])/".agents"/"skills" if env.get("project") else Path(env["home"])/"skills"
        target=folder/"ai-hub"/"SKILL.md"
        before=target.exists()
        just_installed=False
        if before:
            if digest_bundle(target.parent)!=digest_bundle(guide.parent):
                raise AdapterError("name_collision","已有不同内容的 ai-hub Skill，已保留。")
        else:
            skill_operation(self,env,"install",dict(args,source=str(guide)))
            just_installed=True
        try:
            result=self.edit_mcp(env,"save",dict(args,id="aihub",config=cfg),core=True)
        except Exception:
            if just_installed:
                skill_operation(self,env,"uninstall",dict(args,id=skill_id(target)))
            raise
        self.store.put("core_signature",env["id"],fingerprint(cfg))
        return dict(result,skill_path=str(target),skill_id=skill_id(target),server="aihub",config_path=str(target_path(env)))

    def portable(self,action,args):
        if action=="import_managed":
            require_authorization(args)
            payload=args.get("payload",{})
            if not isinstance(payload,dict) or payload.get("version")!=1 or not isinstance(payload.get("mcp_templates",[]),list) or len(json.dumps(payload))>2000000:
                raise AdapterError("invalid_import","受管模板格式或大小无效。")
            items=[]
            for item in payload.get("mcp_templates",[])[:300]:
                if not isinstance(item,dict):
                    raise AdapterError("invalid_import","模板记录无效。")
                name=identifier(item.get("id"))
                if name=="aihub":
                    continue
                safe=public_config(item.get("config",{}) if isinstance(item.get("config"),dict) else {})
                safe.pop("env_names",None)
                safe.pop("requires_credentials",None)
                items.append({"id":name,"config":safe,"requires_input":True,"version":1})
            favorites=[s for s in args.get("payload",{}).get("favorites",[]) if isinstance(s,str) and NAME.fullmatch(s)][:300]
            archives=self._portable_archives(payload.get("skills",[]))
            switches=self._portable_switches(payload.get("switches",[]))
            self.store.update_many([("settings","imported_templates",items),("settings","portable_favorites",favorites),
                                    ("settings","imported_archives",archives),("settings","imported_switches",switches)])
            return {"status":"imported","templates":len(items),"favorites":len(favorites),"skills":len(archives),"switches":len(switches),"applied":False}
        templates={i["id"]:i for i in self.store.get("settings","imported_templates",[])}
        for r in self.store.all("mcp_owned"):
            if r["id"]=="aihub":
                continue
            try:
                templates[r["id"]]=self.export_mcp(self.env(r["environment"]),r["id"])
            except AdapterError:
                continue
        favorite=set(self.store.get("settings","portable_favorites",[]))
        # Portable names only. Do not traverse or record other client profiles.
        for row in self.store.all("skill_owned"):
            if any(self.store.get("favorite",e["id"]+"|"+row["id"]) for e in self.environments()["items"]):
                favorite.add(row["slug"])
        archived={(s["name"],s["version"]):s for s in self.store.get("settings","imported_archives",[])}
        for row in self.store.all("skill_owned"):
            s={"name":row["slug"],"version":row["current"],"versions":row["history"]}
            archived[(s["name"],s["version"])]=s
        switches={(s["kind"],s["name"]):s for s in self.store.get("settings","imported_switches",[])}
        env=self.env(args.get("environment"))
        tracked=[r for r in self.store.all("switch_target") if r["environment"]==env["id"]]
        if tracked or any(r["environment"]==env["id"] for r in self.store.all("mcp_owned")) or self.store.all("skill_owned"):
            inventory=self.inventory(env)["items"]
            targets={(r["kind"],r["id"]) for r in tracked}
            for item in inventory:
                if (item["managed"] or (item["kind"],item["id"]) in targets) and not item["protected"] and type(item["enabled"]) is bool and NAME.fullmatch(item["name"]):
                    s={"kind":item["kind"],"name":item["name"],"enabled":item["enabled"]}
                    switches[(s["kind"],s["name"])]=s
        return {"version":1,"mcp_templates":list(templates.values()),"favorites":sorted(favorite),"skills":list(archived.values()),
                "skill_names":sorted({s["name"] for s in archived.values()}),"switches":list(switches.values())}

    @staticmethod
    def _portable_archives(items):
        if not isinstance(items,list) or len(items)>400:
            raise AdapterError("invalid_import","Skill 归档清单无效。")
        result=[]
        for s in items:
            if not isinstance(s,dict):
                raise AdapterError("invalid_import","归档引用格式无效。")
            slug=identifier(s.get("name"))
            digest=s.get("version")
            versions=s.get("versions",[digest])
            if not isinstance(versions,list) or len(versions)>200 or not isinstance(digest,str) or digest not in versions or any(not isinstance(v,str) or not re.fullmatch("[a-f0-9]{64}",v) for v in versions):
                raise AdapterError("invalid_import","归档版本需要有效的 SHA256。")
            result.append({"name":slug,"version":digest,"versions":list(dict.fromkeys(versions))})
        return result

    @staticmethod
    def _portable_switches(rows):
        if not isinstance(rows,list) or len(rows)>512:
            raise AdapterError("invalid_import","能力启停清单无效。")
        result=[]
        for s in rows:
            if not isinstance(s,dict) or s.get("kind") not in {"skill","mcp"} or type(s.get("enabled")) is not bool:
                raise AdapterError("invalid_import","能力启停引用无效。")
            name=identifier(s.get("name"))
            if not (s["kind"]=="mcp" and name=="aihub"):
                result.append({"kind":s["kind"],"name":name,"enabled":s["enabled"]})
        return result

    def recovery(self,action,env,args):
        archives=[]
        for s in self.store.get("settings","imported_archives",[]):
            path=self.data/"skills"/"adapter-versions"/s["version"]
            ok=False
            if (path/"SKILL.md").is_file():
                try:
                    ok=digest_bundle(path)==s["version"] and read_skill(path/"SKILL.md")["name"]==s["name"]
                except (AdapterError,OSError):
                    pass
            archives.append(dict(s,available=ok,source=str(path/"SKILL.md") if ok else None))
        switches=self.store.get("settings","imported_switches",[])
        if action=="recovery_catalog":
            return {"skills":archives,"mcp_templates":self.store.get("settings","imported_templates",[]),
                    "switches":switches,"favorites":self.store.get("settings","portable_favorites",[]),"environment":env["id"]}
        current=self.inventory(env)["items"]
        changes,unresolved=[],[]
        for s in switches:
            hits=[r for r in current if (r["name"],r["kind"])==(s["name"],s["kind"])]
            if len(hits)!=1 or not hits[0]["mutable"] or hits[0]["protected"]:
                unresolved.append(dict(s,reason="缺失、同名冲突或超出管理范围"))
                continue
            r=hits[0]
            if s["enabled"] and not r["enabled"] and (r["errors"] or r["conflicts"] or r["dependencies"]["missing"]):
                unresolved.append(dict(s,reason="格式或依赖检查未通过"))
                continue
            changes.append({"kind":s["kind"],"id":r["id"],"enabled":s["enabled"]})
        result=self.plan(env,{"changes":changes,"label":"恢复受管能力开关"})
        return dict(result,unresolved=unresolved)

    def dispatch(self,action:str,args:dict)->dict:
        if not isinstance(args,dict) or not isinstance(action,str):
            raise AdapterError("invalid_request","适配器请求无效。")
        if action=="adapter.environments":
            return self.environments()
        if action.startswith("adapter.environment."):
            return self.environment_action(action.rsplit(".",1)[1],args)
        if action in {"adapter.capabilities","adapter.detect_client","adapter.detect_version"}:
            return self.capabilities(args)
        if action in {"adapter.export_managed","adapter.import_managed"}:
            return self.portable(action.split(".")[-1],args)
        if action=="adapter.commit":
            return self.commit(args)
        if action=="adapter.restore":
            return self.restore(args)
        env=self.env(args.get("environment"))
        if action in {"adapter.recovery_catalog","adapter.recovery_plan"}:
            return self.recovery(action.split(".")[1],env,args)
        if action=="adapter.inventory":
            return self.inventory(env)
        if action=="adapter.plan":
            return self.plan(env,args)
        if action=="adapter.sync":
            return self.sync(env)
        if action=="adapter.validate":
            try:
                layers,trusted=config_layers(env)
                invalid=[{"id":r["id"],"errors":r["errors"]} for r in list_servers(env,layers,self.store) if r["errors"]]
                return {"valid":not invalid,"errors":invalid,"project_trusted":trusted,"environment":env["id"]}
            except AdapterError as e:
                return {"valid":False,"errors":[{"code":e.code,"message":str(e)}],"environment":env["id"]}
        if action=="adapter.snapshot":
            return self.snapshot(env,args)
        if action=="adapter.snapshots":
            with self.store.lock(str(target_path(env))):
                self._recover_write(env)
            fields=("id","environment","label","created","origin","status","before_hash","after_hash")
            return {"items":[{k:s[k] for k in fields if k in s} for s in self.store.all("snapshot") if s["environment"]==env["id"]]}
        if action=="adapter.bootstrap":
            return self.bootstrap(env,args)
        if action=="adapter.client_check":
            from .adapter_client import inspect_client
            return inspect_client(self,env,args)
        if action=="adapter.reload":
            # Reloading an unrelated App Server would incorrectly imply a desktop reload.
            return {"status":"pending_reload","scope":"target_configuration","client_state":"unknown",
                    "message":"请在使用该 CODEX_HOME 的客户端重载或新建会话。"}
        if action in {"skills.list","mcp.list"}:
            kind="skill" if action.startswith("skills.") else "mcp"
            rows=self.inventory(env,kind)["items"]
            query=str(args.get("query","")).casefold()[:300]
            rows=[r for r in rows if query in (r["name"]+" "+r.get("description","")).casefold()
                  and (not args.get("scope") or args["scope"]==r["scope"]) and (not args.get("favorite") or r["favorite"])]
            rows.sort(key=lambda r:r["name"].casefold(),reverse=args.get("order")=="desc")
            return {"items":rows,"total":len(rows),"environment":env["id"]}
        if action in {"skills.get","mcp.get"}:
            return self.find("skill" if action.startswith("skills.") else "mcp",env,args.get("id"),True)
        if action in {"skills.install","skills.update","skills.edit","skills.rollback","skills.uninstall","skills.favorite"}:
            return skill_operation(self,env,action.split(".")[1],args)
        if action in {"mcp.save","mcp.remove","mcp.permissions"}:
            return self.edit_mcp(env,action.split(".")[1],args)
        if action=="mcp.export":
            return self.export_mcp(env,args.get("id"))
        if action=="mcp.import":
            value=args.get("config",{})
            if not isinstance(value,dict) or value.get("requires_input"):
                raise AdapterError("invalid_import","模板仍含待补全的本机值，请先编辑。")
            return self.edit_mcp(env,"save",dict(args,id=value.get("id"),config=value.get("config")))
        if action=="mcp.templates":
            return {"items":self.store.get("settings","imported_templates",[])}
        if action in {"mcp.diagnose","mcp.approve_test"}:
            row=self.find("mcp",env,args.get("id"))
            cfg=mcp_config(config_layers(env)[0])[0].get(row["id"])
            if cfg is None:
                raise AdapterError("unmanaged","插件缓存由对应插件管理，无法据此启动服务。")
            if action=="mcp.approve_test":
                require_authorization(args)
                key=args.get("tool")
                if key not in SAFE_TESTS or args.get("reviewed_read_only") is not True:
                    raise AdapterError("test_not_allowed","须先审阅并确认无参数测试为只读健康查询。")
                self.store.put("reviewed_test",env["id"]+"|"+row["id"]+"|"+key,fingerprint(cfg))
                return {"id":row["id"],"tool":key,"approved":True}
            return diagnose(self,env,row,cfg,args)
        raise AdapterError("unsupported","此客户端适配器未实现该操作。")
