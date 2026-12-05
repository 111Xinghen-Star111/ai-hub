import concurrent.futures
import json
import subprocess
import sys
import time
import tomllib

from aihub.service import Hub


def test_two_processes_commit_only_one_of_two_stale_plans(tmp_path):
    root=tmp_path/"data"
    hub=Hub(root,seed=False)
    path=root/"adapters/codex/home/config.toml"
    path.write_text('[mcp_servers.alpha]\ncommand="python"\nenabled=true\n[mcp_servers.beta]\ncommand="python"\nenabled=true\n')
    plans=[]
    for name in ("alpha","beta"):
        p=hub.dispatch("preset.save",{"name":name,"changes":[{"kind":"mcp","id":name,"enabled":False}]})
        plans.append(hub.dispatch("preset.plan",{"id":p["id"]})["id"])
    start=tmp_path/"start"
    prog="""
import sys,time
from pathlib import Path
from aihub.service import Hub
h=Hub(Path(sys.argv[1]),seed=False)
Path(sys.argv[4]).touch()
while not Path(sys.argv[3]).exists(): time.sleep(.02)
try: h.dispatch('preset.apply',{'plan_id':sys.argv[2],'authorized':True,'ack_shared':True})
except ValueError as e: print(getattr(e,'code',type(e).__name__))
else: print('applied')
"""
    with concurrent.futures.ThreadPoolExecutor() as e:
        tasks=[e.submit(subprocess.run,[sys.executable,"-B","-c",prog,str(root),plan,str(start),str(tmp_path/plan)],capture_output=True,text=True,timeout=120) for plan in plans]
        markers=[tmp_path/plan for plan in plans]
        deadline=time.monotonic()+90
        while not all(marker.exists() for marker in markers) and time.monotonic()<deadline:
            time.sleep(.02)
        ready=all(marker.exists() for marker in markers)
        start.touch()
        assert ready,"Both workers must be ready before releasing the start gate"
        results=[task.result() for task in tasks]
    assert all(result.returncode==0 for result in results),[result.stderr for result in results]
    output=sorted(result.stdout.strip() for result in results)
    assert output==["applied","config_conflict"]
    assert sum(not row["enabled"] for row in tomllib.loads(path.read_text())["mcp_servers"].values())==1


def test_missing_required_software_blocks_preset_without_creating_snapshot(tmp_path):
    h=Hub(tmp_path/"data",seed=False)
    p=h.dispatch("preset.save",{"name":"Requires missing CAD binary","requirements":["aihub_absent_fixture_59713.exe"]})
    plan=h.dispatch("preset.plan",{"id":p["id"]})
    assert plan["blocked"] and plan["missing"]==["aihub_absent_fixture_59713.exe"]
    assert not h.dispatch("adapter.snapshots",{})["items"]
