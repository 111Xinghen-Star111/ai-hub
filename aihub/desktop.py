"""Native Windows WebView2 shell, tray, data selection and optional startup."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from . import PRODUCT_NAME
from .core import State, write_json
from .service import command_for, serve


def app_directory():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home()/"AppData"/"Local")
    return base / "AIHub"


def locator_path():
    value=os.environ.get("AIHUB_LOCATION")
    if value: return Path(value).absolute()
    return app_directory()/"location.json"


def select_root(explicit=None,prompt=False):
    if explicit: return Path(explicit).absolute()
    if os.getenv("AIHUB_DATA"): return Path(os.environ["AIHUB_DATA"]).absolute()
    loc=locator_path()
    if loc.exists():
        value=json.loads(loc.read_text("utf-8"))["data_dir"]
        return Path(value)
    initial=app_directory()/"Data"
    if not prompt: return initial
    import tkinter as tk
    from tkinter import filedialog,ttk
    root=tk.Tk()
    root.title(f"{PRODUCT_NAME} · 首次启动")
    root.resizable(False,False)
    frame=ttk.Frame(root,padding=22)
    frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="选择 AI Hub 数据目录",font=("Microsoft YaHei UI",15,"bold")).grid(row=0,column=0,columnspan=2,sticky="w")
    ttk.Label(frame,text="知识、能力预设和备份将保存在此处。可以选择空文件夹或已有的数据目录。").grid(row=1,column=0,columnspan=2,pady=12)
    path=tk.StringVar(value=str(initial))
    ttk.Entry(frame,textvariable=path,width=56).grid(row=2,column=0,sticky="we")
    def browse():
        chosen=filedialog.askdirectory(parent=root,initialdir=str(initial.parent))
        if chosen: path.set(chosen)
    ttk.Button(frame,text="浏览",command=browse).grid(row=2,column=1,padx=6)
    message=tk.StringVar()
    ttk.Label(frame,textvariable=message).grid(row=3,column=0,columnspan=2,sticky="w")
    answer=[]
    def accept():
        try:
            state=State(Path(path.get()))
            write_json(loc,{"data_dir":str(state.root)})
            answer.append(state.root)
            root.destroy()
        except Exception as exc: message.set(str(exc))
    ttk.Button(frame,text="打开工作台",command=accept).grid(row=4,column=1,pady=(16,0))
    root.mainloop()
    if not answer: raise SystemExit(0)
    return answer[0]


def gui_available(root):
    try:
        meta=json.loads((root/"cache"/"gui.json").read_text("utf-8"))
        proc=psutil.Process(meta["pid"])
        return abs(proc.create_time()-meta["created"])<0.01 and meta["visible"]
    except (OSError,ValueError,KeyError,psutil.Error):
        return False


def autostart(enable,root):
    import winreg
    line=subprocess.list2cmdline(command_for("gui",root))
    if getattr(sys,"frozen",False):
        line=subprocess.list2cmdline([str(Path(sys.executable).with_name("AIHubDesk.exe")),"gui","--data",str(root)])
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER,r"Software\Microsoft\Windows\CurrentVersion\Run") as reg:
        if enable: winreg.SetValueEx(reg,"AIHub",0,winreg.REG_SZ,line)
        else:
            try: winreg.DeleteValue(reg,"AIHub")
            except FileNotFoundError: pass


def desktop(root):
    import webview
    import pystray
    from PIL import Image,ImageDraw
    import win32event,win32api,winerror
    root=State(root).root
    key=hashlib.sha256(str(root).casefold().encode()).hexdigest()[:24]
    mutex=win32event.CreateMutex(None,False,"Local\\AIHubWindow"+key)
    already=win32api.GetLastError()==winerror.ERROR_ALREADY_EXISTS
    wake=win32event.CreateEvent(None,False,False,"Local\\AIHubShow"+key)
    if already:
        win32event.SetEvent(wake)
        return
    with serve(root) as server:
        hub=server.hub
        hub.on_migrate=lambda new:write_json(locator_path(),{"data_dir":str(new)})
        hub.on_autostart=lambda value:autostart(value,root)
        profile=root/"cache"/"webview"
        profile.mkdir(exist_ok=True)
        os.environ["WEBVIEW2_USER_DATA_FOLDER"]=str(profile)
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"]="--disable-background-networking --disable-component-update"
        window=webview.create_window(PRODUCT_NAME,server.url+"/#token="+server.token,
                                     width=1280,height=830,min_size=(640,480),text_select=True)
        def pick(kind):
            option=webview.FileDialog.FOLDER if kind=="folder" else webview.FileDialog.OPEN
            res=window.create_file_dialog(option,allow_multiple=False)
            return res[0] if res else None
        hub.native_picker=pick
        exiting=threading.Event()
        def mark(visible):
            write_json(root/"cache"/"gui.json",{"pid":os.getpid(),"created":psutil.Process().create_time(),"visible":visible})
        def show(*_):
            mark(True)
            window.show()
            window.restore()
        tray_ok=threading.Event()
        def close(*_):
            if not exiting.is_set() and tray_ok.is_set() and hub.state.settings()["keep_background"]:
                window.hide()
                mark(False)
                return False
            exiting.set()
            return True
        def quit_app(*_):
            exiting.set()
            window.destroy()
        icon=Image.new("RGBA",(64,64),(29,57,61,255))
        drawer=ImageDraw.Draw(icon)
        drawer.line([(13,48),(25,15),(38,48)],fill=(255,255,246),width=5)
        drawer.line([(19,36),(32,36)],fill=(255,255,246),width=4)
        drawer.line([(47,15),(47,48)],fill=(174,223,202),width=6)
        tray=pystray.Icon("AIHub",icon,"AI Hub",menu=pystray.Menu(
            pystray.MenuItem("打开 AI Hub",show,default=True),
            pystray.MenuItem("退出工作台",quit_app)))
        def tray_ready(instance):
            instance.visible=True
            tray_ok.set()
        def host():
            mark(True)
            threading.Thread(target=tray.run,kwargs={"setup":tray_ready},daemon=True).start()
            while not exiting.is_set():
                if win32event.WaitForSingleObject(wake,1000)==win32event.WAIT_OBJECT_0:
                    show()
        hub.on_alert=lambda item:tray.notify(item["type"],"AI Hub 检测异常") if tray_ok.is_set() else None
        window.events.closing+=close
        try:
            webview.start(host,gui="edgechromium",private_mode=False,storage_path=str(profile),debug=False)
        finally:
            exiting.set()
            mark(False)
            if tray_ok.is_set(): tray.stop()
            win32api.CloseHandle(wake)
            win32api.CloseHandle(mutex)


def supervise(root):
    """Restart a failed desktop a bounded number of times. Clean exits end the supervisor."""
    from webview.platforms.winforms import renderer
    if renderer != "edgechromium":
        raise RuntimeError("需要 Microsoft Edge WebView2 Runtime。安装运行时后再打开工作台。")
    settings=State(root).settings()
    cmd=command_for("desktop-worker",root)
    if getattr(sys,"frozen",False):
        cmd[0]=str(Path(sys.executable).with_name("AIHubDesk.exe"))
    for attempt in range(settings["recovery_limit"]+1):
        result=subprocess.run(cmd,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if result.returncode==0: return 0
        State(root).audit("desktop.crash","error","exit="+str(result.returncode))
        if attempt<settings["recovery_limit"]: time.sleep(1+attempt)
    return result.returncode
