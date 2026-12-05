"""Authenticated loopback management surface for the AI Hub desktop."""
from __future__ import annotations

import contextlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import __version__
from .backup import Backups
from .core import State, bounds, confirmed, data_gate, now, redact, write_json
from .presets import Presets

WEB = Path(__file__).with_name("web")
WORKSPACE_PAGE = (WEB / "AIHub.html" if getattr(sys, "frozen", False)
                  else WEB.parent.parent / "showcase" / "AIHub.html")
READ_ACTION = {"list","get","resources","search","read","sources","metadata","dependencies","preview","component_demo","template_demo","template_code",
               "versions","diff","verify","sync_status","model_status","history","recommend","current","compare",
               "environments","inventory","capabilities","validate","status","snapshots","inspect","check","watch","repository_scan","discover_agents","agent_detail"}
REQUEST_TOOLS = {"sync_knowledge","apply_preset","enable_skill","disable_skill","enable_mcp","disable_mcp","restore_snapshot"}


def command_for(action,root):
    args=[action,"--data",str(root)]
    if getattr(sys,"frozen",False):
        return [str(Path(sys.executable).with_name("AIHub.exe")),*args]
    return [sys.executable,"-B",str(Path(__file__).resolve().parents[1]/"launcher.py"),*args]


class Hub:
    def __init__(self,root,seed=False):
        from .adapters import CodexAdapter
        from .knowledge import Knowledge
        self.state=State(Path(root))
        self.root=self.state.root
        self.started=time.monotonic()
        self.adapter=CodexAdapter(self.root)
        self.knowledge=Knowledge(self.root)
        self.presets=Presets(self.state,self.adapter)
        self.backups=Backups(self.state,self.adapter)
        self.native_picker=None
        self.on_migrate=None
        self.on_autostart=None
        self.on_alert=None
        self.last_alert=None
        self.changed=threading.Event()
        if seed:
            with data_gate(self.root):
                self.knowledge.dispatch("install_seed",{})

    def request(self,tool,args):
        if not self.state.settings()["mcp_requests"] or tool not in REQUEST_TOOLS:
            raise PermissionError("管理请求入口已关闭")
        # Only opaque identifiers cross the protocol boundary. Authority stays in the desktop.
        params={k:args[k] for k in ("id","environment","source","plan_id","snapshot_id") if k in args}
        if any(not isinstance(v,str) or not 0<len(v)<=600 for v in params.values()):
            raise ValueError("请求标识无效")
        key=secrets.token_hex(16)
        with self.state.db() as db:
            db.execute("UPDATE approvals SET state='expired' WHERE state='pending' AND created_ts<?",(time.time()-900,))
            db.execute("DELETE FROM approvals WHERE created_ts<?",(time.time()-86400*7,))
            if db.execute("SELECT count(*) FROM approvals WHERE state='pending'").fetchone()[0]>=32:
                raise ValueError("待确认请求已满")
            db.execute("INSERT INTO approvals VALUES(?,?,?,'pending',?,?)",
                       (key,tool,json.dumps(params),now(),time.time()))
        self.state.audit("approval.request","pending",tool)
        return {"id":key,"state":"pending","tool":tool}

    def approvals(self):
        with self.state.db() as db:
            db.execute("UPDATE approvals SET state='expired' WHERE state='pending' AND created_ts<?",(time.time()-900,))
            items=[{**dict(r),"arguments":json.loads(r["arguments"])} for r in db.execute(
                "SELECT id,tool,arguments,state,created FROM approvals ORDER BY created_ts DESC LIMIT 100")]
        return {"items":items,"total":len(items)}

    def decide(self,args):
        confirmed(args)
        allow=args.get("allow")
        if type(allow) is not bool: raise ValueError("请明确选择批准或拒绝")
        with self.state.db() as db:
            row=db.execute("SELECT * FROM approvals WHERE id=? AND state='pending' AND created_ts>?",
                           (args["id"],time.time()-900)).fetchone()
            if not row: raise ValueError("请求已处理或过期")
            db.execute("UPDATE approvals SET state=? WHERE id=?",("processing" if allow else "denied",args["id"]))
        if not allow: return {"state":"denied"}
        tool=row["tool"]
        params={**json.loads(row["arguments"]),"authorized":True,"ack_shared":args.get("ack_shared") is True}
        try:
            if tool=="sync_knowledge": result=self.knowledge.dispatch("sync_source",params)
            elif tool=="restore_snapshot": result=self.adapter.dispatch("adapter.restore",params)
            elif tool=="apply_preset": result=self.presets.apply(params)
            else:
                # A displayed diff must precede any client mutation, including MCP-origin requests.
                plan=self.adapter.dispatch("adapter.plan",{"environment":params.get("environment"),
                    "changes":[{"kind":tool.split("_")[1],"id":params["id"],"enabled":tool.startswith("enable")}]})
                result={**plan,"next_action":"adapter.commit","requires_review":True}
            status="review_required" if result.get("requires_review") else "approved"
        except Exception:
            with self.state.db() as db:
                db.execute("UPDATE approvals SET state='failed' WHERE id=?",(args["id"],))
            raise
        with self.state.db() as db:
            db.execute("UPDATE approvals SET state=? WHERE id=?",(status,args["id"]))
        return {"state":status,"result":result}

    def overview(self):
        inventory=self.adapter.dispatch("adapter.inventory",{})
        env=self.adapter.dispatch("adapter.environments",{})
        skills,servers=inventory["skills"],inventory["mcp"]
        active=self.presets.current(env["selected"])
        sources=self.knowledge.dispatch("sources",{})["items"]
        last_sync=max((str(x["last_sync_at"]) for x in sources if x.get("last_sync_at")),default=None)
        issues=sum(bool(x.get("errors") or x.get("conflicts") or x.get("dependencies",{}).get("missing"))
                   for x in skills+servers if isinstance(x.get("dependencies",{}),dict))
        managed_size=sum(p.stat().st_size for folder in ("database","knowledge","skills","backups")
                         for p in (self.root/folder).rglob("*") if p.is_file() and not p.is_symlink())
        return {"resources":self.knowledge.dispatch("resources",{"limit":1})["total"],"skills":len(skills),
                "enabled_skills":sum(s.get("enabled") is True for s in skills),"mcp_servers":len(servers),
                "enabled_mcp":sum(s.get("enabled") is True for s in servers),
                "environment_label":next((item["label"] for item in env["items"] if item["id"]==env["selected"]),env["selected"]),
                "connected_mcp":None,"issues":issues,"current_preset":active.get("name"),"environment":env["selected"],
                "activities":self.state.logs({"limit":10})["items"],"last_sync":last_sync,"storage_bytes":managed_size,
                "data_dir":str(self.root),"uptime_seconds":round(time.monotonic()-self.started),"version":__version__}

    def health(self):
        out=[]
        for name in ("hub.sqlite3","knowledge.sqlite3"):
            path=self.root/"database"/name
            if path.is_file():
                conn=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
                try: result=conn.execute("PRAGMA quick_check").fetchone()[0]
                finally: conn.close()
                out.append({"name":name,"status":result})
        inventory=self.adapter.dispatch("adapter.validate",{})
        with self.state.db() as db:
            summary=[dict(r) for r in db.execute("SELECT action,count(*) AS calls,"
                     "sum(CASE WHEN status='ok' THEN 1 ELSE 0 END) AS successes,"
                     "round(avg(duration_ms),1) AS avg_ms FROM audit GROUP BY action ORDER BY calls DESC LIMIT 80")]
        return {"databases":out,"adapter":inventory,"observed_calls":summary,
                "session_tokens":None,"client_sessions":None,"time":now(),"alert":self.last_alert}

    def _busy_sync(self):
        with self.knowledge.db() as db:
            if db.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running','pending','cancelling') LIMIT 1").fetchone():
                raise ValueError("请先结束知识同步再维护数据库")

    def dispatch(self,action,args):
        if not isinstance(args,dict) or not re.fullmatch(r"[A-Za-z_.]{1,70}",action):
            raise ValueError("无效管理请求")
        start=time.monotonic()
        mutates=action.split(".")[-1] not in READ_ACTION and action not in ("overview","logs","system.pick")
        observe=mutates or action in ("knowledge.search","health.check","mcp.diagnose")
        # Active diagnostics can launch a separate read-only MCP process.
        protected=action not in ("mcp.diagnose","mcp.probe","mcp.test","system.pick","adapter.capabilities",
                                 "adapter.watch","adapter.client_check","knowledge.repository_scan")
        try:
            with (data_gate(self.root) if protected else contextlib.nullcontext()):
                result=self._dispatch(action,args)
        except Exception as exc:
            if observe: self.state.audit(action,"error",type(exc).__name__,(time.monotonic()-start)*1000)
            raise
        if observe:
            self.state.audit(action,"ok","",(time.monotonic()-start)*1000)
        return result

    def _dispatch(self,action,a):
        if action=="overview": return self.overview()
        if action=="health.check": return self.health()
        if action=="settings.get": return self.state.settings()
        if action=="settings.save":
            changes=dict(a)
            auth=changes.pop("authorized",False)
            if "mcp_requests" in changes and changes["mcp_requests"]!=self.state.settings()["mcp_requests"]:
                confirmed({"authorized":auth})
            if "autostart" in changes and changes["autostart"]!=self.state.settings()["autostart"]:
                confirmed({"authorized":auth})
                if not self.on_autostart: raise ValueError("请在桌面宿主中设置开机自启")
                self.on_autostart(changes["autostart"])
            result=self.state.save_settings(changes)
            self.changed.set()
            return result
        if action=="logs": return self.state.logs(a)
        if action=="logs.export":
            path=self.root/"exports"/("activity-"+secrets.token_hex(5)+".json")
            entries=[]
            while True:
                batch=self.state.logs({**a,"limit":500,"offset":len(entries)})
                entries.extend(batch["items"])
                if len(entries)>=batch["total"] or not batch["items"]: break
            write_json(path,entries)
            return {"path":str(path),"count":len(entries)}
        if action=="logs.clear":
            confirmed(a)
            with self.state.db() as db: count=db.execute("DELETE FROM audit").rowcount
            return {"removed":count}
        if action=="approval.list": return self.approvals()
        if action=="approval.decide": return self.decide(a)
        if action=="system.pick":
            if a.get("kind") not in ("file","folder"): raise ValueError("无效选择类型")
            return {"path":self.native_picker(a["kind"]) if self.native_picker else None}
        if action=="integration.register":
            confirmed(a)
            cmd=command_for("mcp",self.root)
            env_id=self.adapter.env(a.get("environment"))["id"]
            if env_id!="isolated": cmd.extend(["--environment",env_id])
            return self.adapter.dispatch("adapter.bootstrap",{"environment":env_id,
                "authorized":True,"ack_shared":a.get("ack_shared") is True,"command":cmd[0],"args":cmd[1:],
                "skill_source":str(Path(__file__).with_name("guide")/"ai-hub"/"SKILL.md")})
        if action=="knowledge.component_demo":
            from .component_demos import details
            return details(self.root,self.knowledge.metadata(a))
        if action in ("knowledge.template_demo","knowledge.template_code"):
            from . import template_demos
            resource=self.knowledge.metadata(a)
            if action=="knowledge.template_demo":
                return template_demos.details(self.root,resource)
            return template_demos.source(self.root,resource,full=a.get("full") is True)
        if action.startswith("knowledge."): return self.knowledge.dispatch(action[10:],a)
        if action.startswith("preset."): return self.presets.dispatch(action[7:],a)
        if action=="adapter.watch":
            from .watch import config_change
            return config_change(self.adapter,a)
        if action in ("skills.discover_agents", "skills.agent_detail"):
            from .agent_skills import add_skill_purposes, agent_detail, discover_agents
            if action=="skills.discover_agents":
                result=discover_agents(self.adapter)
                items=[item for group in result["groups"] for item in group["items"]]
            else:
                result=agent_detail(self.adapter,a.get("agent"),a.get("id"))
                items=[result]
            add_skill_purposes(items,self.knowledge.skill_purposes())
            return result
        if action.startswith(("adapter.","skills.","mcp.")):
            if action=="adapter.bootstrap": raise PermissionError("请使用 AI Hub 自有注册入口")
            result=self.adapter.dispatch(action,a)
            if action in ("skills.list","skills.get") and a.get("skill_purpose") is True:
                from .agent_skills import add_skill_purposes
                add_skill_purposes(result["items"] if action=="skills.list" else [result],self.knowledge.skill_purposes())
            return result
        if action=="client.list": return self.adapter.dispatch("adapter.environments",a)
        if action=="backup.list": return self.backups.listing()
        if action=="backup.inspect": return self.backups.inspect(a["id"])
        if action in ("backup.create","backup.restore","backup.migrate"):
            self._busy_sync()
            if action=="backup.create": return self.backups.create(a.get("mode","full"))
            if action=="backup.restore": return self.backups.restore(a["id"],a.get("authorized"))
            res=self.backups.migrate(a["destination"],a.get("authorized"))
            if self.on_migrate: self.on_migrate(Path(res["data_dir"]))
            return res
        if action=="service.status":
            import psutil
            proc=psutil.Process()
            cfg=self.state.settings()
            return {"pid":os.getpid(),"uptime_seconds":int(time.monotonic()-self.started),"rss_bytes":proc.memory_info().rss,
                    "keep_background":cfg["keep_background"],"enabled":cfg["service_enabled"],"transport":"stdio",
                    "desktop_connections":None,"last_alert":self.last_alert}
        if action in ("service.stop","service.start"):
            confirmed(a)
            self.state.save_settings({"service_enabled":action=="service.start"})
            return self._dispatch("service.status",{})
        if action=="service.maintain":
            confirmed(a)
            self._busy_sync()
            for name in ("hub.sqlite3","knowledge.sqlite3"):
                db=sqlite3.connect(self.root/"database"/name)
                try: db.execute("PRAGMA optimize")
                finally: db.close()
            return self.health()
        if action=="service.clean_cache":
            confirmed(a)
            self._busy_sync()
            with self.knowledge.db() as db:
                removed=db.execute("DELETE FROM vectors").rowcount
                db.execute("PRAGMA optimize")
            return {"cleared_vector_entries":removed}
        raise ValueError("未知操作")

    def schedule(self,cancel):
        while not cancel.is_set():
            try:
                cfg=self.state.settings()
                # Individual source schedules are explicit database records; the default has none.
                with data_gate(self.root):
                    self.knowledge.dispatch("run_due",{})
                for name,seconds,action,args in (
                    ("backup",cfg["backup_hours"]*3600,"backup.create",{"mode":"incremental"}),
                    ("sync",cfg["sync_hours"]*3600,"knowledge.sync_source",{"source":"dachuiai"}),
                    ("health",cfg["monitor_minutes"]*60,"health.check",{})):
                    if not seconds: continue
                    with self.state.db() as db:
                        row=db.execute("SELECT last FROM timers WHERE name=?",(name,)).fetchone()
                        if row and time.time()-row[0]<seconds: continue
                        db.execute("INSERT OR REPLACE INTO timers VALUES(?,?)",(name,time.time()))
                    self.dispatch(action,args)
            except Exception as exc:
                self.last_alert={"time":now(),"type":type(exc).__name__}
                self.state.audit("schedule","error",type(exc).__name__)
                if self.on_alert: self.on_alert(self.last_alert)
            self.changed.wait(45)
            self.changed.clear()


