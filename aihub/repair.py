"""Offline recovery entry point, usable even when the primary database will not open."""
import json
import os
import secrets
import tempfile
from pathlib import Path
from types import SimpleNamespace

from .backup import Backups, DBS, _check_tree
from .core import State, data_gate, reparse


def repair(root,key):
    root=Path(root).absolute()
    if any(p.exists() and reparse(p) for p in (root,*root.parents)):
        raise ValueError("恢复目标含重解析点")
    if json.loads((root/".aihub-data").read_text("utf-8"))!={"format":1,"product":"AI Hub"}:
        raise ValueError("请选择已有的 AI Hub 数据目录")
    helper=Backups(SimpleNamespace(root=root))
    with data_gate(root):
        helper.inspect(key)
        recovery=root/"backups"/("repair-"+secrets.token_hex(8))
        recovery.mkdir()
        moved=[]
        try:
            for name in DBS:
                db=root/name
                for suffix in ("","-wal","-shm","-journal"):
                    file=Path(str(db)+suffix)
                    _check_tree(root,file)
                    if file.exists():
                        dest=recovery/file.name
                        os.replace(file,dest)
                        moved.append((file,dest))
            result=helper._install(key,root,False)
        except BaseException:
            for file,dest in reversed(moved):
                os.replace(dest,file)
            raise
        State(root).audit("backup.repair","ok","已保留修复前的数据库文件")
        return {**result,"preserved":str(recovery)}
