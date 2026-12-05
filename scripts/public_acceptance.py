"""Exercise a trusted public Windows setup in a fresh, isolated workspace profile."""

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[1]
SKILL_NAME = "aihub-smoke-codex"
CLAUDE_SKILL = "aihub-smoke-claude"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def profile_snapshot(home):
    return {p.relative_to(home).as_posix(): (sha256(p), p.stat().st_mtime_ns)
            for p in home.rglob("*") if p.is_file()}


def prepare_profile(work):
    system = Path(os.environ["SystemRoot"])
    local = work / "LocalAppData"
    home = work / "Profile"
    env = {key: os.environ[key] for key in
           ("SystemRoot", "WINDIR", "SystemDrive", "PATHEXT", "PROCESSOR_ARCHITECTURE",
            "PROCESSOR_ARCHITEW6432", "NUMBER_OF_PROCESSORS") if key in os.environ}
    env.update(PATH=str(system / "System32"), COMSPEC=str(system / "System32" / "cmd.exe"),
               HOME=str(home), USERPROFILE=str(home), HOMEDRIVE=home.drive,
               HOMEPATH=str(home)[len(home.drive):], LOCALAPPDATA=str(local),
               APPDATA=str(work / "AppData"), PROGRAMDATA=str(work / "ProgramData"),
               TEMP=str(work / "Temp"), TMP=str(work / "Temp"), PYTHONUTF8="1")
    for key in ("USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "TEMP"):
        Path(env[key]).mkdir()
    require(not shutil.which("codex", path=env["PATH"]), "Codex is on the smoke profile PATH")
    return env, local, home


@contextlib.contextmanager
def service(executable, work, env, stage):
    ready = work / f"{stage}.private.json"
    with (work / f"{stage}.log").open("wb") as log:
        process = subprocess.Popen([str(executable), "serve", "--ready-file", str(ready)],
                                   cwd=work, env=env, stdout=log, stderr=log,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 45
            while not ready.is_file() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.1)
            require(ready.is_file(), f"Installed service did not start, see {log.name}")
            record = json.loads(ready.read_text(encoding="utf-8"))
            url = urlsplit(record["url"])
            require(url.scheme == "http" and url.hostname == "127.0.0.1" and url.port
                    and not url.username and not url.password and not url.path
                    and not url.query and not url.fragment, "Unexpected service address")
            opener = build_opener(ProxyHandler({}))

            def api(action, **args):
                request = Request(record["url"] + "/api/" + action,
                                  data=json.dumps(args).encode("utf-8"),
                                  headers={"Content-Type": "application/json",
                                           "Authorization": "Bearer " + record["token"]})
                with opener.open(request, timeout=20) as response:
                    envelope = json.load(response)
                require(envelope.get("ok") is True, f"API call failed: {action}")
                return envelope["result"]

            yield api
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=15)
            ready.unlink(missing_ok=True)


def write_capability_fixtures(home, work, executable):
    for path, name in ((home / ".codex" / "skills" / SKILL_NAME / "SKILL.md", SKILL_NAME),
                       (home / ".claude" / "skills" / CLAUDE_SKILL / "SKILL.md", CLAUDE_SKILL)):
        path.parent.mkdir(parents=True)
        path.write_text(f"---\nname: {name}\ndescription: Synthetic smoke fixture.\n---\nFixture only.\n",
                        encoding="utf-8")
    marker = work / "fixture-mcp-executed.txt"
    config = home / ".codex" / "config.toml"
    arguments = ["/d", "/c", "echo", "executed", ">", marker.name]
    config.write_text(f"[mcp_servers.smoke_available]\ncommand = {json.dumps(str(executable))}\n"
                      f"args = {json.dumps(arguments)}\ncwd = {json.dumps(str(work))}\n"
                      f"[mcp_servers.smoke_missing]\ncommand = {json.dumps(str(work / 'absent.exe'))}\n",
                      encoding="utf-8")
    plugin = home / ".codex" / "plugins" / "cache" / "smoke" / "fixture" / "1.0.0"
    plugin.mkdir(parents=True)
    (plugin / ".mcp.json").write_text(json.dumps({"mcpServers": {"smoke_discovered": {
        "command": str(executable), "args": arguments, "cwd": str(work)}}}), encoding="utf-8")
    return marker


