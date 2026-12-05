"""Read-only observation through a short-lived, explicitly isolated Codex App Server."""
import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .adapter_diagnostics import fingerprint
from .adapter_inventory import config_layers, layers_hash, mcp_config, skill_id
from .adapter_store import AdapterError, now, require_authorization, sha


class AppServer:
    def __init__(self,exe,env,cwd):
        self.process=subprocess.Popen([exe,"app-server","--stdio","-c","skills.bundled.enabled=false",
                "-c","analytics.enabled=false","-c","plugins._default.enabled=false","-c",'model_provider="aihub_observe"',
                "-c",'model="local-inspection"','-c','model_providers.aihub_observe.name="AI Hub inspection"',
                "-c",'model_providers.aihub_observe.wire_api="responses"','-c',
                'model_providers.aihub_observe.base_url="http://127.0.0.1:1/v1"'],cwd=cwd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.events=queue.Queue(maxsize=128)
        self.counter=0
        self.reader=threading.Thread(target=self._read,daemon=True)
        self.reader.start()
    def _read(self):
        try:
            for _ in range(1000):
                line=self.process.stdout.readline(8*1024*1024+1)
                if not line or len(line)>8*1024*1024:
                    break
                obj=json.loads(line)
                if "id" in obj and "method" not in obj:
                    self.events.put_nowait(obj)
        except (ValueError,OSError,queue.Full):
            pass
        finally:
            try: self.events.put_nowait(None)
            except queue.Full: pass
    def send(self,method,params,id_=None):
        data={"method":method,"params":params}
        if id_ is not None:
            data["id"]=id_
        self.process.stdin.write((json.dumps(data)+"\n").encode())
        self.process.stdin.flush()
    def request(self,method,params):
        self.counter+=1
        self.send(method,params,self.counter)
        deadline=time.monotonic()+12
        while True:
            try: response=self.events.get(timeout=max(0,deadline-time.monotonic()))
            except queue.Empty: raise AdapterError("timeout","Codex App Server 请求超时。",method=method) from None
            if response is None:
                raise AdapterError("disconnected","独立 Codex App Server 已断开。",method=method)
            if response.get("id")==self.counter:
                if "error" in response:
                    raise AdapterError("client_error","Codex App Server 拒绝此请求。",method=method,protocol_code=response["error"].get("code"))
                return response["result"]
    def close(self):
        try:
            self.process.stdin.close()
            self.process.wait(timeout=3)
        except (OSError,subprocess.TimeoutExpired):
            self.process.kill()
            self.process.wait(timeout=5)
        finally:
            self.process.stdout.close()
            self.reader.join(timeout=1)


def inspect_client(adapter,env,args):
    require_authorization(args)
    if env["id"]!="isolated":
        raise AdapterError("restricted_probe","当前仅可对 AI Hub 自有独立配置执行客户端联调。")
    exe=shutil.which("codex")
    if not exe:
        raise AdapterError("not_installed","未找到 Codex CLI。")
    home=Path(env["home"])
    layers,_=config_layers(env)
    configs,_=mcp_config(layers)
    if any(cfg.get("enabled",True) and (name!="aihub" or fingerprint(cfg)!=adapter.store.get("core_signature",env["id"])) for name,cfg in configs.items()):
        raise AdapterError("external_service","所选环境含第三方启用项，已阻止自动启动它们。")
    doc=layers[0][2]
    if set(doc)-{"skills","mcp_servers","projects"} or (home/"hooks.json").exists() or (home/"auth.json").exists() or (home/"plugins"/"cache").exists():
        raise AdapterError("external_configuration","此环境包含自定义启动配置。请使用仅含 AI Hub 注册的独立环境。")
    from .adapters import instance_env
    base=adapter.root/"runtime"/"observe"
    proc_env=instance_env(base)
    proc_env["CODEX_HOME"]=str(home)
    cwd=base/"project"
    (cwd/".git").mkdir(parents=True,exist_ok=True)
    with adapter.store.lock("observe|"+env["id"],seconds=0):
        app=AppServer(exe,proc_env,cwd)
        try:
            hello=app.request("initialize",{"clientInfo":{"name":"aihub_observer","version":"1.0"},"capabilities":{"experimentalApi":True}})
            app.send("initialized",{})
            conf=app.request("config/read",{"cwd":str(cwd),"includeLayers":True})
            scanned=app.request("skills/list",{"cwds":[str(cwd)],"forceReload":True})
            skills=[]
            for group in scanned.get("data",[]):
                for item in group.get("skills",[]):
                    path=Path(item.get("path") or "")
                    if path.is_file() and path.resolve().is_relative_to(home):
                        skills.append({"id":skill_id(path),"name":item.get("name"),"enabled":item.get("enabled"),"file_hash":sha(path.read_bytes())})
            servers=[]
            if configs.get("aihub",{}).get("enabled") is True:
                thread=app.request("thread/start",{"cwd":str(cwd),"approvalPolicy":"never","sandbox":"read-only","ephemeral":True})
                response=app.request("mcpServerStatus/list",{"threadId":thread["thread"]["id"],"serverName":"aihub","detail":"toolsAndAuthOnly","limit":50})
                for item in response.get("data",[]):
                    if item.get("name")=="aihub":
                        servers.append({"id":"aihub","tools":sorted(item.get("tools",{}))[:64]})
        finally:
            app.close()
    record={"source":"isolated_codex_app_server","environment":env["id"],"observed_at":now(),"desktop_session":"unknown",
            "config_hash":layers_hash(layers),"skills":skills,"mcp":servers,"config_layers":len(conf.get("layers") or []),
            "agent":str(hello.get("userAgent","")).split(" ")[0][:70]}
    adapter.store.put("client_observation",env["id"],record)
    return record
