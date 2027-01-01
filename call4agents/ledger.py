# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Salah Eddine Makboul
"""The run record: one append-only SQLite table (Python standard library only).

Every module reads and writes the same entries:
  tool_intent   written BEFORE a side effect runs
  tool_done     written right after it returns (payload = the recorded result)
  approval      an HMAC over (tool, canonical arguments), signed with a local secret
  denial        a "no" for exact arguments; cancels earlier approvals for them
  approval_used one approval spent by one effect (unique: a "yes" is used once)
  late_checked  a person checked a late result (`call4agents resolve ... done`); read by ordered runs (0.8)
  run_ordered   this run is ordered from now on (key = run id): written by the first admission of a caller that
                passed ordered=True, read by every admission of the run (0.8)
  limit_reserved / limit_released   a shared limit's cost, held by one effect / given back (experimental)
  run_stopped / run_reopened   c4a.stop / c4a.reopen (key = run id, 0.9): while stopped, nothing new is admitted,
                no yes or ticket is given, and a yes recorded before the latest stop never admits anything
Entries are never updated or deleted.
"""

import dataclasses
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA = """CREATE TABLE IF NOT EXISTS entries (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    payload TEXT,
    t REAL NOT NULL
)"""


def _stable(o: Any) -> Any:
    """A text form that is the same in every process, for the types where we KNOW it is.
    str() is not stable in general: a set's order changes per process, an object prints its memory
    address, a socket prints its file number (big test, 2026-10-16). Anything else is refused."""
    import datetime as _dt
    import decimal
    import enum
    import pathlib
    import uuid
    if isinstance(o, (set, frozenset)):
        return sorted(canonical(x) for x in o)
    if isinstance(o, tuple):
        return list(o)
    if isinstance(o, (bytes, bytearray)):
        return {"__bytes__": bytes(o).hex()}
    if isinstance(o, enum.Enum):
        return f"{type(o).__qualname__}.{o.name}"
    if isinstance(o, (_dt.datetime, _dt.date, _dt.time)):
        return o.isoformat()
    if isinstance(o, (decimal.Decimal, uuid.UUID, pathlib.PurePath)):
        return str(o)
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return dataclasses.asdict(o)
    dump = getattr(o, "model_dump", None)
    if callable(dump):
        return dump(mode="json")
    raise TypeError(f"{type(o).__name__} is not a type with a stable text form, so it cannot be part of an action's "
                    "key (it could change between restarts and the action would run again). Pass plain values, "
                    "or name the action with c4a_key=... (or key=)")


MAX_DEPTH = 500


def _too_deep(value: Any) -> bool:
    """Nesting deeper than MAX_DEPTH, checked by the kit itself so every system gives the same answer:
    Python's own recursion limit differs between Windows and Linux."""
    stack = [(value, 1)]
    while stack:
        v, d = stack.pop()
        if d > MAX_DEPTH:
            return True
        if isinstance(v, dict):
            stack.extend((x, d + 1) for x in v.values())
        elif isinstance(v, (list, tuple, set, frozenset)):
            stack.extend((x, d + 1) for x in v)
    return False


def canonical(value: Any) -> str:
    """Stable text for arguments: key order and spacing never change the hash."""
    if _too_deep(value):
        raise TypeError(f"arguments are nested deeper than {MAX_DEPTH} levels; pass c4a_key=... instead")
    try:
        text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_stable)
    except RecursionError:
        raise TypeError("arguments are nested too deeply to make a key; pass c4a_key=... instead") from None
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as e:
        # A lone surrogate ("\\ud800" is valid JSON, and json.loads gives one) cannot be written to the record or
        # hashed. Refuse before anything is written, as for any other value with no stable text form.
        raise TypeError(f"arguments contain text that is not valid Unicode ({text[e.start:e.end]!a}, a lone "
                        "surrogate), so they cannot be recorded; clean the text first, for example "
                        "text.encode('utf-8', 'replace').decode()") from None
    return text


def effect_key(run_id: str, tool: str, args: Dict[str, Any]) -> str:
    text = canonical(args)
    try:
        return hashlib.sha256(f"{run_id}\x00{tool}\x00{text}".encode()).hexdigest()
    except UnicodeEncodeError:
        raise TypeError(f"the run id {run_id!a} or the tool name {tool!a} is not valid Unicode (a lone surrogate), "
                        "so the action cannot be recorded") from None


def intent_key(base: str, attempt: int = 1) -> str:
    return f"{base}#{attempt}"


SCHEMA_VERSION = 1          # bump only with a migration below; older kits refuse newer records


class LedgerError(RuntimeError):
    """The run record cannot be used safely (wrong file, newer format, network drive, bad secret)."""


class LimitReached(Exception):
    """A shared limit would be exceeded. Nothing ran and nothing was recorded (an approval stays unspent)."""

    def __init__(self, name: str, used: float, cost: float, maximum: float) -> None:
        super().__init__(f"limit {name!r}: {used:g} already held, this action needs {cost:g}, the maximum is "
                         f"{maximum:g}. Nothing ran.")
        self.name, self.used, self.cost, self.maximum = name, used, cost, maximum


class Unsettled(Exception):
    """Ordered runs (0.8): another action of this run has no final outcome yet (running, in doubt, or a late result
    nobody checked). Nothing was written; the caller turns this into EffectInDoubt naming that action."""

    def __init__(self, key: str, tool: Any, args: Any) -> None:
        super().__init__(f"{tool}{canonical(args)} ({key[:12]}) has no final outcome yet")
        self.key, self.tool, self.call_args = key, tool, args


class RunIsOrdered(ValueError):
    """Ordered runs (0.8): a caller passed ordered=False for a run that the record says is ordered (an earlier
    caller opened it with ordered=True). Nothing ran and nothing was recorded: an ordered run cannot be made
    unordered. Remove ordered=False (leaving the flag out follows the record)."""

    def __init__(self, run_id: str, seq: Optional[int]) -> None:
        where = (f"record row {seq}: a caller opened it with ordered=True" if seq is not None
                 else "an enclosing `with c4a.run(..., ordered=True)`")
        super().__init__(f"run {run_id!r} is ordered ({where}), but "
                         "this caller passed ordered=False. Nothing ran and nothing was recorded. An ordered run "
                         "cannot be made unordered: remove ordered=False, or pass ordered=True")
        self.run_id, self.seq = run_id, seq


# The approval fields signed together with (tool, arguments) since 0.8. A "yes" without them is signed exactly as in
# 0.7, so old records keep working and new plain approvals are readable by 0.7 (PLAN_1_0.md, "The record").
BOUND = ("exp", "version")
# K43 (0.9): how long a "yes" lives when the caller sets no ttl (c4a.approve default, a yes from a ticket).
DEFAULT_YES_TTL = 86400.0


def _expiry(ttl: float) -> float:
    """time.time() + ttl to the millisecond, never a whole number of seconds. A whole number is written 1765912345.0
    and signed so, but a JSON reader that does not keep 1765912345.0 apart from 1765912345 (JavaScript) signs it back
    as "1765912345", so the yes would not match there (found by CI on 16 Dec: about 1 run in 1,000)."""
    exp = round(time.time() + ttl, 3)
    return exp if exp != int(exp) else round(exp + 0.001, 3)


class TicketRefused(Exception):
    """A decision came with a ticket this record did not issue, or one that was edited, expired or already used."""