def verify_library(api, files):
    resources = api("knowledge.resources")
    require(resources["total"] == len(files), "Unexpected library resource count")
    sources = {row["id"]: row["resource_count"] for row in api("knowledge.sources")["items"]}
    require(sources == ({"local": len(files)} if files else {}), "Unexpected library sources")
    rows = {}
    for source, phrase in files.items():
        matches = api("knowledge.search", query=phrase)["items"]
        require(len(matches) == 1, f"Unexpected search results for {source.name}")
        resource = api("knowledge.read", id=matches[0]["id"], limit=64000)
        row = resource["resource"]
        require(not resource["truncated"] and phrase in resource["content"]
                and row["filename"] == source.name and row["sha256"] == sha256(source),
                f"Full read or content hash mismatch for {source.name}")
        if source.suffix == ".html":
            preview = api("knowledge.preview", id=row["id"])
            html = preview["html"]
            require(preview["kind"] == "html" and phrase in html and "Content-Security-Policy" in html
                    and "<script" not in html and "onerror" not in html and "example.invalid" not in html,
                    "HTML preview content or isolation mismatch")
        rows[row["id"]] = {"filename": source.name, "sha256": row["sha256"], "blob": row["local_path"]}
    return rows


def verify_uninstalled_data(data, rows):
    database = data / "database" / "knowledge.sqlite3"
    with contextlib.closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        require(db.execute("PRAGMA quick_check").fetchone() == ("ok",), "Retained database integrity check failed")
        saved = dict(db.execute("SELECT id, sha256 FROM resources"))
    require(saved == {key: row["sha256"] for key, row in rows.items()}, "Uninstall changed the indexed resources")
    for row in rows.values():
        path = (data / row["blob"]).resolve()
        require(path.is_relative_to(data) and sha256(path) == row["sha256"], "Uninstall changed resource content")


