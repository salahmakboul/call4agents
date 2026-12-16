// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Salah Eddine Makboul
//
// The run record: one append-only SQLite table, the same file format as the Python kit's ledger.py, so
// one record can be used by both kits. Entries are never updated or deleted.
//   tool_intent    written BEFORE a side effect runs (one per effect and attempt: a UNIQUE index)
//   tool_done      written right after it returns (payload = the recorded result)
//   tool_error / tool_abandoned / tool_retry_same_key / late_result
//   approval       an HMAC over (tool, canonical arguments), signed with a local secret
//   denial         a "no" for exact arguments; cancels earlier approvals for them
//   approval_used  one approval spent by one effect (UNIQUE: a "yes" is used once)
//   effect_approved  which approval an effect spent
//   run_stopped    written by the Python kit's c4a.stop(run_id) (key = run_id); run_reopened by c4a.reopen(run_id).
//                  This kit honours them: nothing new starts in a stopped run, and a yes from before the
//                  latest stop never admits anything (it cannot write them itself yet).

import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import { closeSync, existsSync, fsyncSync, linkSync, mkdirSync, openSync, readFileSync, unlinkSync, writeSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { DatabaseSync, type SQLInputValue } from "node:sqlite";

import { canonical } from "./canonical.js";

export const SCHEMA = `CREATE TABLE IF NOT EXISTS entries (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    payload TEXT,
    t REAL NOT NULL
)`;
export const SCHEMA_VERSION = 1;

export class LedgerError extends Error {}
LedgerError.prototype.name = "LedgerError";

/** Fields a Python "yes" may carry that its signature covers (the Python kit's BOUND): an expiry time and a
 * tool version. A row with a changed, added or removed one no longer matches. */
export const BOUND = ["exp", "version"] as const;

/** The run was stopped (the Python kit's c4a.stop) and not reopened: nothing new may start in it. Nothing ran
 * and nothing was recorded. A finished action still returns its recorded result; an action in doubt can still be
 * resolved. Every "yes" given before the stop stays void, also after c4a.reopen. */
export class RunStopped extends Error {
  readonly runId: string;
  readonly stop: Entry;
  constructor(runId: string, what: string, stop: Entry) {
    const p = stop.payload ?? {};
    const who = p.by ? ` by ${JSON.stringify(p.by)}` : "";
    const why = p.reason ? ` (${p.reason})` : "";
    super(`run ${JSON.stringify(runId)} was stopped${who}${why} at row ${stop.seq}; ${what} was refused. `
      + "c4a.reopen(run_id) (Python) to go on in this run: yeses given before the stop stay void");
    this.runId = runId;
    this.stop = stop;
  }
}
RunStopped.prototype.name = "RunStopped";

export interface Entry {
  seq: number;
  run_id: string;
  kind: string;
  key: string;
  payload: any;
  t: number;
}

const NETWORK_FS = new Set(["nfs", "nfs4", "cifs", "smbfs", "smb3", "9p", "fuse.sshfs", "afpfs"]);

/** SQLite's write-ahead log needs shared memory on ONE machine; on a network drive locking can break
 * silently. Windows: UNC shares. Linux: the mount type in /proc/mounts. Other systems: not detected. */
export function onNetworkDrive(folder: string, mounts?: string): boolean {
  const full = resolve(folder);
  if (mounts === undefined && process.platform === "win32") return full.startsWith("\\\\");
  if (mounts === undefined) {
    if (process.platform !== "linux") return false;
    try {
      mounts = readFileSync("/proc/mounts", "utf8");
    } catch {
      return false;
    }
  }
  const p = full.replace(/\\/g, "/");
  let best = ["", ""];
  for (const line of mounts.split("\n")) {
    const m = line.split(/\s+/);
    if (m.length > 2 && (p === m[1] || p.startsWith(m[1].replace(/\/+$/, "") + "/")) && m[1].length > best[0].length) {
      best = [m[1], m[2]];
    }
  }
  return NETWORK_FS.has(best[1]);
}

function sleepSync(ms: number): void {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

/** JSON.parse that keeps whole numbers above 2**53 exact (as BigInt), where Node gives the source text. */
function parseJson(text: string): any {
  return JSON.parse(text, function (this: unknown, _k: string, v: unknown, ctx?: { source?: string }) {
    if (typeof v === "number" && Number.isInteger(v) && !Number.isSafeInteger(v) && ctx?.source && /^-?\d+$/.test(ctx.source)) {
      return BigInt(ctx.source);
    }
    return v;
  } as (this: unknown, key: string, value: unknown) => unknown);
}

export function isDuplicate(err: unknown): boolean {
  const e = err as { errcode?: number; message?: string };
  return e?.errcode === 2067 || e?.errcode === 1555 || /UNIQUE constraint failed/.test(String(e?.message ?? ""));
}

export interface LedgerOptions {
  path?: string;
  secret?: string | Uint8Array;
  oldSecrets?: (string | Uint8Array)[];
  allowNetworkDrive?: boolean;
}

function bytes(s: string | Uint8Array): Buffer {
  return typeof s === "string" ? Buffer.from(s, "utf8") : Buffer.from(s);
}

export class Ledger {
  readonly path: string;
  readonly secret: Buffer;
  readonly oldSecrets: Buffer[];
  private db: DatabaseSync;
  private inAdmission = false;

  constructor(options: LedgerOptions = {}) {
    this.path = options.path ?? ".c4a/ledger.sqlite";
    if (!options.allowNetworkDrive && onNetworkDrive(dirname(resolve(this.path)))) {
      throw new LedgerError(`${this.path} is on a network drive: SQLite locking is not reliable there, so once-only `
        + "cannot be guaranteed. Put the run record on a local disk (or pass allowNetworkDrive: true if you know the drive is safe).");
    }
    mkdirSync(dirname(resolve(this.path)), { recursive: true });
    try {
      this.db = new DatabaseSync(this.path);
      this.setupWhenFree();
    } catch (exc) {
      if (exc instanceof LedgerError) throw exc;
      throw new LedgerError(`${this.path} is not a usable Call4Agents run record (${(exc as Error).message}). `
        + "Point init() at a new file or at an existing run record.");
    }
    this.secret = options.secret !== undefined ? bytes(options.secret) : this.loadSecret();
    if (this.secret.length === 0) {
      throw new LedgerError("the approval secret is empty; pass at least 16 random bytes (or let the kit create one)");
    }
    if (this.secret.length < 16) {
      process.emitWarning("the approval secret is shorter than 16 bytes: fine for tests, too weak for production");
    }
    const envOld = process.env.C4A_OLD_SECRETS ?? "";
    this.oldSecrets = [...(options.oldSecrets ?? []).map(bytes), ...envOld.split(",").filter(Boolean).map((x) => Buffer.from(x, "utf8"))];
  }

  close(): void {
    try {
      this.db.close();
    } catch {
      /* already closed */
    }
  }

  /** Processes that open a new record together can get "database is locked" at once: a wait, not a broken record. */
  private setupWhenFree(patience = 30_000): void {
    const deadline = Date.now() + patience;
    for (;;) {
      try {
        this.setup();
        return;
      } catch (exc) {
        const text = String((exc as Error).message);
        if (!(text.includes("locked") || text.includes("busy")) || Date.now() > deadline) throw exc;
        sleepSync(50);
      }
    }
  }

  /** SQLite can answer "database is locked" at once, without waiting for its busy timeout, on some lock
   * paths (seen on Windows with 20 writers in the Python kit, Fix 18). A refused write changed nothing (its
   * transaction rolled back), so it is tried again for up to `patience` ms, then raised. Other errors: at once. */
  private whenFree<T>(fn: () => T, patience = 30_000): T {
    const deadline = Date.now() + patience;
    let delay = 10;
    for (;;) {
      try {
        return fn();
      } catch (exc) {
        const text = String((exc as Error)?.message ?? "");
        if (Date.now() > deadline || !(text.includes("locked") || text.includes("busy"))) throw exc;
        sleepSync(delay);
        delay = Math.min(delay * 2, 200);
      }
    }
  }

  private setup(): void {
    this.db.exec("PRAGMA busy_timeout = 30000");
    // Switching the mode needs a lock that SQLite's busy timeout does not wait for: only switch when needed.
    const mode = this.db.prepare("PRAGMA journal_mode").get() as { journal_mode: string };
    if (String(mode.journal_mode).toLowerCase() !== "wal") this.db.exec("PRAGMA journal_mode=WAL");
    this.db.exec("PRAGMA synchronous=FULL");            // an entry that returned is on disk before the effect runs
    this.db.exec("PRAGMA journal_size_limit=1048576");
    this.db.exec("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)");
    this.db.prepare("INSERT OR IGNORE INTO meta (k, v) VALUES ('schema_version', ?)").run(String(SCHEMA_VERSION));
    const found = Number((this.db.prepare("SELECT v FROM meta WHERE k = 'schema_version'").get() as { v: string }).v);
    if (found > SCHEMA_VERSION) {
      throw new LedgerError(`${this.path} was written by a newer Call4Agents (format ${found}, this kit reads up to `
        + `${SCHEMA_VERSION}). Upgrade call4agents; never downgrade a run record.`);
    }
    this.db.exec(SCHEMA);
    this.db.exec("CREATE INDEX IF NOT EXISTS by_key ON entries(kind, key)");
    // Only ONE intent per (effect, attempt): two callers can never both start the same effect.
    this.db.exec("CREATE UNIQUE INDEX IF NOT EXISTS one_intent ON entries(key) WHERE kind = 'tool_intent'");
    // Each "yes" is spent by ONE action: a deliberate second identical action needs a new "yes".
    this.db.exec("CREATE UNIQUE INDEX IF NOT EXISTS one_use ON entries(key) WHERE kind = 'approval_used'");
    // Each approval ticket is decided once (tickets are not ported yet; the index keeps the format the same).
    this.db.exec("CREATE UNIQUE INDEX IF NOT EXISTS one_decision ON entries(key) WHERE kind = 'ticket_decided'");
  }

  private loadSecret(): Buffer {
    const env = process.env.C4A_SECRET;
    if (env) return Buffer.from(env, "utf8");
    const p = join(dirname(resolve(this.path)), "secret");
    if (!existsSync(p)) {
      // Write the full secret to a private temp file, then hard-link it into place: the link either creates
      // `secret` complete or fails because another process won. A reader never sees a half-written secret.
      const tmp = join(dirname(p), `.secret.${process.pid}.${randomBytes(4).toString("hex")}`);
      const fd = openSync(tmp, "wx", 0o600);
      try {
        writeSync(fd, randomBytes(32));
        fsyncSync(fd);
      } finally {
        closeSync(fd);
      }
      try {
        linkSync(tmp, p);
      } catch (exc) {
        if ((exc as NodeJS.ErrnoException).code !== "EEXIST") throw exc;   // another process created it first
      } finally {
        unlinkSync(tmp);
      }
    }
    const data = readFileSync(p);
    if (data.length < 16) {
      throw new LedgerError(`${p} is shorter than 16 bytes; delete it to create a new secret `
        + "(approvals signed with the old one then stop counting)");
    }
    return data;
  }

  // ------------------------------------------------------------ append / read
  append(runId: string, kind: string, key: string, payload: unknown = null): number {
    if (this.inAdmission) return this.insert(runId, kind, key, payload);
    return this.whenFree(() => this.insert(runId, kind, key, payload));
  }

  private insert(runId: string, kind: string, key: string, payload: unknown): number {
    const text = payload === null || payload === undefined ? null : canonical(payload);
    const r = this.db.prepare("INSERT INTO entries (run_id, kind, key, payload, t) VALUES (?, ?, ?, ?, ?)")
      .run(runId, kind, key, text, Date.now() / 1000);
    return Number(r.lastInsertRowid);
  }

  /** Atomically record an intent. true = this caller owns the effect; false = someone already does. */
  claim(runId: string, key: string, payload: unknown = null): boolean {
    try {
      return this.admission(() => {
        this.refuseIfStopped(runId, effectOf(key), key);     // K43: same transaction as the intent
        this.append(runId, "tool_intent", key, payload);
        return true;
      });
    } catch (exc) {
      if (isDuplicate(exc)) return false;
      throw exc;
    }
  }

  /** The latest run_stopped row of this run if no run_reopened came after it, else null. */
  stopped(runId: string): Entry | null {
    const stop = this.latest("run_stopped", runId);
    if (stop === null) return null;
    const again = this.latest("run_reopened", runId);
    return again === null || again.seq < stop.seq ? stop : null;
  }

  /** seq of the latest stop of this run (reopened or not), 0 if none: a yes at or before it is void. */
  cutoff(runId: string): number {
    return this.latest("run_stopped", runId)?.seq ?? 0;
  }

  /** Throws RunStopped if this admission would START something in a stopped run (no result yet and no intent for
   * this attempt). A finished action, or an attempt already admitted, is not refused. */
  private refuseIfStopped(runId: string, effect: string, key: string): void {
    const stop = this.stopped(runId);
    if (stop === null || this.latest("tool_done", effect) !== null || this.latest("tool_intent", key) !== null) return;
    throw new RunStopped(runId, "a new action", stop);
  }

  /** Run fn in one write transaction, taken before any read (BEGIN IMMEDIATE). */
  private admission<T>(fn: () => T): T {
    return this.whenFree(() => {
      this.db.exec("BEGIN IMMEDIATE");          // lock before reading: a read-to-write upgrade can fail under contention
      this.inAdmission = true;
      let value: T;
      try {
        value = fn();
        this.db.exec("COMMIT");
      } catch (exc) {
        try {
          this.db.exec("ROLLBACK");
        } catch {
          /* COMMIT may have ended it already */
        }
        throw exc;
      } finally {
        this.inAdmission = false;
      }
      return value;
    });
  }

  /** Close attempt `attempt` of `effect` ONCE: write `kind` (tool_abandoned or tool_retry_same_key) in one
   * transaction. false if another caller already closed this attempt or a newer attempt exists: then that
   * caller owns the next try, and this one must not start another (two callers giving up the same attempt
   * each started a new one: two payments, Fix 17 of the Python kit). */
  giveUp(runId: string, effect: string, attempt: number, kind = "tool_abandoned", payload: Record<string, unknown> = {}): boolean {
    return this.admission(() => {
      for (const k of ["tool_abandoned", "tool_retry_same_key"]) {
        for (const e of this.entriesForKey(effect, k)) {
          if (e.payload?.attempt === attempt) return false;
        }
      }
      if (this.latest("tool_intent", `${effect}#${attempt + 1}`) !== null) return false;
      this.append(runId, kind, effect, { ...payload, attempt });
      return true;
    });
  }

  /** 1 + the newest attempt that was closed (given up or resent). Counting rows instead let two callers that
   * closed the same attempt pick two different next attempts, so both ran (Fix 17). */
  nextAttempt(effect: string): number {
    let newest = 0;
    for (const k of ["tool_abandoned", "tool_retry_same_key"]) {
      for (const e of this.entriesForKey(effect, k)) {
        const a = e.payload?.attempt;
        if (Number.isInteger(a) && a > newest) newest = a;
      }
    }
    return 1 + newest;
  }

  /** One transaction for a live "yes" and its intent: true owns it, false already claimed, null needs approval.
   * No application code runs until the transaction has committed. */
  claimApproved(runId: string, tool: string, args: unknown, effect: string, key: string, payload: unknown = null): boolean | null {
    try {
      return this.admission(() => {
        if (this.latest("tool_done", effect) !== null) return false;
        const spent = this.latest("effect_approved", effect);
        const denied = Math.max(0, ...this.matching(runId, tool, args, "denial"));
        const expires = this.approvals(runId, tool, args);
        const approvals = [...expires.keys()];
        if (spent !== null) {
          if (denied > spent.seq || !approvals.includes(spent.payload.approval)) return null;
        }
        if (this.latest("tool_intent", key) !== null) return false;
        this.refuseIfStopped(runId, effect, key);       // K43: a stopped run starts nothing new
        if (spent === null) {
          let found = false;
          const now = Date.now() / 1000;
          const voidUpTo = Math.max(denied, this.cutoff(runId));   // K43: a yes from before a stop is void
          for (const seq of approvals) {
            const usedKey = `${runId}\x00${tool}\x00${seq}`;
            if (seq <= voidUpTo || this.latest("approval_used", usedKey) !== null) continue;
            const exp = expires.get(seq);
            if (exp !== undefined && now > exp) continue;  // expired: it can no longer admit a NEW action
            this.append(runId, "approval_used", usedKey, { effect });
            this.append(runId, "effect_approved", effect, { approval: seq });
            found = true;
            break;
          }
          if (!found) return null;
        }
        this.append(runId, "tool_intent", key, payload);
        return true;
      });
    } catch (exc) {
      if (isDuplicate(exc)) return false;
      throw exc;
    }
  }

  firstIntentTime(baseKey: string): number | null {
    const row = this.db.prepare("SELECT MIN(t) AS t FROM entries WHERE kind = 'tool_intent' AND key LIKE ?")
      .get(baseKey + "#%") as { t: number | null } | undefined;
    return row && row.t !== null ? row.t : null;
  }

  count(kind: string, key: string): number {
    const row = this.db.prepare("SELECT COUNT(*) AS n FROM entries WHERE kind = ? AND key = ?").get(kind, key) as { n: number };
    return Number(row.n);
  }

  latest(kind: string, key: string): Entry | null {
    const row = this.db.prepare("SELECT seq, run_id, kind, key, payload, t FROM entries WHERE kind = ? AND key = ? "
      + "ORDER BY seq DESC LIMIT 1").get(kind, key) as Record<string, SQLInputValue> | undefined;
    return row ? this.entry(row) : null;
  }

  private entry(row: Record<string, SQLInputValue>): Entry {
    let payload: unknown = null;
    if (row.payload !== null) {
      try {
        payload = parseJson(String(row.payload));
      } catch (exc) {
        throw new LedgerError(`row ${row.seq} of ${this.path} is damaged (its payload is not valid JSON: ${(exc as Error).message}). `
          + "The record was edited by hand or corrupted.");
      }
    }
    return { seq: Number(row.seq), run_id: String(row.run_id), kind: String(row.kind), key: String(row.key), payload, t: Number(row.t) };
  }

  entriesForKey(key: string, kind?: string): Entry[] {
    const sql = "SELECT seq, run_id, kind, key, payload, t FROM entries WHERE key = ?" + (kind ? " AND kind = ?" : "") + " ORDER BY seq";
    const rows = (kind ? this.db.prepare(sql).all(key, kind) : this.db.prepare(sql).all(key)) as Record<string, SQLInputValue>[];
    return rows.map((r) => this.entry(r));
  }

  entries(runId?: string): Entry[] {
    const sql = "SELECT seq, run_id, kind, key, payload, t FROM entries" + (runId ? " WHERE run_id = ?" : "") + " ORDER BY seq";
    const rows = (runId ? this.db.prepare(sql).all(runId) : this.db.prepare(sql).all()) as Record<string, SQLInputValue>[];
    return rows.map((r) => this.entry(r));
  }

  // ------------------------------------------------------------ approvals
  /** HMAC over (tool, arguments) and the BOUND fields a yes carries, exactly as the Python kit signs: with none
   * of them the text signed is the plain (tool, arguments) one. */
  sign(tool: string, args: unknown, key?: Buffer, bound?: Record<string, unknown>): string {
    const extra = bound && Object.keys(bound).length ? `\x00${canonical(bound)}` : "";
    return createHmac("sha256", key ?? this.secret).update(`${tool}\x00${canonical(args)}${extra}`, "utf8").digest("hex");
  }

  /** A "yes" (no expiry: this kit does not set one yet). RunStopped if the run is stopped (nothing written). */
  recordApproval(runId: string, tool: string, args: unknown): string {
    const mac = this.sign(tool, args);
    this.admission(() => {
      const stop = this.stopped(runId);
      if (stop !== null) throw new RunStopped(runId, "a yes", stop);
      this.append(runId, "approval", `${runId}\x00${tool}`, { mac, args });
    });
    return mac;
  }

  /** A "no" for exactly these arguments: it cancels every earlier "yes" for them. */
  recordDenial(runId: string, tool: string, args: unknown): string {
    const mac = this.sign(tool, args);
    this.append(runId, "denial", `${runId}\x00${tool}`, { mac, args });
    return mac;
  }

  /** seq of every entry of this kind whose MAC matches THESE exact arguments (current or old secrets). */
  matching(runId: string, tool: string, args: unknown, kind: string): number[] {
    return this.signed(runId, tool, args, kind).map(([seq]) => seq);
  }

  /** [seq, payload] of every row of `kind` whose MAC matches these exact arguments and the BOUND fields the row
   * carries (current or old secrets). */
  private signed(runId: string, tool: string, args: unknown, kind: string): [number, any][] {
    const rows = this.db.prepare("SELECT seq, payload FROM entries WHERE kind = ? AND key = ? ORDER BY seq")
      .all(kind, `${runId}\x00${tool}`) as { seq: number; payload: string | null }[];
    const out: [number, any][] = [];
    for (const r of rows) {
      if (!r.payload) continue;
      const p = parseJson(r.payload);
      const bound: Record<string, unknown> = {};
      for (const f of BOUND) if (p && f in p) bound[f] = p[f];
      const mac = Buffer.from(String(p?.mac ?? ""), "utf8");
      const keys = [this.secret, ...this.oldSecrets];
      const wants = keys.map((k) => Buffer.from(this.sign(tool, args, k, bound), "utf8"));
      // Python signs a whole-second expiry as 1765912345.0; JSON.parse makes it 1765912345, which canonical() writes
      // without ".0". Rows written before Python stopped making whole-second expiries (0.9) still match this way.
      if (typeof bound.exp === "number" && Number.isInteger(bound.exp)) {
        const extra = canonical(bound).replace(/"exp":(-?\d+)(?=[,}])/, '"exp":$1.0');
        for (const k of keys) {
          wants.push(Buffer.from(createHmac("sha256", k).update(`${tool}\x00${canonical(args)}\x00${extra}`, "utf8")
            .digest("hex"), "utf8"));
        }
      }
      if (wants.some((w) => w.length === mac.length && timingSafeEqual(w, mac))) out.push([Number(r.seq), p]);
    }
    return out;
  }

  /** seq -> expiry time (seconds) or undefined, of every "yes" for exactly these arguments. A yes bound to a
   * tool version never matches here: this kit's tools have no version (fail closed, as for a changed version). */
  approvals(runId: string, tool: string, args: unknown): Map<number, number | undefined> {
    const out = new Map<number, number | undefined>();
    for (const [seq, p] of this.signed(runId, tool, args, "approval")) {
      if (p.version !== undefined && p.version !== null) continue;
      out.set(seq, typeof p.exp === "number" ? p.exp : undefined);
    }
    return out;
  }

  /** True only if an approval matches THESE exact arguments and no later "no" cancelled it. (Whether it is unused,
   * unexpired and after the latest stop is the admission's job.) */
  approved(runId: string, tool: string, args: unknown): boolean {
    const denied = Math.max(0, ...this.matching(runId, tool, args, "denial"));
    return [...this.approvals(runId, tool, args).keys()].some((seq) => seq > denied);
  }
}

/** The effect an attempt key belongs to ("<effect>#<attempt>"). */
function effectOf(key: string): string {
  const i = key.lastIndexOf("#");
  return i < 0 ? key : key.slice(0, i);
}