class RunStopped(Exception):
    """The run was stopped (c4a.stop) and not reopened: nothing new may start in it. Nothing ran and nothing was
    recorded. A finished action still returns its recorded result; an action in doubt can still be resolved.
    To go on in the same run, c4a.reopen(run_id); every "yes" given before the stop stays void."""

    def __init__(self, run_id: str, what: str, stop: Dict[str, Any]) -> None:
        p = stop.get("payload") or {}
        who = f" by {p['by']!r}" if p.get("by") else ""
        why = f" ({p['reason']})" if p.get("reason") else ""
        super().__init__(f"run {run_id!r} was stopped{who}{why} at row {stop.get('seq')}; {what} was refused. "
                         "c4a.reopen(run_id) to go on in this run: yeses given before the stop stay void")
        self.run_id, self.stop = run_id, stop


NETWORK_FS = ("nfs", "nfs4", "cifs", "smbfs", "smb3", "9p", "fuse.sshfs", "afpfs")


def _on_network_drive(path: Path, mounts: Optional[str] = None) -> bool:
    """SQLite's write-ahead log needs shared memory on ONE machine; on a network drive locking breaks
    silently and two callers can both run an effect. We refuse those paths.
    Windows: UNC shares. Linux: the mount type in /proc/mounts (or `mounts`, for tests).
    macOS and other systems: not detected."""
    if mounts is None and sys.platform == "win32":
        return str(path.resolve()).startswith("\\\\")
    if mounts is None:
        if not sys.platform.startswith("linux"):
            return False
        try:
            with open("/proc/mounts", encoding="utf-8", errors="replace") as f:
                mounts = f.read()
        except OSError:
            return False
    p = Path(path).as_posix()
    best = ("", "")
    for m in (line.split() for line in mounts.splitlines()):
        if len(m) > 2 and (p == m[1] or p.startswith(m[1].rstrip("/") + "/")) and len(m[1]) > len(best[0]):
            best = (m[1], m[2])
    return best[1] in NETWORK_FS


class OlderCopy(LedgerError):
    """The run record is behind its witness file: an older copy was put back (a backup, a snapshot) or it was deleted.
    Nothing ran. Put the newest copy back, or check what happened since and then delete the witness file."""


class _RecordConnection(sqlite3.Connection):
    """Tells the witness file about new rows right after their commit, so before any action runs."""
    c4a_witness: Any = None
    c4a_top: Optional[Tuple[int, str]] = None

    def __exit__(self, *exc: Any) -> Any:
        top, self.c4a_top = self.c4a_top, None       # first: if the commit fails, no later commit may report this row
        out = super().__exit__(*exc)
        if top is not None and exc[0] is None:
            self.c4a_witness.advance(*top)
        return out


class _Witness:
    """The highest committed row number of ONE record, kept in a small SQLite file outside the record's folder.
    It is written after the record's commit and before the action runs. A crash between the two leaves the witness
    behind the record, which is allowed; a record behind its witness is an older copy."""

    def __init__(self, path: Any, record: Path) -> None:
        self.path = Path(path)
        folder = record.resolve().parent
        if folder == self.path.resolve().parent or folder in self.path.resolve().parents:
            raise LedgerError(f"the witness file {self.path} is in the folder of the run record: a backup that puts the "
                              "folder back would put both back. Give a path that the backup does not touch.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._run(lambda c: c.execute("CREATE TABLE IF NOT EXISTS witness (one INTEGER PRIMARY KEY CHECK (one = 1), "
                                      "row INTEGER NOT NULL, mark TEXT NOT NULL)"))

    def _run(self, fn: Any, patience: float = 30.0) -> Any:
        deadline = time.monotonic() + patience
        while True:
            try:
                conn = sqlite3.connect(self.path, timeout=30)
                try:
                    conn.execute("PRAGMA synchronous=FULL")
                    with conn:
                        return fn(conn)
                finally:
                    conn.close()
            except sqlite3.Error as exc:
                # never an sqlite3 error to the caller: the record would take it for its own and write the row again
                if time.monotonic() > deadline or not any(w in str(exc) for w in ("locked", "busy")):
                    raise LedgerError(f"the witness file {self.path} cannot be used ({exc}). No action was started "
                                      "by this call.") from exc
                time.sleep(0.02)

    def read(self) -> Optional[Tuple[int, str]]:
        return self._run(lambda c: c.execute("SELECT row, mark FROM witness").fetchone())

    def advance(self, row: int, mark: str) -> None:
        self._run(lambda c: c.execute("INSERT INTO witness (one, row, mark) VALUES (1, ?, ?) ON CONFLICT (one) DO "
                                      "UPDATE SET row = excluded.row, mark = excluded.mark WHERE excluded.row > row",
                                      (row, mark)))


def _mark(seq: int, run_id: str, kind: str, key: str, t: float) -> str:
    return hashlib.sha256(f"{seq}\x00{run_id}\x00{kind}\x00{key}\x00{t!r}".encode("utf-8", "replace")).hexdigest()