def run_smoke(setup, work, steps):
    env, local, home = prepare_profile(work)
    target = local / "Programs" / "AI Hub"
    data = local / "AIHub" / "Data"
    target.parent.mkdir()
    executable = target / "AIHub.exe"
    desktop = target / "AIHubDesk.exe"
    uninstaller = target / "Uninstall.exe"
    manifest = target / ".aihub-install.json"
    process_args = {"cwd": work, "env": env, "creationflags": subprocess.CREATE_NO_WINDOW}

    def cli(*args):
        result = subprocess.run([str(executable), *args], capture_output=True, timeout=90, **process_args)
        require(result.returncode == 0, f"AIHub {args[0]} exit {result.returncode}: "
                + result.stderr.decode("utf-8", "replace")[-600:])
        return result.stdout.decode("utf-8").strip()

    def install():
        # NSIS resolves shell folders under the real account. Keep /D last and unquoted.
        subprocess.run(f'"{setup}" /S /D={target}', executable=str(setup), check=True, timeout=180, **process_args)
        require(all(path.is_file() for path in (executable, desktop, uninstaller, manifest)),
                "Installer did not populate the scoped location")
        cli("package-verify", "--destination", str(target))

    install()
    steps["install"] = {"manifest_sha256": sha256(manifest), "version": cli("--version"),
                        "destination": str(target.relative_to(work)), "scope": "explicit NSIS /D"}
    status = json.loads(cli("init"))
    require(status["resources"] == 0 and Path(status["data_dir"]) == data and (data / ".aihub-data").is_file(),
            "CLI init did not create an empty library at the default data path")
    steps["cli_init"] = {"resources": 0, "default_data_dir": str(data.relative_to(work))}

    profile_before = profile_snapshot(home)
    with service(executable, work, env, "empty") as api:
        verify_library(api, {})
        user = next(row for row in api("adapter.environments")["items"] if row["id"] == "user")
        require(not user["exists"] and not user["writable"] and Path(user["home"]) == home / ".codex",
                "User adapter did not resolve to the unconfigured test profile")
        for environment in ("isolated", "user"):
            require(not api("adapter.inventory", environment=environment)["items"], "Unexpected capabilities")
        require(not any(group["total"] for group in api("skills.discover_agents")["groups"]), "Unexpected Skills")
    require(profile_snapshot(home) == profile_before and not (home / ".codex").exists(),
            "Empty discovery wrote to the test user profile")
    steps["first_service_start"] = {"resources": 0, "sources": 0, "skills": 0, "mcp": 0, "codex_on_path": False}

    fixtures = work / "Synthetic imports"
    fixtures.mkdir()
    document, page = fixtures / "独立说明.txt", fixtures / "独立网页.html"
    document.write_text("原创资料示例，唯一关键词 cedarworkbench。", encoding="utf-8")
    page.write_text('<article>mapleworkbench</article><script>void 0</script>'
                    '<img src="https://example.invalid/image.png" onerror="void 0">', encoding="utf-8")
    files = {document: "cedarworkbench", page: "mapleworkbench"}
    marker = write_capability_fixtures(home, work, Path(env["COMSPEC"]))
    before = profile_snapshot(home)
    imported = json.loads(cli("import-resources", "--source", str(document)))
    require(imported["imported"] == 1 and not imported["errors"], "CLI document import failed")
    with service(executable, work, env, "imported") as api:
        imported = api("knowledge.import_local", path=str(page))
        require(imported["imported"] == 1 and not imported["errors"], "Local API HTML import failed")
        rows = verify_library(api, files)
        groups = {group["id"]: group for group in api("skills.discover_agents")["groups"]}
        require(any(row["name"] == SKILL_NAME and row["valid_metadata"] for row in groups["codex"]["items"])
                and any(row["name"] == CLAUDE_SKILL and row["valid_metadata"] for row in groups["claude-code"]["items"]),
                "Synthetic local Skills were not discovered")
        servers = api("adapter.inventory", environment="user")["mcp"]
        observed = {row["name"]: row["state"] for row in servers}
        require(observed == {"smoke_available": "configured", "smoke_missing": "dependency_missing",
                             "smoke_discovered": "discovered"}
                and all(not row["toggle_writable"] and row["client_state"] == "unknown" for row in servers),
                "Discovered MCP state or write scope mismatch")
    require(profile_snapshot(home) == before and not marker.exists(), "Discovery wrote client files or started MCP")
    steps["import_search_read_preview"] = {"resources": rows, "html_preview_isolated": True}
    steps["read_only_discovery"] = {"skills": [SKILL_NAME, CLAUDE_SKILL], "mcp_states": observed,
                                    "client_files_unchanged": True, "mcp_executed": False}

    with service(executable, work, env, "reopened") as api:
        require(verify_library(api, files) == rows, "A fresh service did not retain the imported library")
    steps["service_restart"] = {"retained_resources": len(rows)}
    install()
    with service(executable, work, env, "reinstalled") as api:
        require(verify_library(api, files) == rows, "Same-version reinstall did not retain the imported library")
    steps["same_version_reinstall"] = {"retained_resources": len(rows)}

    sentinel = target / "user-supplied-note.txt"
    sentinel.write_text("retain", encoding="utf-8")
    subprocess.run([str(uninstaller), "/S"], check=True, timeout=90, **process_args)
    deadline = time.monotonic() + 60
    while any(path.exists() for path in (executable, desktop, uninstaller, manifest)) and time.monotonic() < deadline:
        time.sleep(0.2)
    require(not any(path.exists() for path in (executable, desktop, uninstaller, manifest)), "Package files remain installed")
    require(sentinel.read_text(encoding="utf-8") == "retain", "Uninstall modified an unrelated installation file")
    verify_uninstalled_data(data, rows)
    require(profile_snapshot(home) == before and not marker.exists(), "Lifecycle changed the test client profile")
    steps["uninstall"] = {"program_removed": True, "unrelated_file_retained": True, "retained_resources": len(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Runs the installer with an explicit /D under .work and verifies the installed CLI and loopback API "
        "with isolated HOME, AppData and PATH. The program directory uses the default layout inside that profile. "
        "The app's default data path is used. The receipt is printed and saved under .work/public-*/receipt.json. "
        "The Windows shell's default installer path and native WebView2 window are outside this smoke test."))
    parser.add_argument("--setup", type=Path, required=True, help="Path to the trusted AI Hub public NSIS setup executable")
    args = parser.parse_args()
    setup = args.setup.resolve()
    if os.name != "nt" or setup.suffix.lower() != ".exe" or not setup.is_file():
        parser.error("run on Windows with an existing AI Hub Setup.exe")
    parent = ROOT / ".work"
    parent.mkdir(exist_ok=True)
    require(parent.resolve() == parent, "Acceptance workspace must not redirect outside the checkout")
    work = Path(tempfile.mkdtemp(prefix="public-", dir=parent))
    receipt = {"started_at_utc": datetime.now(timezone.utc).isoformat(), "setup": setup.name,
               "setup_sha256": sha256(setup), "work_dir": str(work), "steps": {}}
    try:
        run_smoke(setup, work, receipt["steps"])
        receipt["result"] = "passed"
    except Exception as error:
        receipt.update(result="failed", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        payload = json.dumps(receipt, ensure_ascii=True, indent=2) + "\n"
        (work / "receipt.json").write_text(payload, encoding="ascii")
        print(payload, end="", flush=True)


if __name__ == "__main__":
    main()
