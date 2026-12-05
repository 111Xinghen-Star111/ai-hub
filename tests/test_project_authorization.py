import json
from pathlib import Path
import pytest
from aihub.service import Hub


def test_project_preapproval_pins_environment_revision_and_diff(tmp_path):
    hub=Hub(tmp_path/"data",seed=False)
    project=tmp_path/"test-project"
    project.mkdir()
    (project/".git").mkdir()
    (project/".codex").mkdir()
    home=tmp_path/"profile"
    home.mkdir()
    (home/"config.toml").write_text("[projects."+json.dumps(str(project))+']\ntrust_level="trusted"\n')
    local=project/".codex"/"config.toml"
    local.write_text('[mcp_servers.fixture]\ncommand="python"\nenabled=true\n')
    info=hub.dispatch("adapter.environment.add",{"home":str(home),"project":str(project),"label":"controlled"})
    env=info["id"]
    p=hub.dispatch("preset.save",{"name":"Project","environment":env,"project":str(project),"scope":"project",
        "changes":[{"kind":"mcp","id":"fixture","enabled":False}]})
    assert not hub.dispatch("preset.project_open",{"project":str(project)}).get("applied")
    plan=hub.dispatch("preset.plan",{"id":p["id"],"environment":env,"project":str(project)})
    with pytest.raises(PermissionError):
        hub.dispatch("preset.authorize_project",{"plan_id":plan["id"]})
    hub.dispatch("preset.authorize_project",{"plan_id":plan["id"],"authorized":True,"ack_shared":True})
    result=hub.dispatch("preset.project_open",{"project":str(project)})
    assert result["applied"] and "enabled=false" in local.read_text().replace(" ","")
    hub.dispatch("preset.restore",{"environment":env,"authorized":True,"ack_shared":True})
    local.write_text(local.read_text()+"\n# editor made a new legitimate edit\n")
    blocked=hub.dispatch("preset.project_open",{"project":str(project)})
    assert not blocked["applied"] and "editor made" in local.read_text()


def test_restore_preset_revision_appends_version_and_preserves_previous(tmp_path):
    hub=Hub(tmp_path/"data",seed=False)
    p=hub.dispatch("preset.save",{"name":"Archive","top_k":3})
    hub.dispatch("preset.save",{"id":p["id"],"name":"Current","top_k":9})
    v=hub.dispatch("preset.restore_revision",{"id":p["id"],"version":1,"authorized":True})
    assert (v["name"],v["top_k"],v["version"])==("Archive",3,3)


def test_custom_preset_copy_export_delete_and_reopen(tmp_path):
    root = tmp_path / "data"
    hub = Hub(root, seed=False)
    original = hub.dispatch("preset.save", {"name": "工程复核", "top_k": 2})
    duplicate = hub.dispatch("preset.copy", {"id": original["id"], "name": "归档副本"})
    assert duplicate["id"] != original["id"]
    exported = hub.dispatch("preset.export", {"id": duplicate["id"]})
    archive = json.loads(Path(exported["path"]).read_text("utf-8"))
    assert (archive["name"], archive["top_k"]) == ("归档副本", 2)
    result = hub.dispatch("preset.delete", {"id": duplicate["id"], "authorized": True})
    assert result["deleted"]
    reopened = Hub(root, seed=False)
    ids = {row["id"] for row in reopened.dispatch("preset.list", {})["items"]}
    assert original["id"] in ids and duplicate["id"] not in ids
