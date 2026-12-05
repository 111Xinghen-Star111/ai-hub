"""AI Hub GUI, local management service, stdio MCP and maintenance entry points."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from aihub import PRODUCT_NAME, __version__


def main():
    parser=argparse.ArgumentParser(prog="AIHub")
    parser.add_argument("--version",action="version",version=f"{PRODUCT_NAME} {__version__}")
    parser.add_argument("command",nargs="?",default="gui",choices=("gui","desktop-worker","serve","mcp","status","register",
        "backup","verify-backup","restore-backup","migrate","repair","init","package-verify","package-clean","open-project","import-resources"))
    parser.add_argument("--data",type=Path)
    parser.add_argument("--ready-file",type=Path,help="Private management address receipt for controlled automation")
    parser.add_argument("--environment",default="isolated")
    parser.add_argument("--id")
    parser.add_argument("--destination",type=Path)
    parser.add_argument("--target",type=Path)
    parser.add_argument("--project",type=Path)
    parser.add_argument("--source",type=Path)
    parser.add_argument("--allow-extra",action="store_true")
    parser.add_argument("--confirm",action="store_true")
    parser.add_argument("--ack-shared",action="store_true")
    parser.add_argument("--no-seed",action="store_true",help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.command.startswith("package-"):
        from aihub.deployment import verify, clean_previous
        if not args.destination: parser.error("missing installation directory")
        if args.command=="package-verify": verify(args.destination,args.allow_extra)
        elif args.target: clean_previous(args.destination,args.target)
        else: parser.error("missing replacement installation")
        return 0
    from aihub.desktop import select_root
    root=select_root(args.data,prompt=args.command=="gui")
    # Keep runtime caches and temp files on the selected data volume.
    if root.exists() and (root/".aihub-data").is_file():
        scratch=root/"cache"/"temp"
        scratch.mkdir(parents=True,exist_ok=True)
        os.environ["TEMP"]=os.environ["TMP"]=str(scratch)
        import tempfile
        tempfile.tempdir=str(scratch)
    if args.command=="gui":
        from aihub.desktop import supervise
        return supervise(root)
    if args.command=="desktop-worker":
        from aihub.desktop import desktop
        desktop(root)
        return 0
    if args.command=="mcp":
        from aihub.mcp_server import run
        asyncio.run(run(root,args.environment))
        return 0
    if args.command=="repair":
        if not args.id or not args.confirm: parser.error("repair requires --id and --confirm")
        from aihub.repair import repair
        print(json.dumps(repair(root,args.id),ensure_ascii=True))
        return 0
    from aihub.service import Hub, serve
    if args.command=="serve":
        with serve(root) as server:
            if args.ready_file:
                # The token is a local GUI capability; explicit automation receipts live in a private test directory.
                from aihub.core import atomic
                path=args.ready_file.absolute()
                if path.exists(): raise ValueError("ready-file already exists")
                atomic(path,json.dumps({"url":server.url,"token":server.token,"pid":os.getpid()}).encode())
            try:
                server.stop.wait()
            except KeyboardInterrupt:
                pass
            finally:
                if args.ready_file: args.ready_file.unlink(missing_ok=True)
        return 0
    hub=Hub(root)
    if args.command in ("status","init"): result=hub.dispatch("overview",{})
    elif args.command=="open-project":
        if not args.project: parser.error("open-project requires --project")
        result=hub.dispatch("preset.project_open",{"project":str(args.project.absolute())})
    elif args.command=="import-resources":
        if not args.source: parser.error("import-resources requires --source")
        stats=hub.dispatch("knowledge.import_local",{"path":str(args.source.absolute())})
        result={k:v for k,v in stats.items() if k!="items"}
    elif args.command=="register":
        result=hub.dispatch("integration.register",{"environment":args.environment,"authorized":args.confirm,"ack_shared":args.ack_shared})
    elif args.command=="migrate":
        if not args.destination: parser.error("migrate requires --destination")
        result=hub.dispatch("backup.migrate",{"destination":str(args.destination),"authorized":args.confirm})
    elif args.command=="backup": result=hub.dispatch("backup.create",{})
    elif args.command=="verify-backup": result=hub.dispatch("backup.inspect",{"id":args.id})
    else: result=hub.dispatch("backup.restore",{"id":args.id,"authorized":args.confirm})
    print(json.dumps(result,ensure_ascii=True))
    return 0


if __name__=="__main__":
    try:
        raise SystemExit(main() or 0)
    except Exception as error:
        from aihub.core import redact
        message=str(redact(str(error)))[:420]
        if sys.stderr:
            print(type(error).__name__+": "+message,file=sys.stderr)
        else:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,message,"AI Hub",0x10)
        raise SystemExit(1)