class Ledger:
    _DUPLICATE: Any = sqlite3.IntegrityError     # what the store raises when a UNIQUE index refuses a row

    def __init__(self, path: str = ".c4a/ledger.sqlite", secret: Optional[bytes] = None,
                 old_secrets: Optional[List[bytes]] = None, allow_network_drive: bool = False,
                 witness: Optional[str] = None) -> None:
        self.path = Path(path)
        self._witness: Optional[_Witness] = None
        if not allow_network_drive and _on_network_drive(self.path.parent):
            raise LedgerError(f"{self.path} is on a network drive: SQLite locking is not reliable there, so "
                              "once-only cannot be guaranteed. Put the run record on a local disk "
                              "(or pass allow_network_drive=True if you know the drive is safe).")
        # The kit writes `secret` only after the record exists, so a secret with no record next to it means the record
        # was deleted or moved. A new empty record is opened (approvals then fail closed: every earlier yes and ticket
        # is gone), but the history of finished actions is gone too, so an action without approval can run again.
        # Say so loudly instead of starting over in silence (own FOS check, 8 Dec). Several records can share one folder
        # and its secret, so only a record this secret was used with before counts as lost (#40).
        # The file is checked LAST: every opener creates the record before the secret and the list, so a name on the
        # list means the file existed when the name was written. Checked first, a process starting at the same moment
        # as another saw "missing", then the other's secret and list, and warned about a record nobody deleted (P21c).
        record_lost = (self.path.parent / "secret").exists() and self._used_here() and not self.path.exists()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._local = threading.local()
        try:
            self._setup_when_free()
        except (sqlite3.DatabaseError, ValueError) as exc:   # ValueError: damaged text (format version, PF1)
            raise LedgerError(f"{self.path} is not a usable Call4Agents run record ({exc}). "
                              "Point c4a.init() at a new file or at an existing run record.") from exc
        if witness is not None:
            self._attach_witness(_Witness(witness, self.path))
        self.secret = secret or self._load_secret()
        if not self.secret:
            raise LedgerError("the approval secret is empty; pass at least 16 random bytes (or let the kit create one)")
        if len(self.secret) < 16:
            warnings.warn("the approval secret is shorter than 16 bytes: fine for tests, too weak for production",
                          stacklevel=3)
        self._remember_record()
        if record_lost:
            warnings.warn(f"{self.path} is missing but its secret file is still there: the run record was deleted or "
                          "moved, and a NEW EMPTY record was started. Earlier approvals and tickets no longer count "
                          "(they will be asked for again), and actions that already ran are no longer recorded, so "
                          "they can run again. Restore the old file if this was not intended.", RuntimeWarning,
                          stacklevel=3)
        env_old = os.environ.get("C4A_OLD_SECRETS", "")
        self.old_secrets = list(old_secrets or []) + [x.encode() for x in env_old.split(",") if x]

    def _attach_witness(self, witness: _Witness) -> None:
        """Refuse an older copy, then bring the witness to the record's last row (also rows written without it)."""
        seen = witness.read()            # before the record: rows added in between only move the record further ahead
        with self._conn() as conn:
            conn.execute("BEGIN")        # one view for all three reads: another process may write in between
            r = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'entries'").fetchone()   # archive keeps it
            top = r[0] if r else 0
            row = None if seen is None else conn.execute(
                "SELECT seq, run_id, kind, key, t FROM entries WHERE seq = ?", (seen[0],)).fetchone()
            last = conn.execute("SELECT seq, run_id, kind, key, t FROM entries ORDER BY seq DESC LIMIT 1").fetchone()
        if seen is not None and top < seen[0]:
            raise OlderCopy(f"{self.path} ends at row {top}, but its witness {witness.path} has seen row {seen[0]}: an "
                            "older copy was put back, or the record was deleted. Actions after that row may have "
                            "happened and yeses may have been withdrawn. Put the newest copy back; or check what "
                            "happened since, then delete the witness file to accept this record.")
        if seen is not None and row is not None and _mark(*row) != seen[1]:
            raise OlderCopy(f"row {seen[0]} of {self.path} is not the row its witness {witness.path} has seen: an older "
                            "copy was put back and used, or this is another record. Check what happened since, then "
                            "delete the witness file to accept this record.")
        if last is not None:
            witness.advance(top, _mark(*last) if last[0] == top else "")
        self._witness = witness
        conn.c4a_witness = witness       # this thread's connection was opened before the witness was attached

    _RECORDS = "secret.records"        # next to `secret`: the file names of the records it was used with (#40)

    def _siblings(self) -> List[str]:
        """Other record files next to this one (same suffix), for folders from before the list existed."""
        try:
            return [x.name for x in self.path.parent.iterdir()
                    if x.name != self.path.name and x.suffix == self.path.suffix and x.is_file()]
        except OSError:
            return []

    def _used_here(self) -> bool:
        """Was THIS record file opened with the folder's secret before? A folder from before the list existed
        counts the record as lost only when no other record file sits next to the secret (#40)."""
        reg = self.path.parent / self._RECORDS
        try:
            names = reg.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return not self._siblings()
        except OSError:
            return True                       # cannot read the list: keep the loud warning
        return self.path.name in names

    def _remember_record(self) -> None:
        """Add this record's file name to the list next to the secret (first time: also the records already there).
        One appended line per name; a duplicate line from two processes at once is harmless."""
        if not (self.path.parent / "secret").exists():
            return
        reg = self.path.parent / self._RECORDS
        try:
            try:
                names = reg.read_text(encoding="utf-8").splitlines()
            except FileNotFoundError:
                names = []
                new = [self.path.name] + sorted(self._siblings())
            else:
                new = [self.path.name]
            new = [n for n in new if n not in names]
            if new:
                fd = os.open(reg, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write("".join(n + "\n" for n in new).encode("utf-8"))
        except OSError:
            pass                              # a read-only folder: the warning falls back to the sibling rule

    def _setup_when_free(self, patience: float = 30.0) -> None:
        """Processes that open a new record together can get "database is locked" at once: switching to WAL
        and upgrading a read to a write do not use SQLite's busy timeout. That is a wait, not a broken record (P19)."""
        deadline = time.monotonic() + patience
        while True:
            try:
                return self._setup()
            except sqlite3.OperationalError as exc:
                if not any(w in str(exc) for w in ("locked", "busy")) or time.monotonic() > deadline:
                    raise
                time.sleep(0.05)

    def _setup(self) -> None:
        with self._conn() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
            # Write the format row only when it is missing. Opening an EXISTING record then only reads, so it never
            # queues behind other writers: with 19 busy writers two openers waited 30 s and failed ("database is
            # locked", Windows CI, 7 Dec; check P22).
            if conn.execute("SELECT 1 FROM meta WHERE k = 'schema_version'").fetchone() is None:
                conn.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
            self._tables(conn, SCHEMA)

    def _tables(self, conn: Any, schema: str) -> None:
        """Format check, table and indexes: the same for every store, so the guarantees are the same."""
        row = conn.execute("SELECT v FROM meta WHERE k = 'schema_version'").fetchone()
        try:
            found = int(row[0])
        except (TypeError, ValueError):
            # Damaged: no row although the insert above saw its key (a damaged index), or a NULL or a non-number
            # (weekly property run, 25 Nov: TypeError, not LedgerError). ValueError: the caller names the record.
            raise ValueError("its format version is missing or not a number (the file is damaged)") from None
        if found > SCHEMA_VERSION:
            raise LedgerError(f"{self.path} was written by a newer Call4Agents (format {found}, this kit "
                              f"reads up to {SCHEMA_VERSION}). Upgrade call4agents; never downgrade a run record.")
        conn.execute(schema)
        conn.execute("CREATE INDEX IF NOT EXISTS by_key ON entries(kind, key)")
        # Only ONE intent per (effect, attempt): two callers can never both start the same
        # effect (without it, 14 simultaneous callers sent 13 emails in our stress test).
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_intent ON entries(key) WHERE kind = 'tool_intent'")
        # Each "yes" is spent by ONE action (K17): a deliberate second identical action needs a new "yes".
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_use ON entries(key) WHERE kind = 'approval_used'")
        # Each approval ticket is decided ONCE (T5): a second "approve" or a late "deny" is refused.
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_decision ON entries(key) WHERE kind = 'ticket_decided'")

    def _conn(self) -> sqlite3.Connection:
        """One connection per thread and process, reused (opening one per call cost ~3.6 ms of the 22 ms of
        a new action). A forked child gets its own: SQLite connections must not cross a fork."""
        conn = getattr(self._local, "conn", None)
        if conn is None or self._local.pid != os.getpid():
            conn = self._when_free(self._open)
            self._local.conn, self._local.pid = conn, os.getpid()
        return conn

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, factory=_RecordConnection)
        conn.c4a_witness = self._witness
        try:
            # Switching the mode needs a lock that SQLite's busy timeout does not wait for: only switch when needed.
            if str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "wal":
                conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=FULL")      # an entry that returned is on disk before the effect runs
            conn.execute("PRAGMA journal_size_limit=1048576")   # the WAL file shrinks back to 1 MB after a checkpoint
        except BaseException:
            conn.close()
            raise
        return conn

    def _when_free(self, fn: Any, patience: float = 30.0) -> Any:
        """SQLite can answer "database is locked" at once, without waiting for its busy timeout, on some lock paths
        (Windows CI, 20 writers: 2,344 of 3,000 rows written, 11 Nov). A refused write changed nothing (its transaction
        rolled back), so it is tried again for up to `patience` seconds, then raised (Fix 18)."""
        deadline, delay = time.monotonic() + patience, 0.01
        while True:
            try:
                return fn()
            except sqlite3.OperationalError as exc:
                if time.monotonic() > deadline or "locked" not in str(exc) and "busy" not in str(exc):
                    raise
                time.sleep(delay)
                delay = min(delay * 2, 0.2)

    def _load_secret(self) -> bytes:
        env = os.environ.get("C4A_SECRET")
        if env:
            return env.encode()
        p = self.path.parent / "secret"
        if not p.exists():
            # Write the full secret to a private temp file, then hard-link it into place: the link either
            # creates `secret` complete or fails because another process won. A reader can never see a
            # half-written secret (checked by tests/test_c4a_production.py P3).
            tmp = p.with_name(f".secret.{os.getpid()}.{secrets.token_hex(4)}")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(secrets.token_bytes(32))
                f.flush()
                os.fsync(f.fileno())
            try:
                os.link(tmp, p)
            except FileExistsError:
                pass                                  # another process created it first: use theirs
            finally:
                os.unlink(tmp)
        data = p.read_bytes()
        if len(data) < 16:
            raise LedgerError(f"{p} is shorter than 16 bytes; delete it to create a new secret "
                              "(approvals signed with the old one then stop counting)")
        return data

    # ------------------------------------------------------------ append / read
    def append(self, run_id: str, kind: str, key: str, payload: Any = None) -> int:
        def once() -> int:
            with self._lock, self._conn() as conn:
                return self._insert(conn, run_id, kind, key, payload)
        return self._when_free(once)

    def _insert(self, conn: Any, run_id: str, kind: str, key: str, payload: Any = None) -> int:
        t = time.time()
        cur = conn.execute("INSERT INTO entries (run_id, kind, key, payload, t) VALUES (?, ?, ?, ?, ?)",
                           (run_id, kind, key, None if payload is None else canonical(payload), t))
        # A finished result is not reported: a copy without it still holds the start, so the action stays in doubt.
        if self._witness is not None and kind != "tool_done":
            seen = self._witness.read()
            if seen is not None and cur.lastrowid <= seen[0]:      # raised before the commit: nothing is written
                raise OlderCopy(f"{self.path} would write row {cur.lastrowid}, but its witness has seen row {seen[0]}: "
                                "an older copy was put back while this program was running. Nothing ran.")
            conn.c4a_top = (cur.lastrowid, _mark(cur.lastrowid, run_id, kind, key, t))
        return cur.lastrowid

    def claim(self, run_id: str, key: str, payload: Any = None, ordered: Optional[bool] = None) -> bool:
        """Atomically record an intent. True = this caller owns the effect; False = someone already does.
        ordered (0.8): None follows the record (ordered if the run is marked ordered); True marks the run ordered;
        False raises RunIsOrdered on a marked run. Ordered: Unsettled if another action of the run has no final
        outcome. The mark is read (and written) in the same transaction as the intent."""
        effect = key.rsplit("#", 1)[0]

        def once() -> Any:
            blocked: Any = None
            try:
                with self._lock, self._conn() as conn:
                    self._begin_admission(conn)
                    if self._ordered_in(conn, run_id, ordered, effect):
                        if (self._latest_in(conn, "tool_done", effect) is not None
                                or self._latest_in(conn, "tool_intent", key) is not None):
                            return False
                        blocked = self._unsettled_new_in(conn, run_id, effect)
                    if blocked is None:
                        blocked = self._stop_refusal_in(conn, run_id, effect, key)
                    if blocked is None:
                        self._insert(conn, run_id, "tool_intent", key, payload)
            except self._DUPLICATE:
                return False
            if blocked is not None:             # after the commit: a run_ordered mark written above is kept
                raise blocked
            return True
        return self._when_free(once)

    def _begin_admission(self, conn: Any) -> None:
        # Lock before reading: a deferred read-to-write upgrade can fail under contention.
        conn.execute("BEGIN IMMEDIATE")

    # ------------------------------------------------------------ stopped runs (K43, 0.9)
    def _stopped_in(self, conn: Any, run_id: str) -> Optional[Dict[str, Any]]:
        """The latest run_stopped row of this run if no run_reopened came after it, else None."""
        stop = self._latest_in(conn, "run_stopped", run_id)
        if stop is None:
            return None
        again = self._latest_in(conn, "run_reopened", run_id)
        return stop if again is None or again["seq"] < stop["seq"] else None

    def _cutoff_in(self, conn: Any, run_id: str) -> int:
        """seq of the latest stop of this run (reopened or not), 0 if none: a yes at or before it is void."""
        stop = self._latest_in(conn, "run_stopped", run_id)
        return 0 if stop is None else stop["seq"]

    def _stop_refusal_in(self, conn: Any, run_id: str, effect: str, key: str) -> Optional[RunStopped]:
        """RunStopped if this admission would START something (no result yet and no intent for this attempt) in a
        stopped run. A finished action, or an attempt already admitted, is not refused here."""
        stop = self._stopped_in(conn, run_id)
        if stop is None or self._latest_in(conn, "tool_done", effect) is not None:
            return None
        if self._latest_in(conn, "tool_intent", key) is not None:
            return None
        return RunStopped(run_id, "a new action", stop)

    def stop_run(self, run_id: str, by: str = "", reason: str = "") -> Dict[str, Any]:
        """Stop a run, in one transaction: write run_stopped and close every open ticket of the run (a later
        decide is refused with "the run was stopped"). Returns {"seq": the stop row, "tickets_closed": [...]}."""
        def once() -> Dict[str, Any]:
            with self._lock, self._conn() as conn:
                self._begin_admission(conn)
                seq = self._insert(conn, run_id, "run_stopped", run_id, {"by": by, "reason": reason})
                closed = []
                for (key,) in conn.execute("SELECT key FROM entries WHERE run_id = ? AND kind = 'pause' ORDER BY seq",
                                           (run_id,)).fetchall():
                    nonce = key.split("\x00", 1)[1]
                    if self._latest_in(conn, "ticket_decided", nonce) is None:
                        self._insert(conn, run_id, "ticket_decided", nonce,
                                     {"decision": "stopped", "by": by, "stop": seq})
                        closed.append(nonce)
                return {"seq": seq, "tickets_closed": closed}
        return self._when_free(once)

    def reopen_run(self, run_id: str, by: str = "") -> Optional[int]:
        """Let a stopped run go on: new actions, yeses and tickets count again. Yeses and tickets from before the
        stop stay void. Returns the run_reopened row, or None if the run was not stopped (nothing written)."""
        def once() -> Optional[int]:
            with self._lock, self._conn() as conn:
                self._begin_admission(conn)
                if self._stopped_in(conn, run_id) is None:
                    return None
                return self._insert(conn, run_id, "run_reopened", run_id, {"by": by})
        return self._when_free(once)

    def stopped(self, run_id: str) -> Optional[Dict[str, Any]]:
        """The stop row if the run is stopped now, else None."""
        with self._conn() as conn:
            return self._stopped_in(conn, run_id)

    def _append_unless_stopped(self, run_id: str, kind: str, key: str, payload: Any, what: str) -> int:
        """Append in the admission transaction, unless the run is stopped (RunStopped, nothing written)."""
        def once() -> Any:
            with self._lock, self._conn() as conn:
                self._begin_admission(conn)
                stop = self._stopped_in(conn, run_id)
                if stop is not None:
                    return RunStopped(run_id, what, stop)
                return self._insert(conn, run_id, kind, key, payload)
        out = self._when_free(once)
        if isinstance(out, RunStopped):
            raise out
        return out

    def claim_approved(self, run_id: str, tool: str, args: Dict[str, Any], effect: str,
                       key: str, payload: Any = None,
                       limit: Optional[Any] = None, version: Optional[str] = None,
                       ordered: Optional[bool] = None) -> Optional[bool]:
        """One transaction for a live yes and its intent: True owns it, False already claimed,
        None needs approval. No application code runs until the transaction has committed.
        Old records with effect_approved but no intent remain resumable under the same rules.
        version: only a yes signed for this tool version counts (None: a yes with no version, as in 0.7).
        Expiry (0.8) is read here, in the same transaction that spends the yes, and only when a yes is SPENT: an
        action already admitted keeps its yes after it expires (its resume replays, stays in doubt, or reconciles).
        ordered: as in claim(); Unsettled is raised after the transaction committed (only a run_ordered mark).
        """
        owned = self._claim_approved(run_id, tool, args, effect, key, payload, limit, version, ordered)
        if isinstance(owned, (Unsettled, RunStopped)):
            raise owned
        return owned

    def _claim_approved(self, run_id: str, tool: str, args: Dict[str, Any], effect: str, key: str, payload: Any,
                        limit: Optional[Any], version: Optional[str], ordered: Optional[bool]) -> Any:
        try:
            with self._lock, self._conn() as conn:
                self._begin_admission(conn)
                order = self._ordered_in(conn, run_id, ordered, effect)
                if self._latest_in(conn, "tool_done", effect) is not None:
                    return False
                # before the yes is spent: a refused action leaves it unspent (only a run_ordered mark is kept)
                if order:
                    blocked = self._unsettled_new_in(conn, run_id, effect)
                    if blocked is not None:
                        return blocked
                spent = self._latest_in(conn, "effect_approved", effect)
                denied = max(self._matching_in(conn, run_id, tool, args, "denial"), default=0)
                expires = self._approvals_in(conn, run_id, tool, args, version)
                approvals = list(expires)
                if spent is not None:
                    if (denied > spent["seq"] or spent["payload"]["approval"] not in approvals):
                        # A no after the yes refuses every NEW attempt. An attempt that already started may have
                        # happened: its resume may still ask reconcile= and record what happened (the past),
                        # but never runs it again; "not done" closes it and the next attempt is refused here.
                        if denied > spent["seq"] and self._latest_in(conn, "tool_intent", key) is not None:
                            return False
                        return None
                if self._latest_in(conn, "tool_intent", key) is not None:
                    return False
                stopped = self._stop_refusal_in(conn, run_id, effect, key)
                if stopped is not None:      # K43: a stopped run starts nothing new, not even a resumed attempt
                    return stopped
                if spent is None:
                    now = time.time()        # the record's clock rule, as for tickets: this process's wall clock
                    void = max(denied, self._cutoff_in(conn, run_id))   # K43: a yes from before a stop is void
                    for seq in approvals:
                        used_key = f"{run_id}\x00{tool}\x00{seq}"
                        if seq <= void or self._latest_in(conn, "approval_used", used_key) is not None:
                            continue
                        if expires[seq] is not None and now > expires[seq]:
                            continue         # this yes expired: it can no longer admit a NEW action
                        self._insert(conn, run_id, "approval_used", used_key, {"effect": effect})
                        self._insert(conn, run_id, "effect_approved", effect, {"approval": seq})
                        break
                    else:
                        return None
                if limit is not None:     # raises LimitReached: the whole admission rolls back, the yes stays unspent
                    self._reserve_in(conn, run_id, effect, limit)
                self._insert(conn, run_id, "tool_intent", key, payload)
                return True
        except self._DUPLICATE:
            # Outside the context: PostgreSQL must roll back a unique violation before any read.
            return False

    # ------------------------------------------------------------ shared limits (experimental)
    # A limit is (name, maximum, cost, per): every effect admitted under `name` holds `cost` until the kit
    # proves it did not happen. The check and the reservation share the admission's lock and transaction.

    def _held_in(self, conn: Any, name: str) -> List[Dict[str, Any]]:
        """Reservations under `name` not given back: [{seq, effect, cost, t}]."""
        rows = conn.execute("SELECT seq, payload, t FROM entries WHERE kind = 'limit_reserved' AND key = ? "
                            "ORDER BY seq", (name,)).fetchall()
        back = {self._payload(r[0], r[1])["reservation"] for r in conn.execute(
            "SELECT seq, payload FROM entries WHERE kind = 'limit_released' AND key = ?", (name,)).fetchall()}
        held = []
        for seq, text, t in rows:
            if seq not in back:
                p = self._payload(seq, text)
                held.append({"seq": seq, "effect": p["effect"], "cost": p["cost"], "t": t})
        return held

    def _reserve_in(self, conn: Any, run_id: str, effect: str, limit: Any) -> None:
        if isinstance(limit, list):     # several limits (a Limit and a rule's per_run): all hold, or none
            for one in limit:
                self._reserve_in(conn, run_id, effect, one)
            return
        name, maximum, cost, per = limit
        held = self._held_in(conn, name)
        if any(h["effect"] == effect for h in held):
            return                      # a retry or resume of the same action keeps its one reservation
        since = time.time() - per if per else None
        used = sum(h["cost"] for h in held if since is None or h["t"] >= since)
        if used + cost > maximum:
            raise LimitReached(name, used, cost, maximum)
        self._insert(conn, run_id, "limit_reserved", name, {"effect": effect, "cost": cost})

    # ------------------------------------------------------------ lists of known values (ask_new, experimental)
    LISTS = "c4a.lists"                 # the run id of every list row; archive() never moves it

    def _list_mac(self, key: str, kind: str, after: int, secret: Optional[bytes] = None) -> str:
        return hmac.new(secret or self.secret, f"c4a-list-1\x00{kind}\x00{key}\x00{after}".encode(), hashlib.sha256).hexdigest()

    def change_list(self, kind: str, key: str, payload: Dict[str, Any]) -> int:
        """kind: value_trusted or value_removed. Signed with the record's secret, like a yes, together with the row
        number of the last removal: an old signed row copied back in after a removal does not count (AN18)."""
        def once() -> int:
            with self._lock, self._conn() as conn:
                gone = self._latest_in(conn, "value_removed", key)
                after = gone["seq"] if gone else 0
                return self._insert(conn, self.LISTS, kind, key, dict(payload, after=after, mac=self._list_mac(key, kind, after)))
        return self._when_free(once)

    def _known_in(self, conn: Any, key: str) -> bool:
        """Did a person add this value, with no removal after it? A removal counts without a valid signature."""
        added = self._latest_in(conn, "value_trusted", key)
        if added is None:
            return False
        gone = self._latest_in(conn, "value_removed", key)
        mac, after = str((added["payload"] or {}).get("mac")), gone["seq"] if gone else 0
        return after < added["seq"] and any(
            hmac.compare_digest(mac, self._list_mac(key, "value_trusted", after, s)) for s in [self.secret, *self.old_secrets])

    def unknown_values(self, keys: List[str]) -> List[str]:
        with self._conn() as conn:
            return [k for k in keys if not self._known_in(conn, k)]

    def claim_known(self, run_id: str, effect: str, key: str, payload: Any, known: List[str],
                    limit: Any, ordered: Optional[bool] = None) -> Optional[bool]:
        """claim_limited(), but None (nothing written) when a value in `known` is on no list, or when a person said no
        to exactly this call: then only a yes for the exact call can admit it. Read in the admission transaction: a
        removal is never overtaken by a payment."""
        return self._claim_limited(run_id, effect, key, payload, limit, ordered, known)

    def claim_limited(self, run_id: str, effect: str, key: str, payload: Any,
                      limit: Any, ordered: Optional[bool] = None) -> bool:
        """One transaction for the limit check, the reservation and the intent. True owns it, False already
        claimed; LimitReached when it would go over (nothing written). ordered: see claim()."""
        return bool(self._claim_limited(run_id, effect, key, payload, limit, ordered, []))

    def _claim_limited(self, run_id: str, effect: str, key: str, payload: Any, limit: Any,
                       ordered: Optional[bool], known: List[str]) -> Optional[bool]:
        blocked = None
        try:
            # the same lock as claim_approved: two workers can never both take the last unit
            with self._lock, self._conn() as conn:
                self._begin_admission(conn)
                order = self._ordered_in(conn, run_id, ordered, effect)
                if self._latest_in(conn, "tool_done", effect) is not None:
                    return False
                if self._latest_in(conn, "tool_intent", key) is not None:
                    return False
                if order:
                    blocked = self._unsettled_new_in(conn, run_id, effect)
                if blocked is None:
                    blocked = self._stop_refusal_in(conn, run_id, effect, key)
                if blocked is None and known and (
                        not all(self._known_in(conn, k) for k in known)
                        or self._matching_in(conn, run_id, payload["tool"], payload["args"], "denial")):
                    return None
                if blocked is None:
                    self._reserve_in(conn, run_id, effect, limit)
                    self._insert(conn, run_id, "tool_intent", key, payload=payload)   # same transaction as the reservation
        except self._DUPLICATE:
            return False
        if blocked is not None:                 # after the commit: a run_ordered mark written above is kept
            raise blocked
        return True

    # ------------------------------------------------------------ ordered runs (0.8)
    _OUTCOMES = ("tool_intent", "tool_done", "tool_abandoned", "late_result", "late_checked")

    def unsettled(self, run_id: str) -> Optional[Dict[str, Any]]:
        """The first action of this run with no final outcome: {key, tool, args}, or None."""
        with self._conn() as conn:
            return self._unsettled_in(conn, run_id)

    def _unsettled_in(self, conn: Any, run_id: str) -> Optional[Dict[str, Any]]:
        # Final = done with no unchecked late result, or EVERY attempt proved not to have happened (its own
        # tool_abandoned), or a person resolved the newest one as not done. An attempt closed by a same-key resend
        # is no proof: it may have reached the provider (formal review 0.8, TLC config bug_ordered_latest_only).
        # Running, crashed, raised, or being resent with the same key: not final. The same states as `doubt`.
        marks = ",".join("?" * len(self._OUTCOMES))
        acts: Dict[str, Dict[str, Any]] = {}
        for seq, kind, key, text in conn.execute(f"SELECT seq, kind, key, payload FROM entries WHERE run_id = ? AND "
                                                 f"kind IN ({marks}) ORDER BY seq", (run_id, *self._OUTCOMES)).fetchall():
            if kind == "tool_intent":
                base, _, n = key.rpartition("#")
                p = self._payload(seq, text) or {}
                a = acts.setdefault(base, {"key": base, "tool": p.get("tool"), "args": p.get("args"), "tried": set(),
                                           "closed": set(), "by_hand": set(), "done": False, "late": False})
                a["tried"].add(int(n) if n.isdigit() else 1)
            elif key in acts:
                a = acts[key]
                if kind == "tool_done":
                    a["done"] = True
                elif kind == "tool_abandoned":
                    gone = self._payload(seq, text) or {}
                    a["closed"].add(gone.get("attempt"))
                    if gone.get("resolved_by"):
                        a["by_hand"].add(gone.get("attempt"))
                else:
                    a["late"] = kind == "late_result"      # a check clears the late results written before it
        for a in acts.values():                            # in the order the actions started
            if a["late"] or not (a["done"] or a["tried"] <= a["closed"] or max(a["tried"]) in a["by_hand"]):
                return {"key": a["key"], "tool": a["tool"], "args": a["args"]}
        return None

    def _ordered_in(self, conn: Any, run_id: str, ordered: Optional[bool], effect: str) -> bool:
        """Inside the admission transaction: is this admission ordered? The run_ordered mark makes a run ordered for
        EVERY later caller, also one that forgot the flag (None). True writes the mark if it is missing (it is kept
        even when the admission is then refused). False on a marked run raises RunIsOrdered (nothing is written)."""
        mark = self._latest_in(conn, "run_ordered", run_id)
        if mark is not None:
            if ordered is False:
                raise RunIsOrdered(run_id, mark["seq"])
            return True
        if ordered:
            self._insert(conn, run_id, "run_ordered", run_id, {"effect": effect})
            return True
        return False

    def is_ordered(self, run_id: str) -> bool:
        """True when the record marks this run as ordered (a caller opened it with ordered=True)."""
        with self._conn() as conn:
            return self._latest_in(conn, "run_ordered", run_id) is not None

    def _unsettled_new_in(self, conn: Any, run_id: str, effect: str) -> Optional[Unsettled]:
        """Only a NEW action is refused: a retry or resume of one already started goes on under the usual rules."""
        if self._latest_in(conn, "tool_intent", intent_key(effect, 1)) is not None:
            return None
        found = self._unsettled_in(conn, run_id)
        return None if found is None else Unsettled(found["key"], found["tool"], found["args"])

    def release_limit(self, run_id: str, effect: str, name: str) -> None:
        """Give back this effect's reservation: only when the kit has proved the effect did not happen."""
        with self._lock, self._conn() as conn:
            self._begin_admission(conn)
            for h in self._held_in(conn, name):
                if h["effect"] == effect:
                    self._insert(conn, run_id, "limit_released", name, {"reservation": h["seq"], "effect": effect})

    def give_up(self, run_id: str, effect: str, attempt: int, kind: str = "tool_abandoned",
                payload: Optional[Dict[str, Any]] = None, release: Tuple[str, ...] = ()) -> bool:
        """Close attempt `attempt` of `effect` ONCE: write `kind` (tool_abandoned or tool_retry_same_key) and give back
        the limit holds named in `release`, in one transaction. False if another caller already closed this attempt
        or a newer attempt exists: then that caller owns the next try, and this one must not start another (two
        callers giving up the same attempt each started a new one: two payments, Fix 17)."""
        with self._lock, self._conn() as conn:
            self._begin_admission(conn)
            for k in ("tool_abandoned", "tool_retry_same_key"):
                for seq, text in conn.execute("SELECT seq, payload FROM entries WHERE kind = ? AND key = ?",
                                              (k, effect)).fetchall():
                    if (self._payload(seq, text) or {}).get("attempt") == attempt:
                        return False
            if self._latest_in(conn, "tool_intent", intent_key(effect, attempt + 1)) is not None:
                return False
            self._insert(conn, run_id, kind, effect, dict(payload or {}, attempt=attempt))
            for name in release:
                for h in self._held_in(conn, name):
                    if h["effect"] == effect:
                        self._insert(conn, run_id, "limit_released", name, {"reservation": h["seq"], "effect": effect})
            return True

    def next_attempt(self, effect: str) -> int:
        """1 + the newest attempt that was closed (given up or resent). Counting rows instead let two callers that
        closed the same attempt pick two different next attempts, so both ran (Fix 17)."""
        with self._conn() as conn:
            rows = conn.execute("SELECT seq, payload FROM entries WHERE key = ? AND kind IN "
                                "('tool_abandoned', 'tool_retry_same_key')", (effect,)).fetchall()
        closed = [(self._payload(s, t) or {}).get("attempt") for s, t in rows]
        return 1 + max((a for a in closed if isinstance(a, int)), default=0)

    def first_intent_time(self, base_key: str) -> Optional[float]:
        """When the FIRST attempt of this effect was recorded (any attempt number), or None."""
        with self._conn() as conn:
            row = conn.execute("SELECT MIN(t) FROM entries WHERE kind = 'tool_intent' AND key LIKE ?",
                               (base_key + "#%",)).fetchone()
        return row[0] if row and row[0] is not None else None

    def count_run_kind(self, run_id: str, kind: str) -> int:
        with self._conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM entries WHERE run_id = ? AND kind = ?", (run_id, kind)).fetchone()[0]

    def count(self, kind: str, key: str) -> int:
        with self._conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM entries WHERE kind = ? AND key = ?", (kind, key)).fetchone()[0]

    def latest(self, kind: str, key: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            return self._latest_in(conn, kind, key)

    def _latest_in(self, conn: Any, kind: str, key: str) -> Optional[Dict[str, Any]]:
        row = conn.execute("SELECT seq, run_id, payload, t FROM entries WHERE kind = ? AND key = ? "
                           "ORDER BY seq DESC LIMIT 1", (kind, key)).fetchone()
        if row is None:
            return None
        return {"seq": row[0], "run_id": row[1], "payload": self._payload(row[0], row[2], kind), "t": row[3]}

    # The field each of these rows is read for: a row without it is damaged, not a KeyError (PF1, property tests).
    _NEEDS = {"tool_done": ("result", object), "effect_approved": ("approval", int), "approval": ("mac", str),
              "denial": ("mac", str)}

    def _payload(self, seq: int, text: Optional[str], kind: Optional[str] = None) -> Any:
        if text is None:
            if kind in self._NEEDS:
                # The kit always writes these rows with a payload. NULL here means damage, and returning None made
                # the caller fail with "'NoneType' object is not subscriptable" (weekly property run, 14 Dec).
                raise LedgerError(f"row {seq} of {self.path} is damaged (a {kind} row with no payload). The record "
                                  "was edited by hand or corrupted; run `call4agents verify` on it.")
            return None
        if not isinstance(text, str):
            # The kit writes payloads as JSON text only. A damaged record header can make SQLite hand back a number
            # or bytes here, and json.loads(2.5) raised TypeError, not LedgerError (weekly property run, 23 Nov).
            raise LedgerError(f"row {seq} of {self.path} is damaged (its payload is a {type(text).__name__}, not "
                              "JSON text). The record was edited by hand or corrupted; run `call4agents verify` on it.")
        try:
            value = json.loads(text)
        except ValueError as exc:
            raise LedgerError(f"row {seq} of {self.path} is damaged (its payload is not valid JSON: {exc}). "
                              "The record was edited by hand or corrupted; run `call4agents verify` on it.") from None
        need = self._NEEDS.get(kind or "")
        if need is not None and not (isinstance(value, dict) and isinstance(value.get(need[0]), need[1])
                                     and need[0] in value):
            raise LedgerError(f"row {seq} of {self.path} is damaged (a {kind} row without its {need[0]!r}). "
                              "The record was edited by hand or corrupted; run `call4agents verify` on it.")
        return value

    def entries_for_key(self, key: str, kind: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT seq, run_id, kind, key, payload, t FROM entries WHERE key = ?"
                                + (" AND kind = ?" if kind else "") + " ORDER BY seq",
                                (key, kind) if kind else (key,)).fetchall()
        return [{"seq": r[0], "run_id": r[1], "kind": r[2], "key": r[3],
                 "payload": self._payload(r[0], r[4], r[2]), "t": r[5]} for r in rows]

    def entries(self, run_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT seq, run_id, kind, key, payload, t FROM entries"
                                + (" WHERE run_id = ?" if run_id else "") + " ORDER BY seq",
                                (run_id,) if run_id else ()).fetchall()
        return [{"seq": r[0], "run_id": r[1], "kind": r[2], "key": r[3],
                 "payload": self._payload(r[0], r[4], r[2]), "t": r[5]} for r in rows]

    # ------------------------------------------------------------ approvals
    def sign(self, tool: str, args: Dict[str, Any], key: Optional[bytes] = None,
             bound: Optional[Dict[str, Any]] = None) -> str:
        """HMAC over (tool, arguments) and, since 0.8, the BOUND fields a yes carries (expiry, tool version). With
        none of them the text signed is exactly 0.7's, so 0.7 approvals still match and plain new ones read in 0.7."""
        msg = f"{tool}\x00{canonical(args)}" + (f"\x00{canonical(bound)}" if bound else "")
        return hmac.new(key or self.secret, msg.encode(), hashlib.sha256).hexdigest()

    def record_approval(self, run_id: str, tool: str, args: Dict[str, Any], ttl: Optional[float] = None,
                        version: Optional[str] = None, by: str = "") -> str:
        """A "yes". ttl: seconds after which it can no longer admit a new action (the expiry time is signed, so it
        cannot be edited). version: the tool version it is for (signed too). by: who said yes, as the host names
        them (recorded, NOT signed: a claim, not a proof). RunStopped if the run is stopped (nothing written)."""
        bound: Dict[str, Any] = {}
        if ttl is not None:
            bound["exp"] = _expiry(ttl)
        if version is not None:
            bound["version"] = version
        mac = self.sign(tool, args, bound=bound)
        self._append_unless_stopped(run_id, "approval", f"{run_id}\x00{tool}",
                                    {"mac": mac, "args": args, **bound, **({"by": by} if by else {})}, "a yes")
        return mac

    def record_denial(self, run_id: str, tool: str, args: Dict[str, Any], by: str = "") -> str:
        """A "no" for exactly these arguments: it cancels every earlier "yes" for them (K17). Always allowed, also
        in a stopped run. by: as for record_approval (recorded, not signed)."""
        mac = self.sign(tool, args)
        self.append(run_id, "denial", f"{run_id}\x00{tool}", {"mac": mac, "args": args, **({"by": by} if by else {})})
        return mac

    def _matching(self, run_id: str, tool: str, args: Dict[str, Any], kind: str) -> List[int]:
        with self._conn() as conn:
            return self._matching_in(conn, run_id, tool, args, kind)

    def _signed_in(self, conn: Any, run_id: str, tool: str, args: Dict[str, Any], kind: str) -> List[Tuple[int, Any]]:
        """(seq, payload) of every row of `kind` whose MAC matches these exact arguments and the BOUND fields the
        row carries: a changed expiry or version, or one added to or removed from a row, no longer matches."""
        keys = [self.secret] + list(getattr(self, "old_secrets", []))
        rows = conn.execute("SELECT seq, payload FROM entries WHERE kind = ? AND key = ? ORDER BY seq",
                            (kind, f"{run_id}\x00{tool}")).fetchall()
        out = []
        for r in rows:
            if not r[1]:
                continue
            p = self._payload(r[0], r[1], kind)
            bound = {f: p[f] for f in BOUND if f in p}
            if any(hmac.compare_digest(p["mac"], self.sign(tool, args, key, bound)) for key in keys):
                out.append((r[0], p))
        return out

    def _matching_in(self, conn: Any, run_id: str, tool: str, args: Dict[str, Any], kind: str) -> List[int]:
        """seq of every matching row. A "no" covers every version of the tool (a denial is never bound)."""
        return [seq for seq, _ in self._signed_in(conn, run_id, tool, args, kind)]

    def _approvals_in(self, conn: Any, run_id: str, tool: str, args: Dict[str, Any],
                      version: Optional[str]) -> Dict[int, Optional[float]]:
        """{seq: expiry time or None} of every "yes" for exactly these arguments AND this tool version."""
        return {seq: p.get("exp") for seq, p in self._signed_in(conn, run_id, tool, args, "approval")
                if p.get("version") == version}

    def matching_approvals(self, run_id: str, tool: str, args: Dict[str, Any],
                           version: Optional[str] = None) -> List[int]:
        """seq of every "yes" for exactly these arguments (and this tool version), spent or not, expired or not."""
        with self._conn() as conn:
            return list(self._approvals_in(conn, run_id, tool, args, version))

    def expired_approvals(self, run_id: str, tool: str, args: Dict[str, Any],
                          version: Optional[str] = None) -> List[float]:
        """Expiry times of the unspent "yes" answers for these arguments that have expired (to explain a refusal)."""
        with self._conn() as conn:
            found = self._approvals_in(conn, run_id, tool, args, version)
            spent = {seq for seq in found
                     if self._latest_in(conn, "approval_used", f"{run_id}\x00{tool}\x00{seq}") is not None}
        now = time.time()
        return [exp for seq, exp in found.items() if seq not in spent and exp is not None and now > exp]

    def last_denial(self, run_id: str, tool: str, args: Dict[str, Any]) -> int:
        """seq of the latest "no" for these exact arguments, 0 if none."""
        return max(self._matching(run_id, tool, args, "denial"), default=0)

    def approved(self, run_id: str, tool: str, args: Dict[str, Any], version: Optional[str] = None) -> bool:
        """True only if an approval exists whose MAC matches THESE exact arguments (and tool version) and no later
        "no" cancelled it. (Whether it is unused and unexpired is the admission's job.)"""
        denied = self.last_denial(run_id, tool, args)
        return any(seq > denied for seq in self.matching_approvals(run_id, tool, args, version))

    def use_approval(self, run_id: str, tool: str, args: Dict[str, Any], effect: str,
                     version: Optional[str] = None) -> bool:
        """Spend ONE unused, not-denied "yes" on this effect, atomically: a UNIQUE index allows one use
        per approval, so two callers can never spend the same "yes" (K17). Legacy split admission, used by tests only:
        it never spends a yes with ttl, whose expiry must be read in the admission transaction."""
        denied = self.last_denial(run_id, tool, args)
        with self._conn() as conn:
            found = self._approvals_in(conn, run_id, tool, args, version)
        for seq, exp in found.items():
            if seq <= denied or exp is not None:      # a yes with ttl is spent only by claim_approved (one transaction)
                continue
            try:
                self.append(run_id, "approval_used", f"{run_id}\x00{tool}\x00{seq}", {"effect": effect})
            except self._DUPLICATE:
                continue                                  # someone already spent this one
            self.append(run_id, "effect_approved", effect, {"approval": seq})
            return True
        return False

    # ------------------------------------------------------------ approval tickets (experimental)
    def _ticket_mac(self, key: bytes, nonce: str, run_id: str, tool: str, approval_mac: str, exp: float) -> str:
        msg = "\x00".join(["ticket", nonce, run_id, tool, approval_mac, repr(exp)])
        return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()

    def issue_ticket(self, run_id: str, tool: str, args: Dict[str, Any], ttl: float,
                     extra: Optional[Dict[str, Any]] = None, version: Optional[str] = None) -> str:
        """Record a pause for a person to decide on exactly (tool, args), and return a ticket to show them.
        The ticket holds no arguments: only a random id and a MAC. What may run is read from THIS record
        when the decision comes back, never from what the client sends."""
        vb = {} if version is None else {"version": version}      # the tool version the "yes" will be for (0.8)
        approval_mac = self.sign(tool, args, bound=vb)
        # The same call paused again while its ticket is still open (a LangGraph node re-runs from the top on
        # resume): give back the same ticket, so one person's decision answers it (T11). Open = not decided
        # yet, or approved and the action has not used the "yes". After a "no", or once the action ran, a new
        # pause asks again with a new ticket.
        with self._conn() as conn:
            stop, cutoff = self._stopped_in(conn, run_id), self._cutoff_in(conn, run_id)
        if stop is not None:
            raise RunStopped(run_id, "a new ticket", stop)
        rows = self.entries(run_id)
        for e in rows:
            p = e["payload"] or {}
            if e["seq"] <= cutoff:
                continue                     # K43: a ticket (and its yes) from before a stop is never given back
            if (e["kind"] == "pause" and p.get("tool") == tool and p.get("mac") == approval_mac
                    and p.get("exp", 0) > time.time()
                    and {k: v for k, v in p.items() if k not in ("tool", "args", "mac", "exp")} == dict(extra or {}, **vb)):
                old = e["key"].split("\x00", 1)[1]
                decided = self.latest("ticket_decided", old)
                yes = [r["seq"] for r in rows if r["kind"] == "approval" and (r["payload"] or {}).get("ticket") == old]
                unused = yes and not self.count("approval_used", f"{run_id}\x00{tool}\x00{yes[0]}")
                if decided is None or (decided["payload"]["decision"] == "approve" and unused):
                    return f"c4a1.{old}.{self._ticket_mac(self.secret, old, run_id, tool, approval_mac, p['exp'])}"
        nonce = secrets.token_hex(12)
        exp = _expiry(ttl)
        self._append_unless_stopped(run_id, "pause", f"ticket\x00{nonce}",
                                    {"tool": tool, "args": args, "mac": approval_mac, "exp": exp, **(extra or {}), **vb},
                                    "a new ticket")
        return f"c4a1.{nonce}.{self._ticket_mac(self.secret, nonce, run_id, tool, approval_mac, exp)}"

    def decide_ticket(self, ticket: str, decision: str, by: str = "") -> Dict[str, Any]:
        """Turn a person's decision into a recorded "yes" or "no" for the exact call the ticket was issued for."""
        if decision not in ("approve", "deny"):
            raise ValueError("decision must be 'approve' or 'deny'")
        parts = ticket.split(".") if isinstance(ticket, str) else []
        if len(parts) != 3 or parts[0] != "c4a1":
            raise TicketRefused("this is not a Call4Agents ticket")
        _, nonce, mac = parts
        row = self.latest("pause", f"ticket\x00{nonce}")
        if row is None:
            raise TicketRefused("this record never issued that ticket")
        p = row["payload"]
        keys = [self.secret, *getattr(self, "old_secrets", [])]
        if not any(hmac.compare_digest(mac, self._ticket_mac(k, nonce, row["run_id"], p["tool"], p["mac"], p["exp"]))
                   for k in keys):
            raise TicketRefused("the ticket or its recorded pause was changed (the signature does not match)")
        if time.time() > p["exp"]:
            raise TicketRefused("the ticket expired; pause again to ask the person again")
        run_id = row["run_id"]
        kind = "approval" if decision == "approve" else "denial"
        if kind == "approval":
            # K43 (0.9): a yes from a ticket expires too, like every yes (DEFAULT_YES_TTL after the decision)
            bound = dict({"version": p["version"]} if "version" in p else {},
                         exp=_expiry(DEFAULT_YES_TTL))
            mac = self.sign(p["tool"], p["args"], bound=bound)
        else:
            bound, mac = {}, self.sign(p["tool"], p["args"])                     # a "no" is never bound

        def once() -> Any:
            # One transaction: the stop check, the decision and the yes/no (a stop cannot fall between them).
            with self._lock, self._conn() as conn:
                self._begin_admission(conn)
                prior = self._latest_in(conn, "ticket_decided", nonce)
                if prior is not None and (prior["payload"] or {}).get("decision") == "stopped":
                    return TicketRefused("the run was stopped while this ticket was open; the decision does not "
                                         "count (c4a.reopen the run and pause again to ask again)")
                # A second decision is refused by the one_decision unique index (the insert below raises, see the
                # except clause), not by a check here: one guard, as in 0.8, so its mutation tests stay meaningful.
                # No separate "run stopped" check here: stop_run closes every open ticket in its own transaction,
                # and no ticket is issued while the run is stopped, so an undecided ticket is never in a stopped run.
                self._insert(conn, run_id, "ticket_decided", nonce, {"decision": decision, "by": by})
                self._insert(conn, run_id, kind, f"{run_id}\x00{p['tool']}",
                             {"mac": mac, "args": p["args"], "ticket": nonce, "by": by, **bound})
                return None
        try:
            refused = self._when_free(once)
        except self._DUPLICATE:
            raise TicketRefused("this ticket was already decided") from None
        if refused is not None:
            raise refused
        extra = {k: v for k, v in p.items() if k not in ("tool", "args", "mac", "exp")}
        return {"run_id": row["run_id"], "tool": p["tool"], "args": p["args"], "decision": decision, "by": by, **extra}
