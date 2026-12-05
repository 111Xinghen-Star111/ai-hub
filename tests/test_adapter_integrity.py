import os
import sys
from pathlib import Path

import pytest

from aihub import adapter_store
from aihub.adapters import AdapterError, CodexAdapter
from aihub.adapter_store import replace_config


def test_first_config_no_clobber_if_external_creator_wins(tmp_path,monkeypatch):
    target=tmp_path/"config.toml"
    publish=os.rename if os.name=="nt" else os.link
    def external_first(src,dst):
        Path(dst).write_bytes(b"# external writer\n")
        return publish(src,dst)
    monkeypatch.setattr(adapter_store.os,"rename" if os.name=="nt" else "link",external_first)
    with pytest.raises(AdapterError) as caught:
        replace_config(target,b"",b"# app writer\n")
    assert caught.value.code=="config_conflict"
    assert target.read_bytes()==b"# external writer\n"
    assert list(tmp_path.iterdir())==[target]


def test_frozen_desktop_pins_its_sibling_stdio_binary(tmp_path,monkeypatch):
    hub=CodexAdapter(tmp_path/"data")
    desk=tmp_path/"installation"/"AIHubDesk.exe"
    desk.parent.mkdir()
    desk.touch()
    cli=desk.with_name("AIHub.exe")
    cli.touch()
    monkeypatch.setattr(sys,"executable",str(desk))
    monkeypatch.setattr(sys,"frozen",True,raising=False)
    with pytest.raises(AdapterError) as caught:
        hub.dispatch("adapter.bootstrap",{"authorized":True,"command":str(tmp_path/"AIHub.exe")})
    assert caught.value.code=="untrusted_registration"
    hub.dispatch("adapter.bootstrap",{"authorized":True,"command":str(cli)})
    import tomllib
    saved=tomllib.loads((hub.root/"home"/"config.toml").read_text(encoding="utf-8"))
    assert saved["mcp_servers"]["aihub"]=={"command":str(cli),"args":["mcp","--data",str(hub.data)],"enabled":True}


def test_restore_refuses_external_change_and_recovers_checkpoint(tmp_path):
    hub=CodexAdapter(tmp_path/"data")
    path=hub.root/"home"/"config.toml"
    path.write_text('[mcp_servers.one]\ncommand="unused"\n')
    cp=hub.dispatch("adapter.snapshot",{"authorized":True})
    plan=hub.dispatch("adapter.plan",{"changes":[{"kind":"mcp","id":"one","enabled":False}]})
    result=hub.dispatch("adapter.commit",{"authorized":True,"plan_id":plan["id"],"ack_shared":True})
    assert hub.dispatch("adapter.restore",{"snapshot_id":cp["id"],"authorized":True,"ack_shared":True})["status"]=="pending_reload"
    path.write_text(path.read_text()+"\n# independent\n")
    with pytest.raises(AdapterError) as err:
        hub.dispatch("adapter.restore",{"snapshot_id":result["snapshot_id"],"authorized":True,"ack_shared":True})
    assert err.value.code=="config_conflict" and "# independent" in path.read_text()


def test_actual_mcp_registration_filters_sync_and_redacted_export(tmp_path):
    hub=CodexAdapter(tmp_path/"data")
    a=hub.dispatch
    a("adapter.sync",{})
    saved=a("mcp.save",{"id":"demo","config":{"command":sys.executable,"args":["-B","nonsecret-opaque-position"],"env_vars":["DEMO_VAR"]},"authorized":True})
    assert saved["status"]=="pending_reload"
    assert a("adapter.sync",{})["origin"]=="aihub"
    a("mcp.permissions",{"id":"demo","enabled_tools":["ping"],"authorized":True})
    template=a("mcp.export",{"id":"demo"})
    assert template["requires_input"] and template["config"]["args"]==["-B","[已隐藏]"]
    config=hub.root/"home"/"config.toml"
    config.write_text(config.read_text()+"\n# user's edit\n")
    assert a("adapter.sync",{})["origin"]=="external"
    assert a("mcp.get",{"id":"demo"})["config"]["enabled_tools"]==["ping"]
    deleted=a("mcp.remove",{"id":"demo","authorized":True})
    assert not a("mcp.list",{})["items"]
    a("adapter.restore",{"snapshot_id":deleted["snapshot_id"],"authorized":True,"ack_shared":True})
    assert a("mcp.list",{})["items"][0]["managed"] is True


