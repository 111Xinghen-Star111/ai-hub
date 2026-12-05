"""Private adapter metadata and compare-before-replace Codex configuration writes."""
import contextlib
import hashlib
import json
import os
import sqlite3
import stat
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import tomlkit


class AdapterError(ValueError):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code = code
        self.details = details


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def short_id(prefix, value):
    return prefix + "-" + sha(str(value).encode())[:20]


def require_authorization(args):
    if args.get("authorized") is not True:
        raise AdapterError("authorization_required", "此操作需要在本地管理界面明确授权。")


def no_link(path):
    """Reject a symlink or Windows junction, including a replaced ancestor."""
    for parent in (path, *path.parents):
        if parent.is_symlink() or (parent.exists() and
                getattr(parent.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400):
            raise AdapterError("linked_path", "目标路径包含重解析点，无法保证写入范围。")


def read_config(path):
    if not path.exists():
        return b"", tomlkit.document()
    try:
        if path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError()
        content = path.read_bytes()
        return content, tomlkit.parse(content.decode("utf-8-sig"))
    except (UnicodeError, ValueError, OSError, tomlkit.exceptions.TOMLKitError):
        raise AdapterError("invalid_config", "配置文件不可读取或 TOML 格式无效，已停止写入。") from None


def config_bytes(doc, prior):
    return (b"\xef\xbb\xbf" if prior.startswith(b"\xef\xbb\xbf") else b"") + tomlkit.dumps(doc).encode()


def _digest_at(path):
    return sha(path.read_bytes()) if path.exists() else sha(b"")


def replace_config(path, before, after):
    """CAS for cooperating writers, with displaced-file verification on Windows."""
    no_link(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    expected = sha(before)
    def check():
        if _digest_at(path) != expected:
            raise AdapterError("config_conflict", "配置已由其他写入者修改，请刷新并重新预览。")
    check()
    fd, name = tempfile.mkstemp(prefix=".aihub-", suffix=".tmp", dir=path.parent)
    staged = Path(name)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(after)
            output.flush()
            os.fsync(output.fileno())
        if path.exists():
            os.chmod(staged, stat.S_IMODE(path.stat().st_mode))
        check()
        if os.name == "nt" and path.exists():
            import ctypes
            from ctypes import wintypes
            replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
            replace.argtypes = [wintypes.LPCWSTR] * 3 + [wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID]
            replace.restype = wintypes.BOOL
            prior = path.with_name(".aihub-" + uuid.uuid4().hex + ".prior")
            if not replace(str(path), str(staged), str(prior), 0, None, None):
                raise AdapterError("write_failed", "Windows 无法原子替换配置，检查文件占用和权限。")
            if _digest_at(prior) != expected:
                if _digest_at(path) == sha(after):
                    os.replace(prior, path)
                # Concurrent writes during recovery are never overwritten.
                raise AdapterError("config_conflict", "替换时发生外部配置写入，已停止事务。",
                                   recovery_file=str(prior) if prior.exists() else None)
            prior.unlink()
        elif not path.exists():
            # Windows rename has native, atomic fail-if-exists semantics.
            try:
                if os.name=="nt":
                    os.rename(staged,path)
                else:
                    os.link(staged,path)
            except FileExistsError:
                raise AdapterError("config_conflict", "其他程序已创建目标配置，请刷新。") from None
        else:
            os.replace(staged, path)
        if _digest_at(path) != sha(after):
            raise AdapterError("config_conflict", "写后检查发现外部配置变化，已保留当前文件。")
    finally:
        staged.unlink(missing_ok=True)


class Store:
    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "registry.sqlite3"
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS objects (category TEXT, id TEXT, body TEXT NOT NULL, PRIMARY KEY(category,id))")
    @contextlib.contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=8)
        try:
            with db:
                yield db
        finally:
            db.close()
    def get(self, kind, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT body FROM objects WHERE category=? AND id=?", (kind, key)).fetchone()
        return json.loads(row[0]) if row else default
    def put(self, kind, key, body):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO objects VALUES(?,?,?)", (kind, key, json.dumps(body, ensure_ascii=False)))
    def all(self, kind):
        with self.connect() as db:
            rows = db.execute("SELECT body FROM objects WHERE category=? ORDER BY rowid DESC", (kind,)).fetchall()
        return [json.loads(row[0]) for row in rows]
    def delete(self, kind, key):
        with self.connect() as db:
            db.execute("DELETE FROM objects WHERE category=? AND id=?", (kind, key))

    def update_many(self, writes, deletes=()):
        """Commit related bookkeeping together after a verified file replacement."""
        with self.connect() as db:
            db.executemany("INSERT OR REPLACE INTO objects VALUES(?,?,?)",
                           [(kind,key,json.dumps(value,ensure_ascii=False)) for kind,key,value in writes])
            db.executemany("DELETE FROM objects WHERE category=? AND id=?",deletes)

    @contextlib.contextmanager
    def lock(self, key, seconds=8):
        filename = self.root / (short_id("lock", key) + ".lck")
        with open(filename, "a+b") as f:
            if f.tell() == 0:
                f.write(b"1")
                f.flush()
            deadline = time.monotonic() + seconds
            while True:
                try:
                    f.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise AdapterError("busy", "该目标正在执行另一项操作。") from None
                    time.sleep(.04)
            try:
                yield
            finally:
                f.seek(0)
                if os.name == "nt":
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(f, fcntl.LOCK_UN)
