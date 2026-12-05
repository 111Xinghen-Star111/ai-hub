"""Build the standalone application, generate verified manifests and compile the NSIS installer."""
import argparse
import importlib.metadata as metadata
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from aihub import PRODUCT_NAME, __version__
from aihub.core import digest, write_json
from aihub.deployment import MANIFEST


def build(nsis,skip_freeze=False):
    tmp=ROOT/".work"/"tmp"
    tmp.mkdir(parents=True,exist_ok=True)
    env={**os.environ,"TMP":str(tmp),"TEMP":str(tmp),"PYTHONUTF8":"1",
         "PYINSTALLER_CONFIG_DIR":str(ROOT/".work"/"pyinstaller"),"PYTHONDONTWRITEBYTECODE":"1"}
    dist=ROOT/"dist"
    if not skip_freeze:
        subprocess.run([sys.executable,"-B","-m","PyInstaller","--noconfirm","--distpath",str(dist),
                        "--workpath",str(ROOT/".work"/"freeze"),str(ROOT/"packaging"/"AIHub.spec")],
                       cwd=ROOT,env=env,check=True)
    payload=dist/"AIHub"
    licenses=payload/"licenses"
    licenses.mkdir(exist_ok=True)
    shutil.copyfile(ROOT/"LICENSE",licenses/"AIHub-LICENSE.txt")
    versions=[]
    for d in metadata.distributions():
        name=d.metadata["Name"]
        if not name: continue
        versions.append(name+"=="+d.version)
        for f in d.files or []:
            if "dist-info" in f.as_posix() and (f.name.lower().startswith(("license","copying","notice")) or "/licenses/" in f.as_posix().lower()):
                p=Path(d.locate_file(f))
                if p.is_file():
                    dest=licenses/name/Path(*f.parts[1:])
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(p,dest)
    path=Path(sys.base_prefix)/"LICENSE.txt"
    if path.exists(): shutil.copyfile(path,licenses/"Python-LICENSE.txt")
    exe=Path(nsis).resolve()
    nsis_root=exe.parent if exe.parent.name.lower()!="bin" else exe.parent.parent
    if (nsis_root/"COPYING").is_file():
        shutil.copyfile(nsis_root/"COPYING",licenses/"NSIS-LICENSE.txt")
    (licenses/"build-dependencies.txt").write_text("\n".join(sorted(versions)),encoding="utf-8")
    out=ROOT/"artifacts"
    out.mkdir(exist_ok=True)
    files={p.relative_to(payload).as_posix():digest(p) for p in sorted(payload.rglob("*")) if p.is_file() and p.name!=MANIFEST}
    write_json(payload/MANIFEST,{"product":"AI Hub Windows","format":1,"version":__version__,"files":files})
    script=ROOT/".work"/"uninstall.nsh"
    targets=['Delete "$INSTDIR\\'+x.replace("/","\\")+'"' for x in files]
    dirs=sorted((p for p in payload.rglob("*") if p.is_dir()),key=lambda p:len(p.parts),reverse=True)
    targets+=['RMDir "$INSTDIR\\'+str(p.relative_to(payload))+'"' for p in dirs]
    script.write_text("\n".join(targets)+"\n",encoding="utf-8-sig")
    setup=out/f"AIHub-{__version__}-Windows-x64-Setup.exe"
    env["NSISDIR"]=str(nsis_root)
    subprocess.run([str(exe),"/V2","/INPUTCHARSET","UTF8",f"/DAPP_NAME={PRODUCT_NAME}",f"/DAPP_VERSION={__version__}",f"/DPAYLOAD={payload}",f"/DOUTPUT_EXE={setup}",
                    f"/DUNINSTALL_LIST={script}",str(ROOT/"packaging"/"setup.nsi")],env=env,check=True)
    (out/"SHA256SUMS.txt").write_text(digest(setup)+"  "+setup.name+"\n",encoding="ascii")
    print(json.dumps({"setup":str(setup),"sha256":digest(setup),"bytes":setup.stat().st_size,"files":len(files)}))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--nsis",default=ROOT/".work"/"nsis"/"Bin"/"makensis.exe")
    parser.add_argument("--skip-freeze",action="store_true")
    args=parser.parse_args()
    build(args.nsis,args.skip_freeze)
