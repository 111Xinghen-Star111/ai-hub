import concurrent.futures
import threading
import time

from aihub.service import Hub


def test_native_config_watch_reports_external_edit_without_rewriting(tmp_path):
    hub=Hub(tmp_path/"data",seed=False)
    home=hub.root/"adapters/codex/home"
    config=home/"config.toml"
    config.write_text('[mcp_servers.own]\ncommand="python"\nenabled=false\n')
    before=hub.dispatch("adapter.sync",{})["hash"]
    with concurrent.futures.ThreadPoolExecutor() as executor:
        job=executor.submit(hub.dispatch,"adapter.watch",{"hash":before,"seconds":3})
        time.sleep(.25)
        external='[mcp_servers.own]\ncommand="python"\nenabled=true\n'
        config.write_text(external)
        evidence=job.result(timeout=5)
    assert evidence["changed"] and evidence["hash"]!=before
    assert config.read_text()==external
    assert hub.dispatch("mcp.get",{"id":"own"})["enabled"]


def test_watch_reads_after_concurrent_managed_config_replacement(tmp_path):
    import win32con
    import win32file
    from aihub.core import data_gate

    hub = Hub(tmp_path / "data", seed=False)
    config = hub.root / "adapters/codex/home/config.toml"
    config.write_text('[mcp_servers.own]\ncommand="python"\nenabled=true\n')
    entered = threading.Event()

    def observe():
        entered.set()
        return hub.dispatch("adapter.watch", {})

    with concurrent.futures.ThreadPoolExecutor() as executor:
        with data_gate(hub.root):
            # Match the interval in which a managed Windows replacement owns the file.
            handle = win32file.CreateFile(str(config), win32con.GENERIC_WRITE, 0, None,
                                          win32con.OPEN_EXISTING, 0, None)
            try:
                watch = executor.submit(observe)
                assert entered.wait(2)
                try:
                    watch.result(timeout=0.15)
                except concurrent.futures.TimeoutError:
                    pass
            finally:
                handle.Close()
            config.write_text('[mcp_servers.own]\ncommand="python"\nenabled=false\n')
        actual = hub.dispatch("adapter.sync", {})["hash"]
        assert watch.result(timeout=3)["hash"] == actual
