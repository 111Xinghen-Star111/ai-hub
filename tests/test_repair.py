def test_corrupt_database_can_be_restored_without_opening_it(tmp_path):
    from aihub.core import State
    from aihub.backup import Backups
    from aihub.repair import repair
    root=tmp_path/"state"
    state=State(root)
    state.save_settings({"theme":"dark"})
    key=Backups(state).create()["id"]
    state.db_path.write_bytes(b"deliberately damaged fixture")
    result=repair(root,key)
    assert State(root).settings()["theme"]=="dark"
    from pathlib import Path
    assert (Path(result["preserved"])/"hub.sqlite3").read_bytes()==b"deliberately damaged fixture"
