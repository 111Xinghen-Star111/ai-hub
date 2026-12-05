"""Versioned scenario presets. The adapter owns every client-side mutation."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path

from .core import bounds, confirmed, now, write_json

SCENARIOS = (
    ("fullstack","全栈开发","code","开发 架构 GitHub 测试 浏览器 fullstack review testing git browser"),
    ("interface","UI 与网页设计","layout","UI 网页 组件 模板 网站 前端 web design browser"),
    ("mechanical","机械设计","ruler","机械 工程图 工艺 SolidWorks AutoCAD CAD 制造 drawing"),
    ("documents","PPT 与文档制作","file","PPT 幻灯片 演示 文档 排版 图表 slide presentation document"),
    ("gamemod","游戏 MOD","game","游戏 mod 本地调试 modding"),
    ("novel","长篇小说创作","book","长篇 小说 文风 人物 伏笔 写作 novel"),
    ("research","学习与科研","science","学习 科研 课程 论文 数学 学术 数据分析 research math"),
    ("coding","普通编程","terminal","编程 代码 脚本 programming coding test"),
    ("lean","低 Token 精简","leaf","低 token 精简 最小 上下文 省 budget lean minimal"),
    ("all","全部能力","grid","全部 所有 完整 能力 all"),
    ("custom","用户自定义","sliders","自定义 custom"),
)
FIELDS = {"name","description","icon","mode","parent","changes","project","tags","top_k","budget",
          "favorite","environment","sort","requirements","sources","categories","permissions","scope",
          "restore_strategy","client","managed_scope","auto_switch","last_used"}
BASE = {"description":"","icon":"sliders","mode":"incremental","parent":"","changes":[],
        "project":"","tags":[],"top_k":6,"budget":4000,"favorite":False,"environment":"",
        "sort":100,"requirements":[],"sources":[],"categories":[],"permissions":{},"scope":"environment",
        "restore_strategy":"manual","client":"codex","managed_scope":[],"auto_switch":False,
        "last_used":None}
EXTENSIONS = {".sldprt":"mechanical",".sldasm":"mechanical",".dwg":"mechanical",".dxf":"mechanical",
              ".pptx":"documents",".docx":"documents",".tsx":"interface",".css":"interface",
              ".ipynb":"research",".py":"coding",".rs":"coding"}
RULES = {k:[t.casefold() for t in tags.split()] for k,_,_,tags in SCENARIOS}


def _cap(change):
    return change["kind"], change["id"]


def _changes(items, scope=False):
    if not isinstance(items,list) or len(items)>1500:
        raise ValueError("能力清单超出范围")
    result = {}
    for item in items:
        if (not isinstance(item,dict) or item.get("kind") not in ("mcp","skill") or
            not isinstance(item.get("id"),str) or not 0 < len(item["id"]) <= 600):
            raise ValueError("能力标识无效")
        row = {"kind":item["kind"],"id":item["id"]}
        if not scope:
            if type(item.get("enabled")) is not bool:
                raise ValueError("请指定能力启停状态")
            row["enabled"] = item["enabled"]
        if _cap(row) in result and result[_cap(row)] != row:
            raise ValueError("同一能力存在互相冲突的指令")
        result[_cap(row)] = row
    return list(result.values())


class Presets:
    def __init__(self, state, adapter):
        self.state = state
        self.adapter = adapter
        with state.db() as db:
            for order, (key, name, icon, tags) in enumerate(SCENARIOS):
                if db.execute("SELECT 1 FROM revisions WHERE id=?", (key,)).fetchone():
                    continue
                row = {**BASE,"id":key,"name":name,"icon":icon,"tags":tags.split(),"builtin":True,
                       "version":1,"sort":order,"top_k":2 if key=="lean" else 6,
                       "budget":800 if key=="lean" else 4000,
                       "mode":"whitelist" if key=="lean" else "incremental"}
                self._write(db,row)

    @staticmethod
    def _write(db,row):
        raw = json.dumps(row,ensure_ascii=False)
        db.execute("INSERT OR REPLACE INTO presets VALUES(?,?)",(row["id"],raw))
        db.execute("INSERT INTO revisions VALUES(?,?,?,?)",(row["id"],row["version"],now(),raw))

    def get(self, key):
        with self.state.db() as db:
            row = db.execute("SELECT payload FROM presets WHERE id=?",(key,)).fetchone()
            grant = db.execute("SELECT 1 FROM project_grants WHERE json_extract(payload,'$.preset')=?",(key,)).fetchone()
        if not row:
            raise ValueError("找不到此预设")
        return {**json.loads(row[0]),"auto_switch":bool(grant)}

    def resolved(self, key, seen=()):
        if key in seen or len(seen)>24:
            raise ValueError("预设继承形成循环或过深")
        item = self.get(key)
        if item["parent"]:
            parent = self.resolved(item["parent"],(*seen,key))
            for name in ("changes","managed_scope"):
                inherited = {_cap(v):v for v in parent[name]}
                inherited.update({_cap(v):v for v in item[name]})
                item[name] = list(inherited.values())
            for name in ("requirements","tags","sources","categories"):
                item[name] = list(dict.fromkeys(parent[name]+item[name]))
        return item

    def save(self,args):
        key = args.get("id")
        before = self.get(key) if key else {**BASE,"id":secrets.token_hex(12),"version":0,"builtin":False}
        row = {**before, **{k:v for k,v in args.items() if k in FIELDS and k!="last_used"}}
        if not isinstance(row.get("name"),str) or not 0<len(row["name"].strip())<=100:
            raise ValueError("名称应为 1–100 个字符")
        row["name"] = row["name"].strip()
        if row["mode"] not in ("whitelist","incremental") or row["client"] != "codex":
            raise ValueError("此客户端或切换模式尚未支持")
        if row["scope"] not in ("global","environment","client","project","temporary"):
            raise ValueError("无效预设范围")
        if not isinstance(row["permissions"],dict) or len(str(row["permissions"]))>10000:
            raise ValueError("工具权限格式无效")
        for name in ("description","icon","environment","project","parent","restore_strategy"):
            if not isinstance(row[name],str) or len(row[name])>2000:
                raise ValueError("预设字段超长")
        if row["project"] and not Path(row["project"]).is_absolute():
            raise ValueError("项目绑定需要绝对路径")
        for name in ("requirements","tags","sources","categories"):
            items = row[name]
            if not isinstance(items,list) or len(items)>150 or any(not isinstance(x,str) or len(x)>400 for x in items):
                raise ValueError("无效的分类或依赖清单")
        row["changes"] = _changes(row["changes"])
        row["managed_scope"] = _changes(row["managed_scope"],True)
        row["top_k"] = bounds(row["top_k"],1,50)
        row["budget"] = bounds(row["budget"],128,32000)
        row["sort"] = bounds(row["sort"],0,100000)
        if args.get("auto_switch") is True:
            raise ValueError("请先为指定项目预览实际差异并单独授予切换权限")
        row["auto_switch"]=False
        if row["parent"]:
            self.resolved(row["parent"],(row["id"],))
        row["version"] += 1
        with self.state.db() as db:
            self._write(db,row)
            db.execute("DELETE FROM project_grants WHERE json_extract(payload,'$.preset')=?", (row["id"],))
        return row

    def listing(self,query=""):
        with self.state.db() as db:
            rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM presets")]
            grants={r[0] for r in db.execute("SELECT json_extract(payload,'$.preset') FROM project_grants")}
        for r in rows: r["auto_switch"]=r["id"] in grants
        rows = [r for r in rows if query.casefold() in (r["name"]+" "+" ".join(r["tags"])).casefold()]
        rows.sort(key=lambda r:(not r["favorite"],r["sort"],r["name"]))
        return {"items":rows,"total":len(rows)}

    def recommend(self,args):
        project = str(args.get("project",""))
        value = (str(args.get("query",""))+" "+project).casefold()[:4000]
        extensions = set(re.findall(r"\.[a-z0-9]{1,8}\b",value))
        results=[]
        for row in self.listing()["items"]:
            hits=[tag for tag in row["tags"] if tag.casefold() in value]
            score = len(hits)*2
            reasons = list(hits)
            if project and row["project"] and os.path.normcase(os.path.abspath(project)) == os.path.normcase(row["project"]):
                score += 100
                reasons.append("已绑定项目")
            if row["id"] in {EXTENSIONS.get(e) for e in extensions}:
                score += 3
                reasons.append("文件类型")
            if score:
                results.append({**row,"score":score,"reasons":reasons})
        results.sort(key=lambda x:(-x["score"],not bool(x["last_used"]),x["sort"]))
        return {"items":results[:10],"total":len(results)}

    def current(self,env):
        with self.state.db() as db:
            result = db.execute("SELECT payload FROM active WHERE env=?",(env,)).fetchone()
        return json.loads(result[0]) if result else {"id":None,"name":None,"environment":env}

    def _env(self,args,profile=None):
        return args.get("environment") or (profile or {}).get("environment") or self.adapter.dispatch("adapter.environments",{})["selected"]

    def plan(self,args):
        row = self.resolved(args["id"])
        env = self._env(args,row)
        if row["environment"] and env!=row["environment"]:
            raise ValueError("预设绑定了其他配置环境")
        inventory = self.adapter.dispatch("adapter.inventory",{"environment":env})
        items = [*inventory["skills"],*inventory["mcp"]]
        changes = {_cap(c):c for c in row["changes"]}
        managed = _changes(args.get("managed_scope", row["managed_scope"]),True)
        words = RULES.get(row["id"],[])
        for item in items:
            kind = item.get("kind","skill")
            identity=(kind,item["id"])
            name = item["name"].casefold()
            match = row["id"]=="all" or any(word in name for word in words)
            if match and item.get("mutable") and not item.get("protected") and identity not in changes:
                changes[identity]={"kind":kind,"id":item["id"],"enabled":True}
        missing = [v for v in row["requirements"] if not shutil.which(v)]
        available = {(x.get("kind","skill"),x["id"]) for x in items}
        missing.extend(c["id"] for c in changes.values() if _cap(c) not in available)
        warnings=[]
        if row["mode"]=="whitelist" and not managed:
            warnings.append("请在授权管理清单中选择可停用的能力。当前清单为空。")
        if row["scope"]=="project" or args.get("project"):
            env_info = next((x for x in self.adapter.dispatch("adapter.environments",{})["items"] if x["id"]==env),{})
            if env_info.get("scope")!="project":
                missing.append("目标环境无法证明项目级隔离，可选择专用配置环境并使用环境范围")
            requested=args.get("project") or row["project"]
            if requested and Path(requested).resolve()!=Path(env_info.get("project") or ".").resolve():
                missing.append("项目路径与所选配置环境不匹配")
            if args.get("project") and row["project"] and Path(args["project"]).resolve()!=Path(row["project"]).resolve():
                missing.append("项目路径与预设绑定不匹配")
        if missing:
            return {"id":None,"changes":list(changes.values()),"warnings":warnings,"missing":missing,
                    "blocked":True,"requires_shared_ack":False,"environment":env}
        plan_args={"environment":env,"changes":list(changes.values()),"mode":row["mode"],"label":row["name"]}
        if managed or row["mode"]=="whitelist":
            plan_args["managed_scope"]=managed
        if row["permissions"]:
            plan_args["permissions"]=row["permissions"]
        adapter_plan = self.adapter.dispatch("adapter.plan",plan_args)
        planid=secrets.token_hex(16)
        payload={"preset":row["id"],"version":row["version"],"env":env,"adapter_plan":adapter_plan["id"],
                 "temporary":bool(args.get("temporary") or row["scope"]=="temporary"),
                 "base_hash":adapter_plan["base_hash"],"changes":adapter_plan["changes"],
                 "requires_shared_ack":adapter_plan["requires_shared_ack"]}
        with self.state.db() as db:
            db.execute("DELETE FROM plans WHERE created<?",(time.time()-1800,))
            db.execute("INSERT INTO plans VALUES(?,?,?)",(planid,json.dumps(payload),time.time()))
        return {**adapter_plan,"id":planid,"missing":[],"blocked":False,
                "warnings":[*warnings,*adapter_plan.get("warnings",[])]}

    def apply(self,args):
        confirmed(args)
        planid=args["plan_id"]
        with self.state.db() as db:
            item=db.execute("SELECT payload FROM plans WHERE id=? AND created>?",(planid,time.time()-1800)).fetchone()
        if not item:
            raise ValueError("计划不存在或已过期，请重新预览")
        plan=json.loads(item[0])
        profile=self.get(plan["preset"])
        if profile["version"]!=plan["version"]:
            raise ValueError("预设已被编辑，请重新预览")
        previous=self.current(plan["env"])
        res=self.adapter.dispatch("adapter.commit",{"plan_id":plan["adapter_plan"],"authorized":True,
                                                    "ack_shared":args.get("ack_shared") is True})
        result={**res,"id":profile["id"],"name":profile["name"],"environment":plan["env"],
                "temporary":plan["temporary"],"previous":{k:v for k,v in previous.items() if k!="previous"},
                "applied_at":now(),"top_k":profile["top_k"],"budget":profile["budget"],
                "sources":profile["sources"],"tags":profile["tags"],"categories":profile["categories"]}
        with self.state.db() as db:
            db.execute("DELETE FROM plans WHERE id=?",(planid,))
            db.execute("INSERT OR REPLACE INTO active VALUES(?,?)",(plan["env"],json.dumps(result)))
            profile["last_used"]=result["applied_at"]
            db.execute("UPDATE presets SET payload=? WHERE id=?",(json.dumps(profile),profile["id"]))
        return result

    def dispatch(self,action,args):
        key=args.get("id")
        if action=="list": return self.listing(str(args.get("query",""))[:120])
        if action=="get": return self.get(key)
        if action=="save": return self.save(args)
        if action=="recommend": return self.recommend(args)
        if action=="plan": return self.plan(args)
        if action=="apply": return self.apply(args)
        if action=="current": return self.current(self._env(args))
        if action in ("authorize_project","project_open","revoke_project"):
            return self.project_binding(action,args)
        if action=="restore_revision":
            confirmed(args)
            with self.state.db() as db:
                record=db.execute("SELECT payload FROM revisions WHERE id=? AND version=?",(key,int(args["version"]))).fetchone()
            if not record: raise ValueError("未找到指定版本")
            return self.save({**json.loads(record[0]),"id":key,"auto_switch":False})
        if action=="copy":
            item=self.get(key)
            return self.save({**item,"id":None,"auto_switch":False,"name":args.get("name") or item["name"]+" · 副本"})
        if action=="delete":
            confirmed(args)
            self.get(key)
            if any(p["parent"]==key for p in self.listing()["items"]):
                raise ValueError("其他预设继承自此项")
            with self.state.db() as db:
                if any(json.loads(r[0]).get("id")==key for r in db.execute("SELECT payload FROM active")):
                    raise ValueError("请先恢复当前预设")
                db.execute("DELETE FROM presets WHERE id=?",(key,))
                db.execute("DELETE FROM project_grants WHERE json_extract(payload,'$.preset')=?",(key,))
            return {"id":key,"deleted":True}
        if action=="history":
            with self.state.db() as db:
                rows=db.execute("SELECT * FROM revisions WHERE id=? ORDER BY version DESC LIMIT 100",(key,))
                return {"items":[{**json.loads(r["payload"]),"time":r["time"]} for r in rows]}
        if action=="compare":
            a,b=self.resolved(key), self.resolved(args["other_id"])
            return {"changes":[{"field":k,"before":a[k],"after":b[k]} for k in sorted(FIELDS) if a[k]!=b[k]]}
        if action=="export":
            item=self.get(key)
            path=self.state.root/"exports"/("preset-"+item["id"]+".json")
            write_json(path,{**item,"project":"","environment":"","parent":"","auto_switch":False})
            return {"path":str(path)}
        if action=="import":
            path=Path(args["path"])
            if path.suffix.lower()!=".json" or path.stat().st_size>256000:
                raise ValueError("预设导入需要小于 256 KB 的 JSON 文件")
            payload=json.loads(path.read_text("utf-8-sig"))
            return self.save({**payload,"id":None,"parent":"","project":"","environment":"","auto_switch":False})
        if action=="restore":
            confirmed(args)
            env=self._env(args)
            current=self.current(env)
            if not current.get("id"):
                raise ValueError("此环境没有可恢复的预设")
            result={"status":"unchanged"}
            if current.get("snapshot_id") and current.get("status")!="unchanged":
                result=self.adapter.dispatch("adapter.restore",{"snapshot_id":current["snapshot_id"],
                    "authorized":True,"ack_shared":args.get("ack_shared") is True})
            previous=current.get("previous") or {"id":None,"name":None,"environment":env}
            with self.state.db() as db:
                db.execute("INSERT OR REPLACE INTO active VALUES(?,?)",(env,json.dumps(previous)))
            return {**result,"current":previous}
        raise ValueError("未知预设操作")

    def project_binding(self,action,args):
        """A local project-open event can reuse only the exact, reviewed transaction."""
        if action=="authorize_project":
            confirmed(args)
            with self.state.db() as db:
                row=db.execute("SELECT payload FROM plans WHERE id=? AND created>?",(args["plan_id"],time.time()-1800)).fetchone()
            if not row: raise ValueError("差异预览已过期")
            grant=json.loads(row[0])
            p=self.get(grant["preset"])
            if p["version"]!=grant["version"]: raise ValueError("预设版本已变更")
            env=self.adapter.env(grant["env"])
            if env["scope"]!="project" or not p["project"] or Path(p["project"]).resolve()!=Path(env["project"]).resolve():
                raise ValueError("项目预授权需要匹配的项目级 Codex 配置")
            if grant["requires_shared_ack"] and args.get("ack_shared") is not True:
                raise PermissionError("需要确认此项目内其他会话的共享影响")
            path=os.path.normcase(str(Path(p["project"]).resolve()))
            with self.state.db() as db:
                db.execute("INSERT OR REPLACE INTO project_grants VALUES(?,?)",(path,json.dumps(grant)))
            return {"id":p["id"],"project":p["project"],"environment":env["id"],"auto_switch":True}
        project=Path(str(args.get("project","")))
        if not project.is_absolute() or not project.is_dir(): raise ValueError("请选择实际项目目录")
        path=os.path.normcase(str(project.resolve()))
        if action=="revoke_project":
            confirmed(args)
            with self.state.db() as db: db.execute("DELETE FROM project_grants WHERE project=?",(path,))
            return {"project":str(project),"auto_switch":False}
        with self.state.db() as db:
            row=db.execute("SELECT payload FROM project_grants WHERE project=?",(path,)).fetchone()
        if not row:
            return {"applied":False,"reason":"项目尚未预授权","recommendations":self.recommend({"project":str(project)})["items"]}
        grant=json.loads(row[0])
        p=self.resolved(grant["preset"])
        preview=self.plan({"id":p["id"],"environment":grant["env"],"project":str(project),"temporary":grant["temporary"]})
        if (p["version"]!=grant["version"] or preview["blocked"] or preview["base_hash"]!=grant["base_hash"]
                or preview["changes"]!=grant["changes"]):
            return {"applied":False,"reason":"配置、依赖或预设已变更，请重新核对差异","plan":preview}
        result=self.apply({"plan_id":preview["id"],"authorized":True,"ack_shared":grant["requires_shared_ack"]})
        return {"applied":True,"result":result}
