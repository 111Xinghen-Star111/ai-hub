from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

root=Path(SPECPATH).parent
data=[(str(root/"aihub"/d),"aihub/"+d) for d in ("web","guide")]
data.extend((str(root/"aihub"/"knowledge_seed"/name),"aihub/knowledge_seed")
            for name in ("AIHUB-MIT.txt","published-manifest.sha256"))
data.append((str(root/"showcase"/"AIHub.html"),"aihub/web"))
data+=collect_data_files("webview",subdir="js")
data+=copy_metadata("mcp")+copy_metadata("pydantic")
a=Analysis([str(root/"launcher.py")],pathex=[str(root)],binaries=[],datas=data,
    hiddenimports=["pystray._win32","webview.platforms.winforms","webview.platforms.edgechromium","win32timezone","win32event",
                   "pypdfium2_raw","mcp.server.lowlevel","mcp.client.streamable_http"],
    excludes=["matplotlib","IPython","numpy","scipy","pytest","sphinx","PyQt5","PyQt6","PySide6",
              "webview.platforms.qt","webview.platforms.gtk","webview.platforms.cocoa"])
pyz=PYZ(a.pure)
console=EXE(pyz,a.scripts,[],exclude_binaries=True,name="AIHub",console=True,upx=False,icon=str(root/"packaging"/"AIHub.ico"))
gui=EXE(pyz,a.scripts,[],exclude_binaries=True,name="AIHubDesk",console=False,upx=False,icon=str(root/"packaging"/"AIHub.ico"))
bundle=COLLECT(console,gui,a.binaries,a.datas,strip=False,upx=False,name="AIHub")
