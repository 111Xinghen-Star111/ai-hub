import json
from pathlib import Path

import pytest

from aihub import knowledge_sources as sources
from aihub.knowledge import Knowledge


REVISION = "a" * 40
MIT_NOTICE = Path(__file__).parents[1] / "aihub" / "knowledge_seed" / "AIHUB-MIT.txt"


@pytest.fixture
def github(tmp_path, monkeypatch):
    knowledge = Knowledge(tmp_path)
    files = {
        "skills/report/SKILL.md": b"---\nname: report\ndescription: Brand reporting\n---\n",
        ".mcp.json": b'{"mcpServers":{"instance":{"command":"node"}}}',
        "registry.json": b'{"items":[{"name":"tile","type":"registry:component"}]}',
        "README.md": b"# Library\n\nReference text.",
    }
    info = {"default_branch": "main", "description": "Reusable resources", "topics": [], "license": None}
    requests = []

    def fetch(url, headers=None, **kwargs):
        requests.append(url)
        if url == "https://api.github.com/repos/old/toolkit":
            return 301, {"location": info.get("redirect", "https://api.github.com/repositories/123")}, b""
        if url.endswith("/robots.txt"):
            return 200, {}, b"User-agent: *\nAllow: /\n"
        base = "https://api.github.com/repos/example/toolkit"
        if url in {base, "https://api.github.com/repositories/123"}:
            return info.get("status", 200), info.get("headers", {}), json.dumps({**info, "full_name": "example/toolkit"}).encode()
        if url == base + "/commits/main":
            return 200, {}, json.dumps({"sha": REVISION}).encode()
        if url == base + f"/git/trees/{REVISION}?recursive=1":
            return 200, {}, json.dumps({"tree": [
                {"path": path, "type": "blob", "mode": "100644"} for path in files
            ]}).encode()
        raw = f"https://raw.githubusercontent.com/example/toolkit/{REVISION}/"
        if url.startswith(raw):
            value = files.get(url[len(raw):])
            return (200, {}, value) if value is not None else (404, {}, b"")
        raise AssertionError(url)

    monkeypatch.setattr(sources, "_fetch", fetch)
    return knowledge, files, info, requests


def test_repository_scan_and_selected_categories(github):
    knowledge, _, _, requests = github
    check = knowledge.dispatch("repository_scan", {"url": "github.com/example/toolkit.git"})
    assert check["url"] == "https://github.com/example/toolkit"
    assert set(check["detected"]) == {"skill", "mcp", "component"}
    assert knowledge.resources({})["total"] == 0
    args = {"url": check["url"], "revision": check["revision"], "types": ["mcp", "component"]}
    with pytest.raises(ValueError, match="版本"):
        knowledge.dispatch("repository_import", {**args, "revision": "b" * 40})
    first = knowledge.dispatch("repository_import", args)
    second = knowledge.dispatch("repository_import", args)
    assert {item["type"] for item in first["items"]} == {"mcp", "component"}
    assert [item["id"] for item in first["items"]] == [item["id"] for item in second["items"]]
    assert knowledge.resources({"source": "github-repository"})["total"] == 2
    assert all("/README.md" not in url for url in requests)


def test_ordinary_app_or_examples_do_not_trigger_categories(github):
    knowledge, files, info, _ = github
    files.clear()
    files.update({"src/components/Button.tsx": b"export function Button() {}",
                  "tests/fixtures/SKILL.md": b"example",
                  "package.json": b'{"devDependencies":{"@modelcontextprotocol/sdk":"1"}}'})
    info["description"] = "A personal website"
    review = knowledge.dispatch("repository_scan", {"url": "https://github.com/example/toolkit"})
    assert not review["detected"]
    row = knowledge.dispatch("repository_import", {
        "url": review["url"], "revision": review["revision"], "types": ["component"]
    })["items"][0]
    assert "手动" in knowledge.read({"id": row["id"]})["content"]


