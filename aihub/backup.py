"""Verified full/delta archives. Restore replaces only enumerated Hub-owned files."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from .core import State, data_gate, digest, now, reparse, write_json

_ID = re.compile(r"[a-f0-9]{32}\Z")
_SHA = re.compile(r"[a-f0-9]{64}\Z")
DBS = {"database/hub.sqlite3","database/knowledge.sqlite3"}
LIMIT_FILES = 80000
LIMIT_BYTES = 12 * 1024**3
PORTABLE = "config/portable-adapter.json"


def _safe_rel(name):
    if not isinstance(name,str) or "\\" in name or ":" in name or len(name)>640:
        raise ValueError("无效归档路径")
    p=PurePosixPath(name)
    if name!=p.as_posix() or p.is_absolute() or any(x in ("..",".","") or x.endswith((" ","."))
            or Path(x).is_reserved() for x in p.parts):
        raise ValueError("归档路径越界")
    if name in DBS or name==PORTABLE:
        return name
    if name.startswith("knowledge/blobs/") and len(p.parts)==4 and _SHA.fullmatch(p.name) and p.parts[2]==p.name[:2]:
        return name
    if (name.startswith("knowledge/licenses/") or name.startswith("skills/adapter-versions/")) and len(p.parts)>=3:
        if p.name.casefold() in {"auth.json",".env","credentials","credentials.json","config.toml"}:
            raise ValueError("归档含凭据或客户端配置文件")
        return name
    raise ValueError("归档包含未托管路径")


def _check_tree(root,p):
    if not p.is_relative_to(root) or any(item.exists() and reparse(item) for item in (p,*p.parents) if item.is_relative_to(root)):
        raise ValueError("恢复路径不在受管目录")


def recover_install(root):
    """Undo an interrupted publication before any database is reopened."""
    journal=root/".aihub-restore.json"
    if not journal.exists(): return
    _check_tree(root,journal)
    if journal.stat().st_size>24*1024*1024: raise ValueError("恢复事务清单过大")
    record=json.loads(journal.read_text("utf-8"))
    if record.get("format")!=1 or not re.fullmatch(r"restore-[A-Za-z0-9_-]{6,64}",record.get("stage","")):
        raise ValueError("恢复事务清单无效")
    stage=root/"cache"/record["stage"]
    _check_tree(root,stage)
    entries=record["entries"]
    if not isinstance(entries,dict) or len(entries)>LIMIT_FILES: raise ValueError("恢复事务条目无效")
    for name,desc in reversed(list(entries.items())):
        _safe_rel(name)
        dest=root/name
        prior=stage/"previous"/name
        _check_tree(root,dest)
        _check_tree(root,prior)
        if not _SHA.fullmatch(desc["incoming"]) or type(desc["existed"]) is not bool:
            raise ValueError("恢复事务哈希无效")
        if prior.exists():
            if dest.exists() and digest(dest)!=desc["incoming"]:
                raise ValueError("恢复中断后目标又被修改，原件保存在恢复暂存目录")
            os.replace(prior,dest)
        elif not desc["existed"] and dest.exists():
            if digest(dest)!=desc["incoming"]:
                raise ValueError("恢复中新建的文件已被修改，需人工确认")
            dest.unlink()
    journal.unlink()


def _snapshot_db(source,dest,sanitize=False):
    target_db=sqlite3.connect(dest)
    source_db=sqlite3.connect(source.as_uri()+"?mode=ro",uri=True,timeout=10)
    try:
        source_db.backup(target_db)
        if sanitize:
            with target_db:
                for table in ("plans","approvals","active","timers"):
                    target_db.execute("DELETE FROM "+table)
                if target_db.execute("SELECT 1 FROM sqlite_master WHERE name='project_grants'").fetchone():
                    target_db.execute("DELETE FROM project_grants")
                # Reauthorize process startup and remote requests in the restored environment.
                target_db.execute("DELETE FROM settings WHERE name IN ('mcp_requests','autostart','sync_hours','backup_hours','monitor_minutes')")
            target_db.execute("VACUUM")
    finally:
        source_db.close()
        target_db.close()


class Backups:
    def __init__(self,state,adapter=None):
        self.state=state
        self.root=state.root
        self.folder=self.root/"backups"
        self.adapter=adapter

    def _path(self,key):
        if not isinstance(key,str) or not _ID.fullmatch(key):
            raise ValueError("无效备份 ID")
        p=self.folder/(key+".zip")
        _check_tree(self.root,p)
        return p

    def manifest(self,key):
        try:
            with zipfile.ZipFile(self._path(key)) as z:
                names=z.namelist()
                if len(names)>LIMIT_FILES or len(set(n.casefold() for n in names))!=len(names):
                    raise ValueError("备份文件过多或重名")
                if z.getinfo("manifest.json").file_size>20*1024*1024:
                    raise ValueError("备份索引超出大小限制")
                result=json.loads(z.read("manifest.json"))
                if result["format"]!=1 or result["id"]!=key or result["mode"] not in ("full","incremental"):
                    raise ValueError("备份标识或格式不匹配")
                if (result["mode"]=="full")!=(result["parent"] is None):
                    raise ValueError("备份父链不匹配")
                entries=result["files"]
                if len(entries)>LIMIT_FILES or len({x.casefold() for x in entries})!=len(entries):
                    raise ValueError("备份清单过大或存在大小写冲突")
                total=0
                for name,desc in entries.items():
                    _safe_rel(name)
                    if not _SHA.fullmatch(desc["sha256"]) or type(desc["size"])!=int or desc["size"]<0:
                        raise ValueError("备份校验信息不完整")
                    total+=desc["size"]
                if total>LIMIT_BYTES or "database/hub.sqlite3" not in entries:
                    raise ValueError("备份总量超限或缺少主数据库")
                for info in z.infolist():
                    if info.filename=="manifest.json":
                        continue
                    if not info.filename.startswith("files/"):
                        raise ValueError("归档含未知成员")
                    name=_safe_rel(info.filename[6:])
                    if name not in entries or info.file_size!=entries[name]["size"]:
                        raise ValueError("备份载荷与清单不一致")
                return result
        except (KeyError,OSError,zipfile.BadZipFile,TypeError) as exc:
            raise ValueError("备份损坏或父备份缺失") from exc

    def listing(self):
        items=[]
        for p in self.folder.glob("*.zip"):
            if not _ID.fullmatch(p.stem):
                continue
            try:
                m=self.manifest(p.stem)
                items.append({k:m[k] for k in ("id","mode","parent","created")} |
                             {"count":len(m["files"]),"size":p.stat().st_size,"status":"available"})
            except ValueError:
                items.append({"id":p.stem,"status":"invalid","created":"","count":0})
        items.sort(key=lambda r:r["created"],reverse=True)
        return {"items":items,"total":len(items)}

    def _source_files(self,stage):
        files={}
        for name in DBS:
            path=self.root/name
            _check_tree(self.root,path)
            if path.is_file():
                copy=stage/path.name
                _snapshot_db(path,copy,name=="database/hub.sqlite3")
                files[name]=copy
        for directory in ("knowledge/blobs","knowledge/licenses","skills/adapter-versions"):
            folder=self.root/directory
            if not folder.exists(): continue
            _check_tree(self.root,folder)
            for path in folder.rglob("*"):
                _check_tree(self.root,path)
                if path.is_file():
                    name=path.relative_to(self.root).as_posix()
                    try: _safe_rel(name)
                    except ValueError: continue
                    files[name]=path
        if self.adapter:
            path=stage/"portable-adapter.json"
            write_json(path,self.adapter.dispatch("adapter.export_managed",{}))
            files[PORTABLE]=path
        return files

    def create(self,mode="full"):
        if mode not in ("full","incremental"): raise ValueError("未知备份模式")
        with data_gate(self.root), tempfile.TemporaryDirectory(dir=self.root/"cache") as temp:
            stage=Path(temp)
            key=secrets.token_hex(16)
            parent=None
            old={}
            if mode=="incremental":
                items=self.listing()["items"]
                if items:
                    parent=items[0]["id"]
                    old=self.manifest(parent)["files"]
                    if len(self.chain(parent))>=32:
                        parent=None
                if parent is None: mode="full"
            files=self._source_files(stage)
            desc={}
            payload=stage/"backup.tmp"
            with zipfile.ZipFile(payload,"x",zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
                for name,path in files.items():
                    h=digest(path)
                    desc[name]={"sha256":h,"size":path.stat().st_size}
                    if mode=="full" or desc[name]!=old.get(name):
                        z.write(path,"files/"+name)
                m={"format":1,"id":key,"mode":mode,"parent":parent,"created":now(),"files":desc}
                z.writestr("manifest.json",json.dumps(m,ensure_ascii=False))
            if len(files)>LIMIT_FILES or sum(v["size"] for v in desc.values())>LIMIT_BYTES:
                raise ValueError("备份超过可恢复大小")
            os.replace(payload,self._path(key))
            return {k:v for k,v in m.items() if k!="files"} | {"count":len(desc),"size":self._path(key).stat().st_size}

    def chain(self,key):
        chain=[]
        while key:
            if any(m["id"]==key for m in chain) or len(chain)>=40:
                raise ValueError("备份链过长或含循环")
            m=self.manifest(key)
            chain.append(m)
            key=m["parent"]
        return chain

    def _extract(self,key,stage):
        chain=self.chain(key)
        expected=chain[0]["files"]
        found=set()
        for manifest in chain:
            with zipfile.ZipFile(self._path(manifest["id"])) as z:
                for name in (n[6:] for n in z.namelist() if n.startswith("files/")):
                    if name not in expected or name in found:
                        continue
                    target=stage/name
                    target.parent.mkdir(parents=True,exist_ok=True)
                    with z.open("files/"+name) as source,target.open("xb") as out:
                        shutil.copyfileobj(source,out,1024*256)
                    if digest(target)!=expected[name]["sha256"]:
                        raise ValueError("备份内容哈希不匹配")
                    if name.startswith("knowledge/blobs/") and target.name!=expected[name]["sha256"]:
                        raise ValueError("知识资源内容地址与实际内容不匹配")
                    if name in DBS:
                        conn=sqlite3.connect(target.as_uri()+"?mode=ro",uri=True)
                        try:
                            conn.execute("PRAGMA trusted_schema=OFF")
                            if conn.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                                raise ValueError("数据库完整性检查失败")
                            if name.endswith("hub.sqlite3") and conn.execute("PRAGMA user_version").fetchone()[0]!=1:
                                raise ValueError("备份数据库版本不受支持")
                        finally:
                            conn.close()
                    found.add(name)
        if found!=set(expected):
            raise ValueError("缺少可验证的增量备份数据")
        return chain[0]

    def inspect(self,key):
        with tempfile.TemporaryDirectory(dir=self.root/"cache") as temp:
            m=self._extract(key,Path(temp))
        return {"id":key,"mode":m["mode"],"count":len(m["files"]),"verified":True,"created":m["created"]}

    def _install(self,key,target,keep_recovery):
        temp=Path(tempfile.mkdtemp(prefix="restore-",dir=target/"cache"))
        journal=target/".aihub-restore.json"
        try:
            stage=temp/"files"
            stage.mkdir()
            m=self._extract(key,stage)
            old=temp/"previous"
            backup_id=self.create("full")["id"] if keep_recovery else None
            entries={name:{"existed":(target/name).exists(),"incoming":desc["sha256"]} for name,desc in m["files"].items()}
            write_json(journal,{"format":1,"stage":temp.name,"entries":entries})
            try:
                for name in m["files"]:
                    dest=target/name
                    _check_tree(target,dest)
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    if name in DBS and dest.is_file():
                        conn=sqlite3.connect(dest,timeout=5)
                        try:
                            if conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]!=0:
                                raise ValueError("数据库正在被使用，请结束正在运行的任务")
                        finally: conn.close()
                        if any(Path(str(dest)+tail).exists() for tail in ("-wal","-shm")):
                            raise ValueError("数据库有活动连接，请稍后重试")
                    prior=None
                    if dest.exists():
                        prior=old/name
                        prior.parent.mkdir(parents=True,exist_ok=True)
                        os.replace(dest,prior)
                    os.replace(stage/name,dest)
            except BaseException:
                recover_install(target)
                raise
            journal.unlink()
            State(target)
        finally:
            if not journal.exists() and temp.resolve().parent==(target/"cache").resolve() and not reparse(temp):
                shutil.rmtree(temp,ignore_errors=True)
        return {"id":key,"restored":len(m["files"]),"data_dir":str(target),"recovery_backup":backup_id,
                "reconnect_required":True}

    def restore(self,key,authorized):
        if authorized is not True: raise PermissionError("恢复需要确认")
        with data_gate(self.root):
            result=self._install(key,self.root,True)
            if self.adapter and (self.root/PORTABLE).is_file():
                self.adapter.dispatch("adapter.import_managed",{"payload":json.loads((self.root/PORTABLE).read_text("utf-8")),
                                                              "authorized":True})
            return result

    def migrate(self,target,authorized):
        if authorized is not True: raise PermissionError("迁移需要确认")
        target=Path(target).expanduser().absolute()
        if target==self.root or self.root in target.parents or target in self.root.parents:
            raise ValueError("目的目录须独立于现有数据目录")
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise ValueError("目的目录必须为空")
        with data_gate(self.root):
            key=self.create("full")["id"]
            new=State(target)
            with data_gate(new.root):
                res=self._install(key,new.root,False)
                with new.db() as db:
                    for r in db.execute("SELECT id,payload FROM presets").fetchall():
                        preset=json.loads(r["payload"])
                        if preset["project"] or preset["environment"]:
                            preset.update(project="",environment="",auto_switch=False)
                            db.execute("UPDATE presets SET payload=? WHERE id=?",(json.dumps(preset),r["id"]))
                if self.adapter and (new.root/PORTABLE).is_file():
                    type(self.adapter)(new.root).dispatch("adapter.import_managed",{
                        "payload":json.loads((new.root/PORTABLE).read_text("utf-8")),"authorized":True})
        return {**res,"activate_on_next_launch":True,"source_dir":str(self.root)}
