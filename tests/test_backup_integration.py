import json
import zipfile
from pathlib import Path
from aihub.service import Hub


def test_full_delta_restore_and_migration_include_knowledge_presets_and_skill_versions(tmp_path):
    source=tmp_path/"source"
    h=Hub(source,seed=False)
    first=h.dispatch("knowledge.add_text",{"title":"记录","content":"甲乙组件 offline alpha","tags":["manual"]})
    revision=h.dispatch("preset.save",{"name":"迁移专用","budget":850})
    skill=tmp_path/"scope-note"/"SKILL.md"
    skill.parent.mkdir()
    skill.write_text("---\nname: scope-note\ndescription: local archive example\n---\nRead the stored note.",encoding="utf-8")
    h.dispatch("skills.install",{"source":str(skill),"environment":"isolated","authorized":True})
    # This represents credential material in a client-owned file. Hub must not copy it.
    protected=source/"adapters/codex/home"/"auth.json"
    protected.write_text('{"token":"credential-not-for-export"}')
    h.dispatch("settings.save",{"mcp_requests":True,"authorized":True})
    one=h.dispatch("backup.create",{"mode":"full"})
    h.dispatch("knowledge.add_text",{"id":first["id"],"title":"记录","content":"第二版 beta"})
    two=h.dispatch("backup.create",{"mode":"incremental"})
    assert two["parent"]==one["id"]
    for record in (one,two):
        archive=source/"backups"/(record["id"]+".zip")
        with zipfile.ZipFile(archive) as z:
            assert not any("auth.json" in n or "/adapters/codex/home/" in n for n in z.namelist())
            assert all(b"credential-not-for-export" not in z.read(n) for n in z.namelist())
    result=h.dispatch("backup.restore",{"id":one["id"],"authorized":True})
    assert result["recovery_backup"] and h.dispatch("knowledge.read",{"id":first["id"]})["content"]=="甲乙组件 offline alpha"
    assert not h.dispatch("settings.get",{})["mcp_requests"]
    h.dispatch("backup.restore",{"id":two["id"],"authorized":True})
    destination=tmp_path/"other"
    h.dispatch("backup.migrate",{"destination":str(destination),"authorized":True})
    moved=Hub(destination,seed=False)
    assert moved.dispatch("knowledge.read",{"id":first["id"]})["content"]=="第二版 beta"
    assert moved.dispatch("preset.get",{"id":revision["id"]})["budget"]==850
    assert moved.dispatch("knowledge.verify",{})["ok"]
    assert list((destination/"skills/adapter-versions").glob("*/SKILL.md"))
    assert not (destination/"adapters/codex/home/auth.json").exists()
    assert protected.read_text()=='{"token":"credential-not-for-export"}'
