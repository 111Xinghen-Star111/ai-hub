"""Independent data root, settings, audit log and process coordination."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import __version__

DIRS = ("knowledge", "skills", "mcp", "presets", "adapters", "models", "database",
        "cache", "backups", "logs", "config", "exports")
DEFAULTS = {"theme": "system", "language": "zh", "keep_background": True,
            "autostart": False, "sync_hours": 0, "backup_hours": 0, "monitor_minutes": 0,
            "log_days": 30, "mcp_requests": False, "service_enabled": True,
            "recovery_limit": 2}
RANGES = {"sync_hours": (0, 8760), "backup_hours": (0, 8760),
          "monitor_minutes": (0, 10080), "log_days": (1, 365), "recovery_limit": (0, 3)}
_SENSITIVE = re.compile(r"(?i)((?:authorization|bearer|cookie|api[-_]?key|token|secret|password|passwd|credential|oauth)\s*[=:\s]\s*)[^\s,;]+")
_TOKEN = re.compile(r"(?i)\b(?:sk-[a-z0-9_-]{7,}|gh[pousr]_[a-z0-9_]{8,}|eyJ[a-z0-9_-]+\.[a-z0-9_.-]+)")
PROTECTED = re.compile(r"(?i)(?:api.?key|password|secret|cookie|credential|token|authorization|bearer)")
_registry_guard = threading.Lock()
_gates = {}
_local = threading.local()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def redact(value):
    if isinstance(value, dict):
        return {k: ("••••" if PROTECTED.search(str(k)) else redact(v)) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return _TOKEN.sub("[redacted]", _SENSITIVE.sub(r"\1[redacted]", value))
    return value


def reparse(path: Path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) &
                                     getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 1024))


def atomic(path: Path, payload: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name("." + path.name + "." + secrets.token_hex(8))
    try:
        with temp.open("xb") as out:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def write_json(path, value):
    atomic(path, json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))


def digest(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def confirmed(args):
    if args.get("authorized") is not True:
        raise PermissionError("需要在管理界面确认本次操作的范围")


def bounds(value, low, high):
    if isinstance(value, bool):
        raise ValueError("无效的数值")
    return max(low, min(high, int(value)))


@contextlib.contextmanager
def data_gate(root: Path):
    """Serialise maintenance and live entry points, including other Hub processes."""
    key = str(root)
    with _registry_guard:
        guard = _gates.setdefault(key, threading.RLock())
    with guard:
        held = getattr(_local, "held", set())
        if key in held:
            yield
            return
        import msvcrt
        with (root / ".aihub.lock").open("a+b") as lock:
            lock.seek(0)
            deadline = time.monotonic() + 20
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise ValueError("数据目录正由其他进程维护")
                    time.sleep(0.05)
            _local.held = held | {key}
            try:
                yield
            finally:
                _local.held = held
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


class State:
    def __init__(self, root: Path):
        original = Path(root).expanduser().absolute()
        if original == original.parent or str(original).startswith("\\\\"):
            raise ValueError("请选择专用的本地数据文件夹")
        for item in (original, *original.parents):
            if item.exists() and reparse(item):
                raise ValueError("数据目录不能通过重解析点访问")
        self.root = original.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        marker=self.root/".aihub-data"
        lock_path=self.root/".aihub.lock"
        if not marker.exists() and any(p.name!=".aihub.lock" for p in self.root.iterdir()):
            raise ValueError("请选择空目录或已有 AI Hub 数据目录")
        if any(p.is_symlink() or p.exists() and reparse(p) for p in (marker,lock_path)):
            raise ValueError("数据目录标记或锁不能指向外部文件")
        self.db_path = self.root / "database" / "hub.sqlite3"
        with data_gate(self.root):
            marker = self.root / ".aihub-data"
            if not marker.exists():
                if any(p.name != ".aihub.lock" for p in self.root.iterdir()):
                    raise ValueError("请选择空目录或已有 AI Hub 数据目录")
                write_json(marker, {"format": 1, "product": "AI Hub"})
            if json.loads(marker.read_text("utf-8")) != {"format": 1, "product": "AI Hub"}:
                raise ValueError("无法识别数据目录版本")
            for name in DIRS:
                part = self.root / name
                if part.exists() and reparse(part):
                    raise ValueError("数据目录包含重解析点")
                part.mkdir(exist_ok=True)
            if (self.root/".aihub-restore.json").exists():
                from .backup import recover_install
                recover_install(self.root)
            self._schema()

    @contextlib.contextmanager
    def db(self):
        conn = sqlite3.connect(self.db_path, timeout=12)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _schema(self):
        with self.db() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise ValueError("数据库版本较新，请先更新 AI Hub")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, val TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, time TEXT, action TEXT,
                    status TEXT, detail TEXT, duration_ms INTEGER);
                CREATE INDEX IF NOT EXISTS ix_audit_time ON audit(time);
                CREATE TABLE IF NOT EXISTS presets(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS revisions(id TEXT, version INTEGER, time TEXT, payload TEXT,
                    PRIMARY KEY(id,version));
                CREATE TABLE IF NOT EXISTS active(env TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, payload TEXT NOT NULL, created REAL);
                CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY, tool TEXT, arguments TEXT,
                    state TEXT, created TEXT, created_ts REAL);
                CREATE TABLE IF NOT EXISTS timers(name TEXT PRIMARY KEY, last REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS project_grants(project TEXT PRIMARY KEY, payload TEXT NOT NULL);
                PRAGMA user_version=1;
            """)

    def settings(self):
        with self.db() as db:
            stored = {r["name"]: json.loads(r["val"]) for r in db.execute("SELECT * FROM settings")
                      if r["name"] in DEFAULTS}
        return {**DEFAULTS, **stored, "data_dir":str(self.root), "version":__version__}

    def save_settings(self, changes):
        for key, val in changes.items():
            if key not in DEFAULTS:
                raise ValueError("未知设置字段")
            if key in RANGES:
                if type(val) is not int or not RANGES[key][0] <= val <= RANGES[key][1]:
                    raise ValueError("设置数值超出范围")
            elif key in ("theme","language"):
                if val not in (("system","dark","light") if key == "theme" else ("zh","en")):
                    raise ValueError("无效显示选项")
            elif type(val) is not bool:
                raise ValueError("设置值应为布尔类型")
        with self.db() as db:
            db.executemany("INSERT OR REPLACE INTO settings VALUES(?,?)",
                           ((k,json.dumps(v)) for k,v in changes.items()))
        return self.settings()

    def audit(self, action, status, detail="", elapsed=0):
        days = self.settings()["log_days"]
        with self.db() as db:
            db.execute("INSERT INTO audit(time,action,status,detail,duration_ms) VALUES(?,?,?,?,?)",
                       (now(), str(action)[:96], status, redact(str(detail))[:650], int(elapsed)))
            db.execute("DELETE FROM audit WHERE julianday(time)<julianday('now',?) OR id<"
                       "(SELECT COALESCE(MAX(id),0)-20000 FROM audit)", (f"-{days} days",))

    def logs(self, args):
        query = str(args.get("query", ""))[:150]
        status = str(args.get("status", ""))[:24]
        where = " WHERE (?='' OR status=?) AND (instr(action,?)>0 OR instr(detail,?)>0)"
        params = [status,status,query,query]
        with self.db() as db:
            total = db.execute("SELECT count(*) FROM audit"+where, params).fetchone()[0]
            items = [dict(r) for r in db.execute("SELECT * FROM audit"+where+
                     " ORDER BY id DESC LIMIT ? OFFSET ?", [*params,bounds(args.get("limit",80),1,500),
                                                           bounds(args.get("offset",0),0,100000)])]
        return {"items":items,"total":total}
