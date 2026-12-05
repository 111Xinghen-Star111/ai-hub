"""Verify a packaged installation before replacing it or uninstalling known files."""
import json
import re
from pathlib import Path, PurePosixPath

from .core import digest, reparse

MANIFEST=".aihub-install.json"


def verify(root, allow_extra=False):
    root=Path(root).absolute()
    if root==root.parent or not root.is_dir() or any(reparse(p) for p in (root,*root.parents)):
        raise ValueError("安装目录含重解析点或无效")
    p=root/MANIFEST
    if not p.is_file() or reparse(p) or p.stat().st_size>4_000_000:
        raise ValueError("不是已登记的 AI Hub 安装目录")
    manifest=json.loads(p.read_text("utf-8"))
    if manifest.get("product")!="AI Hub Windows" or manifest.get("format")!=1:
        raise ValueError("安装标识不匹配")
    files=manifest["files"]
    if not {"AIHub.exe","AIHubDesk.exe"}<=set(files):
        raise ValueError("载荷清单缺少必需文件")
    for name,h in files.items():
        f=PurePosixPath(name)
        if (f.as_posix()!=name or f.is_absolute() or ".." in f.parts or ":" in name or "\\" in name or
            not re.fullmatch("[0-9a-f]{64}",h)):
            raise ValueError("安装清单条目无效")
        path=root/name
        if any(part.exists() and reparse(part) for part in (path,*path.parents) if part.is_relative_to(root)):
            raise ValueError("安装目录存在重解析点")
        if not path.is_file() or digest(path)!=h:
            raise ValueError("安装文件已被修改，请先备份并检查 "+name)
    if not allow_extra:
        known=set(files) | {MANIFEST,"Uninstall.exe"}
        for path in root.rglob("*"):
            if reparse(path):
                raise ValueError("安装目录存在重解析点")
            if path.is_file() and path.relative_to(root).as_posix() not in known:
                raise ValueError("安装目录含附加文件，请先移出这些文件")
    return manifest


def clean_previous(root,expected_target):
    root=Path(root).absolute()
    target=Path(expected_target).absolute()
    if root!=target.with_name(target.name+".aihub-previous") or not (target/MANIFEST).is_file():
        raise ValueError("只可清理本次升级产生的旧程序目录")
    m=verify(root)
    for name in (*m["files"],MANIFEST,"Uninstall.exe"):
        (root/name).unlink(missing_ok=True)
    for d in sorted((p for p in root.rglob("*") if p.is_dir()),key=lambda p:len(p.parts),reverse=True):
        d.rmdir()
    root.rmdir()