class Handler(BaseHTTPRequestHandler):
    server_version="AIHub"
    sys_version=""
    def log_message(self,*_): pass

    def _respond(self,code,body,ctype,*,preview_policy=None):
        self.send_response(code)
        self.send_header("Content-Type",ctype)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","SAMEORIGIN" if preview_policy else "DENY")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy",preview_policy or
            "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "font-src 'self'; img-src 'self' data:; frame-src 'self' blob: data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self,code,data):
        self._respond(code,json.dumps(data,ensure_ascii=False,allow_nan=False).encode(),"application/json; charset=utf-8")

    def _valid_origin(self):
        addr=self.server.canonical_host
        return self.headers.get("Host")==addr and self.headers.get("Origin","http://"+addr)=="http://"+addr

    def do_GET(self):
        if not self._valid_origin():
            return self._json(403,{"ok":False,"error":"访问来源无效"})
        request=unquote(urlsplit(self.path).path)
        name=request[1:] or "index.html"
        if not re.fullmatch(r"[a-zA-Z0-9_./-]+",name) or ".." in name.split("/"):
            return self._json(404,{"ok":False,"error":"资源不存在"})
        if name in ("index.html", "AIHub.html"):
            return self._respond(200, WORKSPACE_PAGE.read_bytes(), "text/html; charset=utf-8")
        kind,_,key=name.partition("/")
        if kind in ("component-preview","template-preview"):
            from . import component_demos, template_demos
            previews=component_demos if kind=="component-preview" else template_demos
            try:
                body,policy=previews.document(self.server.hub.root,key)
            except (OSError,ValueError):
                return self._json(404,{"ok":False,"error":"本地演示不可用"})
            return self._respond(200,body,"text/html; charset=utf-8",preview_policy=policy)
        path=(WEB/name).resolve()
        if not path.is_relative_to(WEB.resolve()) or not path.is_file():
            return self._json(404,{"ok":False,"error":"资源不存在"})
        ctype={".js":"text/javascript",".mjs":"text/javascript",".css":"text/css",".html":"text/html"}.get(path.suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return self._respond(200,path.read_bytes(),ctype)

    def do_POST(self):
        if not self._valid_origin(): return self._json(403,{"ok":False,"error":"访问来源无效"})
        if not hmac.compare_digest(self.headers.get("Authorization","").encode(),("Bearer "+self.server.token).encode()):
            return self._json(401,{"ok":False,"error":"请从 AI Hub 桌面重新打开工作台"})
        if not self.path.startswith("/api/") or self.headers.get_content_type()!="application/json":
            return self._json(400,{"ok":False,"error":"请求格式无效"})
        try:
            size=int(self.headers.get("Content-Length","-1"))
            if not 0<=size<=2*1024*1024: raise ValueError("请求超过大小限制")
            args=json.loads(self.rfile.read(size))
            result=self.server.hub.dispatch(self.path[5:],args)
            return self._json(200,{"ok":True,"result":result})
        except (ValueError,PermissionError,KeyError,OSError,TypeError) as exc:
            return self._json(403 if isinstance(exc,PermissionError) else 400,
                {"ok":False,"error":str(redact(str(exc)))[:380],"code":getattr(exc,"code",type(exc).__name__)})
        except Exception as exc:
            self.server.hub.state.audit("http.error","error",type(exc).__name__)
            return self._json(500,{"ok":False,"error":"操作失败，请检查运行日志","code":type(exc).__name__})


class LocalServer(ThreadingHTTPServer):
    daemon_threads=True
    def get_request(self):
        conn,client=super().get_request()
        conn.settimeout(15)
        return conn,client


@contextlib.contextmanager
def serve(root,seed=False):
    hub=Hub(root,seed=seed)
    server=LocalServer(("127.0.0.1",0),Handler)
    server.canonical_host=f"127.0.0.1:{server.server_port}"
    server.url="http://"+server.canonical_host
    server.token=secrets.token_urlsafe(32)
    server.hub=hub
    cancel=threading.Event()
    server.stop=cancel
    listener=threading.Thread(target=server.serve_forever,daemon=True,name="AIHub HTTP")
    scheduler=threading.Thread(target=hub.schedule,args=(cancel,),daemon=True,name="AIHub scheduler")
    listener.start()
    scheduler.start()
    try:
        yield server
    finally:
        cancel.set()
        hub.changed.set()
        server.shutdown()
        server.server_close()
        listener.join(2)
        scheduler.join(2)
