import os
import subprocess
import sys
from pathlib import Path

from aihub.core import State
from aihub.backup import Backups


def test_next_launch_recovers_interrupted_multi_file_restore(tmp_path):
    root=tmp_path/"data"
    state=State(root)
    state.save_settings({"theme":"light"})
    key=Backups(state).create()["id"]
    state.save_settings({"theme":"dark"})
    program = """
import os,sys
from pathlib import Path
from aihub.core import State
from aihub.backup import Backups
root=Path(sys.argv[1])
state=State(root)
original=os.replace
def lose_process(src,dst):
    original(src,dst)
    if Path(dst)==state.db_path and Path(src).name=='hub.sqlite3': os._exit(77)
os.replace=lose_process
Backups(state).restore(sys.argv[2],True)
"""
    p=subprocess.run([sys.executable,"-B","-c",program,str(root),key],timeout=25)
    assert p.returncode==77
    assert State(root).settings()["theme"]=="dark"
    assert not (root/".aihub-restore.json").exists()
