"""同步服务的本地账本：设备、一次性配对码、操作日志、修订号（SQLite）。

库位置与 plugins/diting_guard/state.py::_data_dir 同规则：
$DITING_HOME/diting/ > $HERMES_HOME/diting/ > 仓库 diting/knowledge/。
桌面后端（多 profile）显式传入 home，避免读到发起进程的环境变量。

安全要点：
- 配对码 6 位数字、10 分钟过期、一次性；库里只存 sha256
- 设备 token = secrets.token_urlsafe(32)，库里只存 sha256，明文只在配对响应里出现一次
- 同一 IP 配对失败 5 次 / 10 分钟即锁定（含正确码也拒绝，防爆破）
每次调用独立连接：服务端线程池、CLI、桌面后端多进程并发安全。
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

PAIR_CODE_TTL_S = 600
PAIR_FAIL_LIMIT = 5
PAIR_FAIL_WINDOW_S = 600

_DDL = """
CREATE TABLE IF NOT EXISTS devices (
    device_id    TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    token_sha256 TEXT NOT NULL UNIQUE,
    paired_at    REAL NOT NULL,
    last_seen    REAL,
    revoked      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pair_codes (
    code_sha256 TEXT PRIMARY KEY,
    expires_at  REAL NOT NULL,
    used        INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pair_failures (
    ip TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pair_failures_ip ON pair_failures(ip, ts);
CREATE TABLE IF NOT EXISTS ops (
    op_id        TEXT PRIMARY KEY,
    device_id    TEXT NOT NULL,
    kind         TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    client_ts    REAL,
    applied_at   REAL NOT NULL,
    result_json  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class PairError(ValueError):
    """配对码无效/过期/已用。"""


class PairRateLimited(PairError):
    """同一来源失败次数过多，暂时锁定。"""


@dataclass(frozen=True)
class Device:
    device_id: str
    name: str
    paired_at: float
    last_seen: Optional[float]
    revoked: bool

    def to_dict(self) -> dict[str, Any]:
        return {"device_id": self.device_id, "name": self.name, "paired_at": self.paired_at,
                "last_seen": self.last_seen, "revoked": self.revoked}


@dataclass(frozen=True)
class PairCode:
    code: str
    expires_at: float


@dataclass(frozen=True)
class PairResult:
    token: str
    device: Device


def data_dir(home: Optional[Path] = None) -> Path:
    """$DITING_HOME > 显式 home（桌面 profile）> $HERMES_HOME > 仓库 diting/knowledge。"""
    env_home = os.environ.get("DITING_HOME") or ""
    if env_home:
        base = Path(env_home).expanduser() / "diting"
    elif home is not None:
        base = Path(home) / "diting"
    elif os.environ.get("HERMES_HOME"):
        base = Path(os.environ["HERMES_HOME"]).expanduser() / "diting"
    else:
        base = Path(__file__).resolve().parent.parent / "knowledge"
    base.mkdir(parents=True, exist_ok=True)
    return base


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _device(row: sqlite3.Row) -> Device:
    return Device(device_id=row["device_id"], name=row["name"], paired_at=row["paired_at"],
                  last_seen=row["last_seen"], revoked=bool(row["revoked"]))


class SyncStore:
    def __init__(self, db_path: Path, clock: Callable[[], float] = time.time):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock
        with self._conn() as c:
            c.executescript(_DDL)

    @classmethod
    def open(cls, home: Optional[Path] = None) -> SyncStore:
        return cls(data_dir(home) / "sync.db")

    @contextlib.contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # ── 配对 ──────────────────────────────────────────────────────

    def create_pair_code(self, ttl_s: float = PAIR_CODE_TTL_S) -> PairCode:
        code = f"{secrets.randbelow(10 ** 6):06d}"
        expires_at = self._clock() + ttl_s
        with self._conn() as c:
            c.execute("DELETE FROM pair_codes WHERE expires_at < ? OR used = 1", (self._clock(),))
            c.execute("INSERT OR REPLACE INTO pair_codes(code_sha256, expires_at, used) VALUES(?,?,0)",
                      (sha256_hex(code), expires_at))
        return PairCode(code=code, expires_at=expires_at)

    def pair(self, code: str, device_name: str, ip: str) -> PairResult:
        now = self._clock()
        name = (device_name or "").strip()[:64] or "手机"
        with self._conn() as c:
            fails = c.execute("SELECT COUNT(*) FROM pair_failures WHERE ip=? AND ts>?",
                              (ip, now - PAIR_FAIL_WINDOW_S)).fetchone()[0]
            if fails >= PAIR_FAIL_LIMIT:
                raise PairRateLimited("配对失败次数过多，请 10 分钟后再试")
            code_hash = sha256_hex((code or "").strip())
            row = c.execute("SELECT expires_at, used FROM pair_codes WHERE code_sha256=?",
                            (code_hash,)).fetchone()
            failure = ""
            if row is None or row["used"]:
                failure = "配对码无效或已使用"
            elif row["expires_at"] < now:
                failure = "配对码已过期"
            if failure:  # 失败计数要随事务提交，所以在 with 块外再抛
                c.execute("INSERT INTO pair_failures(ip, ts) VALUES(?,?)", (ip, now))
                c.execute("DELETE FROM pair_failures WHERE ts < ?", (now - PAIR_FAIL_WINDOW_S,))
            else:
                c.execute("UPDATE pair_codes SET used=1 WHERE code_sha256=?", (code_hash,))
                token = secrets.token_urlsafe(32)
                device = Device(device_id=f"dev-{secrets.token_hex(6)}", name=name,
                                paired_at=now, last_seen=now, revoked=False)
                c.execute("INSERT INTO devices(device_id, name, token_sha256, paired_at, last_seen, revoked) "
                          "VALUES(?,?,?,?,?,0)",
                          (device.device_id, device.name, sha256_hex(token), now, now))
        if failure:
            raise PairError(failure)
        return PairResult(token=token, device=device)

    # ── 设备 ──────────────────────────────────────────────────────

    def authenticate(self, token: str) -> Optional[Device]:
        if not token:
            return None
        with self._conn() as c:
            row = c.execute("SELECT * FROM devices WHERE token_sha256=? AND revoked=0",
                            (sha256_hex(token),)).fetchone()
            if row is None:
                return None
            c.execute("UPDATE devices SET last_seen=? WHERE device_id=?",
                      (self._clock(), row["device_id"]))
        return _device(row)

    def list_devices(self, include_revoked: bool = False) -> list[Device]:
        sql = "SELECT * FROM devices" + ("" if include_revoked else " WHERE revoked=0")
        with self._conn() as c:
            return [_device(r) for r in c.execute(sql + " ORDER BY paired_at")]

    def revoke(self, device_id: str) -> bool:
        with self._conn() as c:
            cur = c.execute("UPDATE devices SET revoked=1 WHERE device_id=? AND revoked=0", (device_id,))
        return cur.rowcount > 0

    # ── 操作日志与修订号 ──────────────────────────────────────────

    def revision(self) -> int:
        with self._conn() as c:
            row = c.execute("SELECT value FROM meta WHERE key='revision'").fetchone()
        return int(row["value"]) if row else 0

    def get_op_result(self, op_id: str) -> Optional[dict[str, Any]]:
        with self._conn() as c:
            row = c.execute("SELECT result_json FROM ops WHERE op_id=?", (op_id,)).fetchone()
        return json.loads(row["result_json"]) if row else None

    def record_op(self, *, op_id: str, device_id: str, kind: str, payload: dict[str, Any],
                  client_ts: Optional[float], result: dict[str, Any], bump: bool) -> int:
        """落一条操作结果；bump=True（成功）时修订号 +1。返回当前修订号。"""
        with self._conn() as c:
            c.execute("INSERT OR IGNORE INTO ops(op_id, device_id, kind, payload_json, client_ts, "
                      "applied_at, result_json) VALUES(?,?,?,?,?,?,?)",
                      (op_id, device_id, kind, json.dumps(payload, ensure_ascii=False), client_ts,
                       self._clock(), json.dumps(result, ensure_ascii=False)))
            if bump:
                c.execute("INSERT INTO meta(key, value) VALUES('revision', '1') "
                          "ON CONFLICT(key) DO UPDATE SET value=CAST(CAST(value AS INTEGER)+1 AS TEXT)")
            row = c.execute("SELECT value FROM meta WHERE key='revision'").fetchone()
        return int(row["value"]) if row else 0