def test_retry_after_power_loss_between_config_and_receipt(tmp_path,monkeypatch):
    from aihub import adapters
    hub=CodexAdapter(tmp_path/"data")
    cfg=hub.root/"home"/"config.toml"
    cfg.write_text('[mcp_servers.demo]\ncommand="python"\n')
    plan=hub.dispatch("adapter.plan",{"changes":[{"kind":"mcp","id":"demo","enabled":False}]})
    apply=adapters.replace_config
    class PowerLoss(BaseException): pass
    def crash_after_replace(*args):
        apply(*args)
        raise PowerLoss
    monkeypatch.setattr(adapters,"replace_config",crash_after_replace)
    params={"plan_id":plan["id"],"ack_shared":True,"authorized":True}
    with pytest.raises(PowerLoss):
        hub.dispatch("adapter.commit",params)
    monkeypatch.setattr(adapters,"replace_config",apply)
    restarted=CodexAdapter(hub.data)
    result=restarted.dispatch("adapter.commit",params)
    assert result["status"]=="pending_reload" and restarted.dispatch("mcp.get",{"id":"demo"})["enabled"] is False
    restarted.dispatch("adapter.restore",{"snapshot_id":result["snapshot_id"],"authorized":True,"ack_shared":True})
    assert restarted.dispatch("mcp.get",{"id":"demo"})["enabled"] is True


def test_client_discovery_when_codex_is_missing(tmp_path,monkeypatch):
    hub=CodexAdapter(tmp_path/"data")
    monkeypatch.setenv("PATH",str(tmp_path/"no-executable"))
    result=hub.dispatch("adapter.capabilities",{})
    assert not result["installed"] and result["state"]=="not_installed"
    assert hub.dispatch("adapter.capabilities",{"client":"claude"})["state"]=="unsupported"


@pytest.mark.skipif(os.name!="nt",reason="Windows subprocess fixture")
def test_incompatible_client_without_protocol_is_identified(tmp_path,monkeypatch):
    from aihub import adapters
    hub=CodexAdapter(tmp_path/"data")
    fake=tmp_path/"old-client.cmd"
    fake.write_text('@echo off\nif "%1"=="--version" (echo codex-cli 0.0.0-test & exit /b 0)\nexit /b 2\n',encoding="ascii")
    monkeypatch.setattr(adapters.shutil,"which",lambda _:str(fake))
    result=hub.dispatch("adapter.capabilities",{})
    assert result["installed"] and result["compatible"] is False
    assert result["state"]=="incompatible_protocol" and result["capabilities"]["tool_filters"] is not True


def test_atomic_tool_permissions_with_switch_and_restore(tmp_path,monkeypatch):
    hub=CodexAdapter(tmp_path/"data")
    monkeypatch.setattr(hub,"capabilities",lambda _: {"compatible":True})
    a=hub.dispatch
    a("mcp.save",{"id":"reviewed","config":{"command":sys.executable},"authorized":True})
    scope=[{"kind":"mcp","id":"reviewed"}]
    with pytest.raises(AdapterError):
        a("adapter.plan",{"permissions":{"reviewed":{"enabled_tools":["ping"]}}})
    p=a("adapter.plan",{"managed_scope":scope,"changes":[dict(scope[0],enabled=False)],
                        "permissions":{"reviewed":{"enabled_tools":["ping"],"disabled_tools":["reload"]}}})
    assert {i["field"] for i in p["changes"]}=={"enabled","enabled_tools","disabled_tools"}
    s=a("adapter.commit",{"plan_id":p["id"],"authorized":True,"ack_shared":True})
    row=a("mcp.get",{"id":"reviewed"})
    assert not row["enabled"] and row["config"]["enabled_tools"]==["ping"]
    a("adapter.restore",{"snapshot_id":s["snapshot_id"],"authorized":True,"ack_shared":True})
    row=a("mcp.get",{"id":"reviewed"})
    assert row["enabled"] and "enabled_tools" not in row["config"] and "disabled_tools" not in row["config"]


def test_portable_recovery_explicit_install_and_switch(tmp_path):
    import shutil
    hub=CodexAdapter(tmp_path/"first")
    a=hub.dispatch
    src=tmp_path/"source"/"portable"
    src.mkdir(parents=True)
    (src/"SKILL.md").write_text("---\nname: portable\ndescription: Portable check.\n---\n")
    entry=a("skills.install",{"source":str(src),"authorized":True})
    a("skills.favorite",{"id":entry["id"],"favorite":True})
    plan=a("adapter.plan",{"changes":[{"kind":"skill","id":entry["id"],"enabled":False}]})
    a("adapter.commit",{"plan_id":plan["id"],"authorized":True,"ack_shared":True})
    backup=a("adapter.export_managed",{})
    assert str(tmp_path) not in str(backup)
    dest=CodexAdapter(tmp_path/"second")
    shutil.copytree(hub.data/"skills",dest.data/"skills")
    dest.dispatch("adapter.import_managed",{"authorized":True,"payload":backup})
    assert dest.dispatch("skills.list",{})["total"]==0
    catalog=dest.dispatch("adapter.recovery_catalog",{})
    assert catalog["skills"][0]["available"] and catalog["favorites"]==["portable"]
    assert dest.dispatch("adapter.recovery_plan",{})["unresolved"]
    new=dest.dispatch("skills.install",{"source":catalog["skills"][0]["source"],"authorized":True})
    p=dest.dispatch("adapter.recovery_plan",{})
    assert len(p["changes"])==1 and not p["unresolved"]
    dest.dispatch("adapter.commit",{"plan_id":p["id"],"authorized":True,"ack_shared":True})
    assert not dest.dispatch("skills.get",{"id":new["id"]})["enabled"]
