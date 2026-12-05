import json
import tomllib
import pytest
from aihub.service import Hub
from aihub.mcp_server import execute


def test_preset_uses_authorized_incremental_rules_reloads_and_preserves_external_changes(tmp_path):
    h=Hub(tmp_path/"data")
    target=h.root/"adapters/codex/home/config.toml"
    target.write_text('[unrelated]\nvalue="saved"\n[mcp_servers.sample]\ncommand="python"\nenabled=true\n')
    item=h.dispatch("preset.save",{"name":"Temporary","changes":[{"kind":"mcp","id":"sample","enabled":False}]})
    plan=h.dispatch("preset.plan",{"id":item["id"],"temporary":True})
    assert plan["changes"]
    result=h.dispatch("preset.apply",{"plan_id":plan["id"],"authorized":True,"ack_shared":True})
    assert result["temporary"] and result["status"]=="pending_reload"
    assert not tomllib.loads(target.read_text())["mcp_servers"]["sample"]["enabled"]
    before_external=target.read_bytes()
    target.write_text(target.read_text().replace('saved','new external value'))
    with pytest.raises(ValueError):
        h.dispatch("preset.restore",{"authorized":True,"ack_shared":True})
    assert tomllib.loads(target.read_text())["unrelated"]["value"]=="new external value"
    target.write_bytes(before_external)  # The test's external editor undoes its own change.
    h.dispatch("preset.restore",{"authorized":True,"ack_shared":True})
    restored=tomllib.loads(target.read_text())
    assert restored["mcp_servers"]["sample"]["enabled"] and restored["unrelated"]["value"]=="saved"
    assert h.dispatch("preset.current",{})["id"] is None


def test_lean_whitelist_only_changes_authorized_items_and_bounds_mcp_output(tmp_path):
    h=Hub(tmp_path/"data")
    target=h.root/"adapters/codex/home/config.toml"
    target.write_text('[mcp_servers.one]\ncommand="python"\n[mcp_servers.two]\ncommand="python"\n')
    plan=h.dispatch("preset.plan",{"id":"lean","managed_scope":[{"kind":"mcp","id":"one"}]})
    h.dispatch("preset.apply",{"plan_id":plan["id"],"authorized":True,"ack_shared":True})
    cfg=tomllib.loads(target.read_text())["mcp_servers"]
    assert cfg["one"]["enabled"] is False and cfg["two"].get("enabled",True)
    ids = {h.dispatch("knowledge.add_text", {
        "title": f"Fixture {i}", "content": f"Fixture {i}. " + "counter " * 65,
    })["id"] for i in range(1, 4)}
    result = execute(h, "search_knowledge", {"query": "counter", "limit": 40, "budget": 16000})
    page = json.loads(result)
    assert page["total"] == 3 and page["limit"] == 2
    assert len(result) <= 800 and 0 < len(page["items"]) <= 2
    assert {item["id"] for item in page["items"]} <= ids
    h.dispatch("preset.restore",{"authorized":True,"ack_shared":True})
