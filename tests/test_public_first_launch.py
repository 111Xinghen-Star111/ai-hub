from aihub.desktop import locator_path, select_root
from aihub.service import Hub, serve


def test_public_data_location_is_per_user(tmp_path, monkeypatch):
    for variable in ("AIHUB_LOCATION", "AIHUB_DATA"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert locator_path() == tmp_path / "AIHub" / "location.json"
    assert select_root() == tmp_path / "AIHub" / "Data"


def test_default_launches_start_with_no_preloaded_library_or_source(tmp_path):
    root = tmp_path / "data"
    with serve(root) as server:
        hub = server.hub
        assert hub.dispatch("knowledge.resources", {})["total"] == 0
        assert hub.dispatch("knowledge.sources", {})["items"] == []
        presets = hub.dispatch("preset.list", {})["items"]
        assert presets
        assert all(not row[key] for row in presets for key in ("sources", "environment", "project", "changes"))
    reopened = Hub(root)
    assert reopened.dispatch("overview", {})["resources"] == 0
