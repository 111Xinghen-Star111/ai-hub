"""Versioned deployment of explicitly imported Skill bundles."""
import os
import shutil
import tempfile
import uuid
from pathlib import Path

from .adapter_inventory import identifier, read_skill, skill_id
from .adapter_store import AdapterError, no_link, now, require_authorization, sha


def bundle_files(root):
    no_link(root)
    files=[]
    total=0
    if not (root/"SKILL.md").is_file():
        raise AdapterError("invalid_skill","缺少 SKILL.md。")
    for current, dirs, names in os.walk(root,followlinks=False):
        folder=Path(current)
        dirs[:]=[x for x in dirs if x not in {".git","__pycache__","node_modules"}]
        for name in dirs+names:
            no_link(folder/name)
        for name in names:
            path=folder/name
            if name.lower() in {".env","auth.json","credentials.json","id_rsa","id_ed25519"} or name.lower().endswith((".pfx",".pem",".key")):
                raise AdapterError("private_file","Skill 包含凭据文件，请提供仅含 Skill 资源的目录。")
            size=path.stat().st_size
            total+=size
            if len(files)>=400 or size>8*1024*1024 or total>32*1024*1024:
                raise AdapterError("too_large","Skill 包超出本地管理的大小或文件数限制。")
            files.append((path.relative_to(root),path))
    return sorted(files,key=lambda item:item[0].as_posix())


def digest_bundle(root):
    return sha("\n".join(str(rel.as_posix())+"\0"+sha(file.read_bytes()) for rel,file in bundle_files(root)).encode())


def copy_bundle(src,dst):
    files=bundle_files(src)
    dst.mkdir(parents=True,exist_ok=True)
    for rel,p in files:
        target=dst/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(p,target)


def remove_staging(folder,parent):
    if folder.parent.resolve()!=parent.resolve() or not folder.name.startswith(".aihub-"):
        raise AdapterError("unsafe_path","临时目录超出本次部署范围。")
    no_link(folder)
    if folder.exists():
        shutil.rmtree(folder)


def skill_operation(adapter,env,action,args):
    store=adapter.store
    if action=="favorite":
        row=adapter.find("skill",env,args.get("id"))
        store.put("favorite",env["id"]+"|"+row["id"],args.get("favorite") is True)
        return {"id":row["id"],"favorite":args.get("favorite") is True}
    require_authorization(args)
    adapter.write_access(env,args)
    scope=Path(env["project"])/".agents"/"skills" if env.get("project") else Path(env["home"])/"skills"
    no_link(scope)
    scope.mkdir(parents=True, exist_ok=True)
    if action in {"install","update"}:
        supplied = Path(str(args.get("source","")))
        if not supplied.is_absolute():
            raise AdapterError("invalid_source","请提供 Skill 目录或 SKILL.md 的绝对路径。")
        no_link(supplied)
        if supplied.is_dir():
            supplied=supplied/"SKILL.md"
        if supplied.name!="SKILL.md" or not supplied.is_file():
            raise AdapterError("invalid_source","选择的资源没有 SKILL.md。")
        meta=read_skill(supplied)
        if meta["errors"]:
            raise AdapterError("invalid_skill","SKILL.md 缺少有效的名称、说明或 YAML 头。")
        slug=identifier(meta["name"])
        if Path(slug).is_reserved() or slug.endswith("."):
            raise AdapterError("invalid_skill","Skill 名称不能用作 Windows 目录名。")
    if action=="install":
        target=scope/slug
        if target.exists():
            raise AdapterError("already_exists","同名 Skill 已存在，更新必须明确选择受管安装。")
        id_=skill_id(target/"SKILL.md")
    else:
        id_=str(args.get("id",""))
        owner=store.get("skill_owned",env["id"]+"|"+id_)
        if not owner:
            raise AdapterError("unmanaged","仅可直接编辑或移除 AI Hub 部署的 Skill。")
        target=scope/identifier(owner["slug"])
    no_link(target)
    key=env["id"]+"|"+id_
    versions=adapter.data/"skills"/"adapter-versions"
    with store.lock(str(target)):
        owner=store.get("skill_owned",key)
        if action!="install":
            if not target.is_dir() or digest_bundle(target)!=owner["current"]:
                raise AdapterError("skill_conflict","安装目录出现外部修改，已保留现有文件。")
        if action=="update" and meta["name"]!=owner["slug"]:
            raise AdapterError("invalid_skill","更新包的名称与当前安装不一致。")
        stage=Path(tempfile.mkdtemp(prefix=".aihub-stage-",dir=scope))
        displaced=scope/(".aihub-prev-"+uuid.uuid4().hex)
        try:
            if action in {"install","update"}:
                copy_bundle(supplied.parent,stage)
            elif action=="edit":
                content=args.get("content")
                if not isinstance(content,str) or len(content.encode())>512*1024:
                    raise AdapterError("invalid_skill","编辑内容无效或超过 512 KiB。")
                copy_bundle(target,stage)
                (stage/"SKILL.md").write_text(content,encoding="utf-8")
            elif action=="rollback":
                history=owner["history"]
                lineage=owner.get("lineage",history)
                requested=args.get("version") or (lineage[-2] if len(lineage)>=2 else None)
                if requested not in history or requested==owner["current"]:
                    raise AdapterError("no_version","没有可回退的所选历史版本。")
                copy_bundle(versions/requested,stage)
            elif action!="uninstall":
                raise AdapterError("unsupported","未实现的 Skill 操作。")
            if action!="uninstall":
                checked=read_skill(stage/"SKILL.md")
                if checked["errors"] or checked["name"]!=target.name:
                    raise AdapterError("invalid_skill","新版本的名称或格式与安装不一致。")
                digest=digest_bundle(stage)
                versions.mkdir(parents=True,exist_ok=True)
                archive=versions/digest
                with store.lock("version-"+digest):
                    if not archive.is_dir():
                        staging=Path(tempfile.mkdtemp(prefix=".aihub-version-",dir=versions))
                        try:
                            copy_bundle(stage,staging)
                            staging.rename(archive)
                        finally:
                            remove_staging(staging,versions)
                    if digest_bundle(archive)!=digest:
                        raise AdapterError("damaged_history","Skill 历史副本校验失败。")
            if target.exists():
                if not owner or digest_bundle(target)!=owner["current"]:
                    raise AdapterError("skill_conflict","有其他写入者修改了 Skill。")
                target.rename(displaced)
            published=False
            try:
                if action=="uninstall":
                    store.delete("skill_owned",key)
                else:
                    stage.rename(target)
                    published=True
                    history=list(owner["history"]) if owner else []
                    lineage=list(owner.get("lineage",history)) if owner else []
                    if digest not in history:
                        history.append(digest)
                    if action=="rollback":
                        lineage=lineage[:lineage.index(digest)+1] if digest in lineage else lineage+[digest]
                    elif not lineage or lineage[-1]!=digest:
                        lineage.append(digest)
                    store.put("skill_owned",key,{"id":id_,"slug":target.name,"current":digest,"history":history,"lineage":lineage,"at":now()})
            except Exception:
                if published and target.is_dir() and digest_bundle(target)==digest:
                    target.rename(stage)
                if displaced.exists() and not target.exists():
                    displaced.rename(target)
                raise
            remove_staging(displaced,scope)
        finally:
            remove_staging(stage,scope)
    store.put("pending",key,True)
    return {"id":id_,"path":str(target/"SKILL.md"),"status":"removed" if action=="uninstall" else "pending_reload",
            "version":None if action=="uninstall" else digest}
