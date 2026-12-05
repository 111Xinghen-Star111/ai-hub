import json
import sqlite3
import zipfile

import pytest


def test_data_root_restart_and_log_redaction(tmp_path):
    from aihub.core import State
    root = tmp_path / "独立数据"
    state = State(root)
    assert state.settings()["language"] == "zh"
    state.save_settings({"theme": "dark"})
    state.audit("health.check", "error", "token=private-example-test-string")
    assert State(root).settings()["theme"] == "dark"
    assert "private-example-test-string" not in json.dumps(state.logs({}))
    with pytest.raises(ValueError):
        state.save_settings({"data_dir": ".."})
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    (unrelated / "memo").write_text("keep")
    with pytest.raises(ValueError):
        State(unrelated)
    assert (unrelated / "memo").read_text() == "keep"


def test_backup_chain_restores_database_and_survives_move(tmp_path):
    from aihub.core import State
    from aihub.backup import Backups
    state = State(tmp_path / "source")
    state.save_settings({"language": "en"})
    service = Backups(state)
    first = service.create("full")
    state.save_settings({"theme": "dark"})
    second = service.create("incremental")
    assert second["parent"] == first["id"]
    state.save_settings({"theme": "light"})
    with pytest.raises(PermissionError):
        service.restore(second["id"], False)
    service.restore(second["id"], True)
    assert state.settings()["theme"] == "dark"
    target = tmp_path / "relocated"
    service.migrate(target, True)
    assert State(target).settings()["language"] == "en"
    assert State(target).settings()["data_dir"] == str(target.resolve())


def test_backup_rejects_corruption_and_keeps_live_database(tmp_path):
    from aihub.core import State
    from aihub.backup import Backups
    state = State(tmp_path / "data")
    service = Backups(state)
    row = service.create("full")
    path = state.root / "backups" / (row["id"] + ".zip")
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("../foreign.txt", "denied")
    with pytest.raises(ValueError):
        service.restore(row["id"], True)
    assert state.settings()["language"] == "zh"


def test_preset_inheritance_history_and_cycles(tmp_path):
    from aihub.core import State
    from aihub.presets import Presets
    store = Presets(State(tmp_path / "data"), None)
    p = store.dispatch("save", {"name": "图纸", "top_k": 2, "changes": [{"kind":"skill","id":"CAD","enabled":True}]})
    child = store.dispatch("save", {"name":"工艺", "parent":p["id"]})
    assert store.resolved(child["id"])["changes"] == p["changes"]
    with pytest.raises(ValueError):
        store.dispatch("save", {"id":p["id"],"parent":child["id"]})
    with pytest.raises(ValueError):
        store.dispatch("delete", {"id":p["id"],"authorized":True})
    store.dispatch("save", {"id":child["id"], "name":"工程图"})
    assert len(store.dispatch("history", {"id":child["id"]})["items"]) == 2
    rec = store.dispatch("recommend", {"query":"机械 SolidWorks 工程图"})
    assert rec["items"][0]["id"] == "mechanical"