def test_verified_mit_readme_uses_pinned_revision(github):
    knowledge, files, info, _ = github
    info["license"] = {"spdx_id": "MIT"}
    files["LICENSE"] = MIT_NOTICE.read_bytes()
    review = knowledge.dispatch("repository_scan", {"url": "https://github.com/example/toolkit"})
    result = knowledge.dispatch("repository_import", {
        "url": review["url"], "revision": review["revision"], "types": ["skill"]
    })["items"][0]
    assert result["notice_sha256"]
    assert "Reference text." in knowledge.read({"id": result["id"]})["content"]
    assert result["license_url"].endswith(f"/blob/{REVISION}/LICENSE")


@pytest.mark.parametrize("path", ["tree/main/skills/report", "blob/main/skills/report/SKILL.md#usage"])
def test_catalog_accepts_github_file_and_folder_links(github, path):
    knowledge, _, _, _ = github
    review = knowledge.dispatch("repository_scan", {"url": "https://github.com/example/toolkit/" + path})
    assert review["url"] == "https://github.com/example/toolkit"
    assert "skill" in review["detected"]


def test_moved_repository_uses_current_name_in_catalog_and_links(github):
    knowledge, _, _, _ = github
    old_url = "https://github.com/old/toolkit"
    review = knowledge.dispatch("repository_scan", {"url": old_url})
    assert review["repo"] == "example/toolkit"
    assert "mcp" in review["detected"]
    row = knowledge.dispatch("repository_import", {
        "url": old_url, "revision": REVISION, "types": ["mcp"],
    })["items"][0]
    assert row["source_url"] == "https://github.com/example/toolkit"


def test_moved_repository_does_not_follow_other_hosts(github):
    knowledge, _, info, requests = github
    info["redirect"] = "https://example.org/repositories/123"
    with pytest.raises(ValueError, match="重定向"):
        knowledge.dispatch("repository_scan", {"url": "https://github.com/old/toolkit"})
    assert info["redirect"] not in requests


def test_repository_rate_limit_is_reported_in_catalog_and_source_sync(github):
    knowledge, _, info, requests = github
    info.update(status=403, headers={"x-ratelimit-remaining": "0"})
    args = {"url": "https://github.com/example/toolkit", "kind": "github"}
    with pytest.raises(ValueError, match="限流"):
        knowledge.dispatch("repository_scan", args)
    source = knowledge.dispatch("add_source", args)
    result = sources.sync_source(knowledge, {"source": source["id"]}, background=False)
    assert result["status"] == "failed"
    assert "限流" in result["errors"][0]
    assert "https://api.github.com/robots.txt" not in requests


def test_github_source_sync_uses_a_pinned_license_and_legacy_clone_url(github):
    knowledge, files, info, _ = github
    info["license"] = {"spdx_id": "MIT"}
    files["LICENSE"] = MIT_NOTICE.read_bytes()
    source = knowledge.dispatch("add_source", {"url": "https://github.com/example/toolkit.git/", "kind": "github"})
    result = sources.sync_source(knowledge, {"source": source["id"]}, background=False)
    assert result["status"] == "completed", result
    rows = {entry["title"]: entry for entry in knowledge.resources({"source": source["id"]})["items"]}
    assert rows["README.md"]["downloaded"] and rows["README.md"]["notice_sha256"]
    assert rows["README.md"]["license_url"].endswith(f"/blob/{REVISION}/LICENSE")
    assert rows[".mcp.json"]["type"] == "mcp"
    assert not rows["skills/report/SKILL.md"]["downloaded"]


@pytest.mark.parametrize("url", [
    "https://github.com.evil.example/example/toolkit",
    "https://github.com@example.org/example/toolkit",
    "https://github.com/example/%2e%2e",
    "https://github.com/example/toolkit?token=example",
    "https://github.com/example/toolkit/issues",
    "https://github.com/example/toolkit/tree/main/../other",
])
def test_repository_url_rejected_before_request(github, url):
    knowledge, _, _, requests = github
    with pytest.raises(ValueError, match="GitHub"):
        knowledge.dispatch("repository_scan", {"url": url})
    assert requests == []

