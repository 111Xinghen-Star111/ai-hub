"""Wait for native directory change events, then re-read the selected Codex configuration."""
import time
from pathlib import Path

import win32con
import win32event
import win32file

from .core import bounds, data_gate


def config_change(adapter,args):
    base={"environment":args.get("environment")}
    previous=args.get("hash")
    def read_status():
        # A replacement may hold an exclusive Windows file handle. Protect each
        # read with the writer's gate, then release it before waiting for events.
        with data_gate(adapter.data):
            return adapter.dispatch("adapter.sync",base)

    status=read_status()
    if not previous or status["hash"]!=previous:
        return {**status,"changed":bool(previous)}
    ends=time.monotonic()+bounds(args.get("seconds",12),1,20)
    folders=set()
    for layer in status["layers"]:
        p=Path(layer["path"]).parent
        while not p.is_dir() and p!=p.parent: p=p.parent
        if p.is_dir(): folders.add(p)
    handles=[]
    try:
        for folder in sorted(folders)[:48]:
            handles.append(win32file.FindFirstChangeNotification(str(folder),False,
                        win32con.FILE_NOTIFY_CHANGE_FILE_NAME|win32con.FILE_NOTIFY_CHANGE_LAST_WRITE|
                        win32con.FILE_NOTIFY_CHANGE_DIR_NAME))
        while handles and time.monotonic()<ends:
            # Catch edits between the first read and installing the native subscriptions.
            status=read_status()
            if status["hash"]!=previous: break
            ms=max(1,int((ends-time.monotonic())*1000))
            result=win32event.WaitForMultipleObjects(handles,False,ms)
            if result==win32event.WAIT_TIMEOUT: break
            index=result-win32event.WAIT_OBJECT_0
            if not 0<=index<len(handles): break
            win32file.FindNextChangeNotification(handles[index])
    finally:
        for handle in handles: win32file.FindCloseChangeNotification(handle)
    status=read_status()
    return {**status,"changed":status["hash"]!=previous}
