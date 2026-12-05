import os
from pathlib import Path

import pytest

from aihub.service import Hub


def write_skill(root, name, content="正文内容"):
    path = root / name / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: Demo {name}\n---\n\n{content}\n", encoding="utf-8")
    return path


@pytest.fixture
def local_hub(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: profile))
    for name in ("XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR", "OPENCODE_CONFIG_DIR", "GEMINI_CLI_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CODEX_HOME", str(profile / ".codex"))
    return Hub(tmp_path / "data", seed=False), profile


def groups(hub):
    return {row["id"]: row for row in hub.dispatch("skills.discover_agents", {})["groups"]}


def test_agent_discovery_scopes_and_detail(local_hub, tmp_path):
    hub, profile = local_hub
    write_skill(profile / ".claude/skills", "personal")
    write_skill(profile / ".cursor/skills", "personal", "Cursor正文")
    write_skill(profile / ".dsh/skills", "harness")
    write_skill(profile / ".workbuddy/skills", "buddy")
    write_skill(profile / ".workbuddy/plugins/cache/source/nested/1.0.0/skills", "buddy-plugin")
    root_plugin = profile / ".workbuddy/plugins/cache/source/standalone/root-skill"
    write_skill(root_plugin.parent, root_plugin.name)
    write_skill(profile / ".gemini/antigravity/builtin/skills", "agy-builtin")
    write_skill(profile / ".gemini/config/plugins/extra/skills", "agy-plugin")
    write_skill(profile / ".agents/skills", "global-shared")
    write_skill(profile / ".codex/skills", "codex-entry")
    project = tmp_path / "registered-project"
    write_skill(project / ".github/skills", "project-gh")
    (project / ".git").mkdir()
    write_skill(project / ".agents/skills", "project-shared")
    write_skill(tmp_path / "unregistered" / ".qwen/skills", "out-of-scope")
    hub.dispatch("adapter.environment.add", {"home": str(profile / ".codex"), "project": str(project), "authorized": True})
    before = groups(hub)
    assert {x["name"] for x in before["claude-code"]["items"]} == {"personal"}
    assert {x["name"] for x in before["cursor"]["items"]} == {"personal"}
    assert {x["name"] for x in before["codex"]["items"]} == {"codex-entry"}
    assert {x["name"] for x in before["shared"]["items"]} == {"global-shared", "project-shared"}
    assert before["github-copilot"]["items"][0]["locations"][0]["scope"] == "project"
    assert before["deepseek-harness"]["items"][0]["name"] == "harness"
    assert {x["name"] for x in before["workbuddy"]["items"]} == {"buddy", "buddy-plugin", "root-skill"}
    assert {x["name"] for x in before["antigravity"]["items"]} == {"agy-builtin", "agy-plugin"}
    assert {x["locations"][0]["scope"] for x in before["antigravity"]["items"]} == {"plugin"}
    assert "gemini-cli" not in before
    assert "qwen-code" not in before
    cursor = before["cursor"]["items"][0]
    assert "content" not in cursor
    detail = hub.dispatch("skills.agent_detail", {"agent": "cursor", "id": cursor["id"]})
    assert "Cursor正文" in detail["content"]
    with pytest.raises(ValueError):
        hub.dispatch("skills.agent_detail", {"agent": "claude-code", "id": cursor["id"]})
    write_skill(profile / ".qwen/skills", "after-refresh")
    assert groups(hub)["qwen-code"]["items"][0]["name"] == "after-refresh"
    assert hub.dispatch("knowledge.resources", {})["total"] == 0


def test_agent_links_only_from_known_skill_roots(local_hub, tmp_path):
    hub, profile = local_hub
    shared = write_skill(profile / ".agents/skills", "linked")
    outside = write_skill(tmp_path / "untrusted", "unknown")
    cursor = profile / ".cursor/skills"
    cursor.mkdir(parents=True)
    try:
        os.symlink(shared.parent, cursor / "linked", target_is_directory=True)
        os.symlink(outside.parent, cursor / "untrusted", target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation is unavailable to this Windows process")
    result = groups(hub)
    assert [row["name"] for row in result["cursor"]["items"]] == ["linked"]
    assert result["cursor"]["items"][0]["id"] == result["shared"]["items"][0]["id"]


def test_skill_purpose_matches_current_content_and_existing_translation(local_hub):
    hub, profile = local_hub
    path = write_skill(profile / ".codex/skills", "preview-example", "Instructions for the original.")
    original, _ = hub.knowledge.save("preview-fixture", {"type": "skill", "title": "Example Skill"}, path.read_bytes())
    translated = {"type": "document", "title": "Example Skill 中文译文", "source": "skill-translation",
                  "description": "核对项目交付前的工作。", "tags": ["original:" + original["id"]],
                  "upstream_version": original["sha256"]}
    hub.knowledge.save("preview-fixture-zh", translated, "中文正文".encode())

    skill = groups(hub)["codex"]["items"][0]
    assert skill["description"] == "Demo preview-example"
    assert skill["description_zh"] == "核对项目交付前的工作。"
    detail = hub.dispatch("skills.agent_detail", {"agent": "codex", "id": skill["id"]})
    assert detail["description_zh"] == skill["description_zh"]
    configuration = hub.dispatch("skills.list", {"environment": "user", "skill_purpose": True})
    assert configuration["items"][0]["description_zh"] == skill["description_zh"]
    library = hub.dispatch("knowledge.resources", {"type": "skill", "skill_purpose": True})
    assert library["items"][0]["description_zh"] == skill["description_zh"]

    write_skill(profile / ".codex/skills", "preview-example", "Different local instructions.")
    assert not groups(hub)["codex"]["items"][0].get("description_zh")
    hub.knowledge.save("preview-fixture", {"type": "skill", "title": "Example Skill"}, path.read_bytes())
    library = hub.dispatch("knowledge.resources", {"type": "skill", "skill_purpose": True})
    assert not library["items"][0].get("description_zh")

