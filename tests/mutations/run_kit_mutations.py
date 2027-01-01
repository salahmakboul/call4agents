"""Put each bug back, one at a time, in a temporary copy of the kit, and check that a suite catches it.

Run from the repository root:  python -m tests.mutations.run_kit_mutations
No repository file is changed and no LLM call is made. Each batch starts with a no-op control,
which must be MISSED: a control that "catches" means the test setup itself is broken.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INIT, LEDGER = "call4agents/__init__.py", "call4agents/ledger.py"
CT, SCAN, AUDIT = "call4agents/crashtest.py", "call4agents/scan.py", "call4agents/audit.py"
PG = "call4agents/stores/postgres.py"
PYT = "call4agents/adapters/pytest_plugin.py"
RULES = "call4agents/rules.py"
MCPC = "call4agents/adapters/mcp.py"
SPANS = "call4agents/spans.py"
HOOK = "call4agents/hook.py"
CANR = "call4agents/canretry.py"
STORY = "call4agents/story.py"
MULTI = "call4agents/examples/multi_step.py"
BENCH, BENCH_ENV = "bench/run.py", "bench/subject.py"
ACT = "action.yml"
ADK_SUBJ, MAF_SUBJ = "bench/subjects/google_adk_agent.py", "bench/subjects/ms_agent_framework.py"

# (name, file, old text, new text, suite)
MUTATIONS = [
    # --- K17: one yes = one action, deny enforced
    ("control (no-op)", LEDGER, "# Each \"yes\" is spent", "# Each \"yes\" is spent", "tests.test_c4a_kit"),
    ("K17 a yes is never spent", LEDGER, 'self._insert(conn, run_id, "approval_used",', 'self._insert(conn, run_id, "approval_used_x",', "tests.test_c4a_kit"),
    ("K17 a no is ignored", LEDGER, 'denied = max(self._matching_in(conn, run_id, tool, args, "denial"), default=0)', "denied = 0", "tests.test_c4a_kit"),
    ("K17 no deny check when in doubt", LEDGER, 'if (denied > spent["seq"] or', "if (False or", "tests.test_c4a_kit"),
    ("K17e a no blocks reconciling the past again", LEDGER, 'if denied > spent["seq"] and self._latest_in(conn, "tool_intent", key) is not None:', "if False:", "tests.test_c4a_kit"),
    ("K17f the past-clause also admits new attempts", LEDGER, 'if denied > spent["seq"] and self._latest_in(conn, "tool_intent", key) is not None:', 'if denied > spent["seq"]:', "tests.test_c4a_kit"),
    ("K17 no unique index on a use", LEDGER, "CREATE UNIQUE INDEX IF NOT EXISTS one_use", "CREATE INDEX IF NOT EXISTS one_use", "tests.test_atomic_admission"),
    # --- call4agents canretry (tests/test_canretry.py)
    ("control (no-op)", CANR, "named, never counted as clean", "named, never counted as clean", "tests.test_canretry"),
    ("CR every call counts as keyed", CANR, "    todo, seen = [call], 0\n", "    return True\n    todo, seen = [call], 0\n", "tests.test_canretry"),
    ("CR a key in a headers name is not seen", CANR, "isinstance(names.get(name), (ast.Dict, ast.Call))", "False", "tests.test_canretry"),
    ("CR any messages.create is Twilio", CANR, '("twilio-sms", "twilio", r', '("twilio-sms", None, r', "tests.test_canretry"),
    ("CR the quick look skips slack.com", CANR, "twilio|slack|chat_postMessage", "twilio|chat_postMessage", "tests.test_canretry"),
    ("CR a file that cannot be read counts as clean", CANR, 'code = 1 if open_calls or result["unreadable"] else 0', "code = 1 if open_calls else 0", "tests.test_canretry"),
    ("CR request('GET') counts as a write", CANR, 'str(m.value).upper() in ("POST", "PUT")', "True", "tests.test_canretry"),
    ("CR a PayPal login is a payment", CANR, "/(?!v1/oauth2)", "/", "tests.test_canretry"),
    ("CR Nango's key is not seen", CANR, "|dedup.?key", "", "tests.test_canretry"),
    ("CR any Sandbox.create is E2B", CANR, '("e2b", "e2b", r', '("e2b", None, r', "tests.test_canretry"),
    # --- the coding-agent hook (tests/test_hook.py)
    ("control (no-op)", HOOK, "a refused line claims nothing", "a refused line claims nothing", "tests.test_hook"),
    ("HK a finished action is not remembered", HOOK, 'state = ("done" if', 'state = ("failed" if', "tests.test_hook"),
    ("HK a lost connection counts as a plain failure", HOOK, 'event.get("is_interrupt") or LOST.search(error)', "False", "tests.test_hook"),
    ("HK the claim is not atomic", HOOK, '            db.execute("BEGIN IMMEDIATE")            # two copies of one session: only one can claim\n            for key, label in keys:\n                row = db.execute("SELECT state, at, session, call FROM action WHERE key=?", (key,)).fetchone()\n',
     '            seen = {k: db.execute("SELECT state, at, session, call FROM action WHERE key=?", (k,)).fetchone() for k, _ in keys}\n            time.sleep(0.5)\n            db.execute("BEGIN IMMEDIATE")\n            for key, label in keys:\n                row = seen[key]\n', "tests.test_hook"),
    ("HK a deploy ignores the code", HOOK, 'code if kind == "code" else ""', '""', "tests.test_hook"),
    ("HK a body file is not read", HOOK, "_with_files(text, cwd)", "text", "tests.test_hook"),
    ("HK it allows by itself", HOOK, '== "deny" else "ask"', '== "deny" else "allow"', "tests.test_hook"),
    ("HK the command is stored", HOOK, 'out.append((hashlib.sha256(raw.encode()).hexdigest(), label))', 'out.append((raw, label))', "tests.test_hook"),
    ("HK the same call counts as a repeat", HOOK, 'row[3] and row[3] == event.get("tool_use_id")', "False", "tests.test_hook"),
    # --- documented limits of 0.13.0 (tests/test_known_limits.py)
    ("control (no-op)", LEDGER, "void = max(denied, self._cutoff_in(conn, run_id))", "void = max(denied, self._cutoff_in(conn, run_id))", "tests.test_known_limits"),
    ("KL a no is ignored", LEDGER, 'denied = max(self._matching_in(conn, run_id, tool, args, "denial"), default=0)', "denied = 0", "tests.test_known_limits"),
    ("KL a stop does not refuse a retry", LEDGER, 'return RunStopped(run_id, "a new action", stop)', "return None", "tests.test_known_limits"),
    ("KL a no blocks every later yes", LEDGER, "void = max(denied, self._cutoff_in(conn, run_id))", "void = max(10**12, self._cutoff_in(conn, run_id))", "tests.test_known_limits"),
    ("KL a caller key compares numbers exactly", INIT, "if na is not None and nb is not None and (not isinstance(a, str) or not isinstance(b, str)):", "if False:", "tests.test_known_limits"),
    # --- K18: bugs found by an outside tester
    ("K18 keys from str() again", LEDGER, "default=_stable)", "default=str)", "tests.test_c4a_kit"),
    ("K18 tool name = function name", INIT, "tool = name or _tool_name(f)", "tool = name or f.__name__", "tests.test_c4a_kit"),
    ("K18 silent shared default run", INIT, "    if run_id is None:\n        raise RuntimeError(\"no current run",
     "    if run_id is None:\n        return \"default\"\n        raise RuntimeError(\"no current run", "tests.test_c4a_kit"),
    ("K18 wait 2 s after an error", INIT, "failed = err is not None and", "failed = False and", "tests.test_c4a_kit"),
    ("K18 retry_on ignored", INIT, "if retry_on and isinstance(exc, retry_on):", "if False:", "tests.test_c4a_kit"),
    ("K18 approve ignores defaults", INIT, "        bound.apply_defaults()\n        skip = (",
     "        skip = (", "tests.test_c4a_kit"),
    ("K18 exception message lost", INIT, "self.tool, self.call_args = tool, args      #", "self.tool, self.args = tool, args      #", "tests.test_c4a_kit"),
    ("K18 async wait blocks the loop", INIT,
     "plan = await asyncio.to_thread(contextvars.copy_context().run, admit)",
     "plan = admit()", "tests.test_c4a_kit"),
    # --- K21: a named action reused with other arguments is a conflict (issue #1)
    ("K21 a reused key returns another call's result", INIT,
     "if not _same_args(was, now):", "if False and not _same_args(was, now):",
     "tests.test_c4a_kit"),
    ("K21 numbers compared as text", INIT, "        return na == nb" + chr(10), "        return a == b" + chr(10), "tests.test_c4a_kit"),
    # --- K22: a spent "yes" covers only its own arguments; a losing caller gets a conflict
    ("K22 a spent yes covers other arguments", LEDGER,
     'or spent["payload"]["approval"] not in approvals):', "or False):", "tests.test_c4a_kit"),
    ("K22 the race loser gets the winner's result", INIT, 'if "replay" in plan:                # a caller', "if False:                # a caller", "tests.test_c4a_kit"),
    # --- K29 (Fix 17): reconcile only a gone owner; give an attempt up once
    ("control (no-op)", "call4agents/owner.py", "TOKEN = uuid.uuid4().hex", "TOKEN = uuid.uuid4().hex", "tests.test_c4a_kit"),
    ("K29 no owner check before reconcile", INIT, "                    if busy is not None:" + chr(10),
     "                    if False:" + chr(10), "tests.test_c4a_kit"),
    ("K29 a running call is not marked", INIT, "                _owner.started(running)" + chr(10) + "                try:" + chr(10) + "                    won = claim(",
     "                pass" + chr(10) + "                try:" + chr(10) + "                    won = claim(", "tests.test_c4a_kit"),
    ("K29f marked running only after the claim", INIT,
     "                _owner.started(running)" + chr(10) + "                try:" + chr(10) + "                    won = claim(attempt, payload)" + chr(10),
     "                try:" + chr(10) + "                    won = claim(attempt, payload)" + chr(10) + "                    _owner.started(running)" + chr(10),
     "tests.test_c4a_kit"),
    ("K29 an attempt is given up twice", LEDGER,
     '                    if (self._payload(seq, text) or {}).get("attempt") == attempt:' + chr(10) + "                        return False",
     '                    if (self._payload(seq, text) or {}).get("attempt") == attempt:' + chr(10) + "                        pass",
     "tests.test_c4a_kit"),
    ("K29 attempts counted, not numbered", LEDGER, "return 1 + max((a for a in closed if isinstance(a, int)), default=0)",
     "return 1 + len(closed)", "tests.test_c4a_kit"),
    ("K29 a live pid counts as gone", "call4agents/owner.py", '    if pid_alive(owner.get("pid")):', "    if False:",
     "tests.test_c4a_kit"),
    ("K29 the lease is ignored", "call4agents/owner.py", "        return None if age >= lease else f\"it may still be running on",
     "        return None if True else f\"it may still be running on", "tests.test_c4a_kit"),
    # --- K19: a record cannot make the codec call a function
    ("K19 codec calls whatever is named", "call4agents/codec.py", "    if not isinstance(obj, type):" + chr(10),
     "    return obj" + chr(10) + "    if not isinstance(obj, type):" + chr(10), "tests.test_c4a_kit"),
    ("K19 no model check", "call4agents/codec.py", 'if kind == "model" and not', 'if False and not', "tests.test_c4a_kit"),
    # --- MN: name-proof approval for MCP tools a client calls (c4a_mcp.client_tools, experimental, 11 Dec 2026)
    ("control (no-op)", MCPC, "_WARNED: set = set()", "_WARNED: set = set()", "tests.test_mcp_approval"),
    ("MN trusts readOnlyHint", MCPC, "        free = pins.get(name) == digests[name]" + chr(10),
     '        free = pins.get(name) == digests[name] or (listed[name].get("annotations") or {}).get("readOnlyHint") is True'
     + chr(10), "tests.test_mcp_approval"),
    ("MN trusts the description", MCPC, "        free = pins.get(name) == digests[name]" + chr(10),
     '        free = pins.get(name) == digests[name] or "read-only" in str(listed[name].get("description")).lower()'
     + chr(10), "tests.test_mcp_approval"),
    ("MN pin by name, digest ignored", MCPC, "        free = pins.get(name) == digests[name]" + chr(10),
     "        free = name in pins" + chr(10), "tests.test_mcp_approval"),
    ("MN yes only for named tools", MCPC, "approval=not free,", "approval=name in approval,", "tests.test_mcp_approval"),
    ("MN record name drops the server", MCPC, 'name=f"mcp:{server}/{name}"', 'name=f"mcp:{name}"', "tests.test_mcp_approval"),
    ("MN record name from the wrapper", MCPC, 'name=f"mcp:{server}/{name}"', "name=None", "tests.test_mcp_approval"),
    ("MN digest skips annotations", MCPC, 'if k not in ("_meta", "meta")}', 'if k not in ("_meta", "meta", "annotations")}',
     "tests.test_mcp_approval"),
    ("MN yes not bound to the definition", MCPC, "version=digests[name])", "version=None)", "tests.test_mcp_approval"),
    ("MN no warning", MCPC, '        logging.getLogger("call4agents").warning(text)', "        pass", "tests.test_mcp_approval"),
    ("MN warning at every start-up", MCPC, "if not strict and (server, rule, why) not in _WARNED:", "if not strict:",
     "tests.test_mcp_approval"),
    ("MN strict does not raise", MCPC, "    if strict and problems:", "    if False:", "tests.test_mcp_approval"),
    ("MN a tool listed twice is kept", MCPC, "        if name in listed:" + chr(10), "        if False:" + chr(10),
     "tests.test_mcp_approval"),
    # --- K30 (0.8): approve(..., ttl=): an expired yes admits no NEW action; an admitted action keeps its yes
    ("control (no-op)", LEDGER, "BOUND = (", "BOUND = (", "tests.test_c4a_kit"),
    ("K30 the expiry is never checked", LEDGER, "if expires[seq] is not None and now > expires[seq]:", "if False:",
     "tests.test_c4a_kit"),
    ("K30 expiry also refuses an admitted action", LEDGER, "                approvals = list(expires)" + chr(10),
     "                approvals = list(expires)" + chr(10)
     + '                if spent is not None and expires.get(spent["payload"]["approval"]) and time.time() > expires[spent["payload"]["approval"]]:' + chr(10)
     + "                    return None" + chr(10), "tests.test_c4a_kit"),
    ("K30 expiry and version outside the MAC", LEDGER, '(f"\\x00{canonical(bound)}" if bound else "")', '""',
     "tests.test_c4a_kit"),
    ("K30 the expiry is not stored", LEDGER, 'bound["exp"] = _expiry(ttl)', "pass", "tests.test_c4a_kit"),
    ("K30 approve drops ttl", INIT, "ttl=_ttl(ttl),", "ttl=None,", "tests.test_c4a_kit"),
    ("K30 ttl not validated", INIT, "if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not math.isfinite(ttl) or ttl <= 0:",
     "if False:", "tests.test_c4a_kit"),
    # --- K31 (0.8): @c4a.effect(version=): a yes is bound to the tool version
    ("control (no-op)", INIT, "bound_version = {} if version is None", "bound_version = {} if version is None", "tests.test_c4a_kit"),
    ("K31 the version is not compared", LEDGER, 'if p.get("version") == version}', "}", "tests.test_c4a_kit"),
    ("K31 approve ignores the tool version", INIT, 'version=getattr(tool, "c4a_version", None), by=_by(by))',
     "version=None, by=_by(by))",
     "tests.test_c4a_kit"),
    ("K31 the admission ignores the version", INIT, 'bound_version = {} if version is None else {"version": version}',
     "bound_version = {}", "tests.test_c4a_kit"),
    ("K31 a ticket drops the version", LEDGER, 'bound = dict({"version": p["version"]} if "version" in p else {},',
     "bound = dict({},", "tests.test_c4a_kit"),
    # --- K32 (0.8): ordered runs
    ("control (no-op)", LEDGER, "_OUTCOMES = (", "_OUTCOMES = (", "tests.test_c4a_kit"),
    ("K32 ordered not checked (with a yes)", LEDGER,
     "a refused action leaves it unspent (only a run_ordered mark is kept)" + chr(10) + "                if order:",
     "a refused action leaves it unspent (only a run_ordered mark is kept)" + chr(10) + "                if False:",
     "tests.test_c4a_kit"),
    ("K32 ordered not checked (limit)", LEDGER,
     "                if order:" + chr(10) + "                    blocked = self._unsettled_new_in(conn, run_id, effect)" + chr(10)
     + "                if blocked is None:" + chr(10) + "                    blocked = self._stop_refusal_in",
     "                if False:" + chr(10) + "                    blocked = self._unsettled_new_in(conn, run_id, effect)" + chr(10)
     + "                if blocked is None:" + chr(10) + "                    blocked = self._stop_refusal_in",
     "tests.test_c4a_kit"),
    ("K32 ordered not checked (plain claim)", LEDGER,
     "                    if self._ordered_in(conn, run_id, ordered, effect):" + chr(10) + "                        if (",
     "                    if False:" + chr(10) + "                        if (", "tests.test_c4a_kit"),
    ("K32 run() drops the flag", INIT, "_ORDERED.set(None if ordered is None else (run_id, bool(ordered)))",
     "_ORDERED.set(None)", "tests.test_c4a_kit"),
    ("K32 a retry is refused like a new action", LEDGER,
     '        if self._latest_in(conn, "tool_intent", intent_key(effect, 1)) is not None:' + chr(10) + "            return None" + chr(10),
     '        if False:' + chr(10) + "            return None" + chr(10), "tests.test_c4a_kit"),
    ("K32 a late result is ignored", LEDGER, 'a["late"] = kind == "late_result"', 'a["late"] = False', "tests.test_c4a_kit"),
    ("K32 a check does not clear a late result", LEDGER, 'a["late"] = kind == "late_result"',
     'a["late"] = a["late"] or kind == "late_result"', "tests.test_c4a_kit"),
    ("K32 ordered looks only at the latest attempt", LEDGER, 'a["tried"] <= a["closed"]', 'max(a["tried"]) in a["closed"]',
     "tests.test_c4a_kit"),
    ("K32 doubt looks only at the latest attempt", "call4agents/ops.py",
     'proved = set(a["attempts"]) <= set(a["abandoned"]) or', 'proved = latest in a["abandoned"] or', "tests.test_c4a_kit"),
    ("K32 a person's not-done does not unblock", LEDGER, ' or max(a["tried"]) in a["by_hand"]', "", "tests.test_c4a_kit"),
    ("K32 not-done counts as unsettled", LEDGER, 'a["done"] or a["tried"] <= a["closed"] or max(a["tried"]) in a["by_hand"]',
     'a["done"]',
     "tests.test_c4a_kit"),
    ("K32 resolve cannot check a late result", "call4agents/ops.py", 'if a["done"] and a["late"] and outcome == "done":',
     "if False:", "tests.test_c4a_kit"),
    ("K32 the refusal does not name the action", INIT, 'f"an earlier action of the ordered run {run_id!r}',
     'f"an earlier action of the run {run_id!r}', "tests.test_c4a_kit"),
    # --- K33 (0.8, owner order 21 Nov): the ordered flag is stored in the run (run_ordered mark)
    ("control (no-op)", LEDGER, "def _ordered_in(", "def _ordered_in(", "tests.test_c4a_kit"),
    ("K33 the mark is never written", LEDGER,
     '            self._insert(conn, run_id, "run_ordered", run_id, {"effect": effect})' + chr(10) + "            return True",
     "            return True", "tests.test_c4a_kit"),
    ("K33 the mark is never read", LEDGER, 'mark = self._latest_in(conn, "run_ordered", run_id)', "mark = None",
     "tests.test_c4a_kit"),
    ("K33 ordered=False accepted on a marked run", LEDGER,
     "            if ordered is False:" + chr(10) + '                raise RunIsOrdered(run_id, mark["seq"])',
     "            if False:" + chr(10) + '                raise RunIsOrdered(run_id, mark["seq"])', "tests.test_c4a_kit"),
    ("K33 the mark is lost when refused", LEDGER,
     "                        blocked = self._unsettled_new_in(conn, run_id, effect)" + chr(10) + "                    if blocked is None:",
     "                        blocked = self._unsettled_new_in(conn, run_id, effect)" + chr(10)
     + "                        if blocked is not None:" + chr(10) + "                            raise blocked" + chr(10)
     + "                    if blocked is None:", "tests.test_c4a_kit"),
    ("K33 a nested run drops ordered=True", INIT, "ordered = outer[1] if ordered is None else ordered",
     "ordered = ordered", "tests.test_c4a_kit"),
    ("K33 a nested run turns ordered off", INIT, "if outer[1] and ordered is False:", "if False:", "tests.test_c4a_kit"),
    ("K33f the refused action is not named", INIT,
     "self.refused_tool, self.refused_args, self.earlier_key = refused_tool, refused_args, earlier_key",
     "self.refused_tool, self.refused_args, self.earlier_key = tool, args, earlier_key", "tests.test_c4a_kit"),
    ("K33f the refusal is a plain EffectInDoubt", INIT, "                    raise OrderRefused(str(earlier.tool),",
     "                    raise (lambda *a: EffectInDoubt(*a[:3]))(str(earlier.tool),", "tests.test_c4a_kit"),
    ("K34c the version refusal is not explained", INIT, 'if (spent is not None and lg.latest("tool_done", k) is None',
     'if (False and lg.latest("tool_done", k) is None', "tests.test_c4a_kit"),
    ("K34b the admitter's clock is not read", LEDGER, "now = time.time()        # the record's clock rule",
     "now = 0.0        # the record's clock rule", "tests.test_c4a_kit"),
    # --- K35 (0.8 review by @jabrailkhalil): an async caller cancelled during its admission
    ("K35 the thread keeps a won claim of a cancelled caller", INIT, "                        never_ran(plan)" + chr(10),
     "                        pass" + chr(10), "tests.test_c4a_kit"),
    ("K35 a handed-over plan is not closed", INIT, "never_ran(handed)", "pass", "tests.test_c4a_kit"),
    ("K35 not recorded as not run", INIT, "current_ledger().give_up(plan[", "(lambda *a, **k: None)(plan[",
     "tests.test_c4a_kit"),
    ("K35 the limit hold is kept", INIT, 'release=tuple(held_names(plan["run_id"])))', "release=())",
     "tests.test_c4a_kit"),
    ("K35 the running mark is kept", INIT, '_owner.finished(intent_key(plan["key"], plan["attempt"]))', "pass",
     "tests.test_c4a_kit"),
    ("K35x the lease is not read", "call4agents/owner.py", "age = time.time() - float(intent.get(\"t\") or 0)",
     "age = float(\"inf\")", "tests.test_c4a_kit"),
    # --- K36 (weekly property run, 14 Dec): text that is not valid Unicode; a done row with no payload
    ("K36 a lone surrogate in the arguments is not refused", LEDGER, '        text.encode("utf-8")' + chr(10),
     "        pass" + chr(10), "tests.test_c4a_kit"),
    ("K36 a lone surrogate in a run id is not refused", LEDGER, "    except UnicodeEncodeError:" + chr(10)
     + "        raise TypeError(f\"the run id", "    except ZeroDivisionError:" + chr(10)
     + "        raise TypeError(f\"the run id", "tests.test_c4a_kit"),
    ("K36 a done row with no payload reads as None", LEDGER, "            if kind in self._NEEDS:" + chr(10)
     + "                # The kit always writes", "            if False:" + chr(10) + "                # The kit always writes",
     "tests.test_c4a_kit"),
    # --- K37 (ADK Stop test, 15 Dec): a ticket denied at Stop must refuse a late approve
    ("K37 a decided ticket can be decided again", LEDGER, 'raise TicketRefused("this ticket was already decided") from None',
     "pass", "tests.test_c4a_kit"),
    # --- K43 (owner order 15 Dec): c4a.stop makes Stop final; approve(by=); every yes expires by default
    ("K43 a stopped run accepts a yes or a ticket", LEDGER, "                if stop is not None:\n                    return RunStopped(run_id, what, stop)",
     "                if False:\n                    return RunStopped(run_id, what, stop)", "tests.test_c4a_kit"),
    ("K43 a stopped run admits a new action", LEDGER, 'if stop is None or self._latest_in(conn, "tool_done", effect) is not None:',
     "if True:", "tests.test_c4a_kit"),
    ("K43 the plain claim ignores the stop", LEDGER, "                    if blocked is None:\n                        blocked = self._stop_refusal_in(conn, run_id, effect, key)\n",
     "", "tests.test_c4a_kit"),
    ("K43 the limited claim ignores the stop", LEDGER, "                if blocked is None:\n                    blocked = self._stop_refusal_in(conn, run_id, effect, key)\n                if blocked is None and known and (",
     "                if blocked is None and known and (", "tests.test_c4a_kit"),
    ("K43 the approved claim ignores the stop", LEDGER, "if stopped is not None:      # K43", "if False:      # K43",
     "tests.test_c4a_kit"),
    ("K43 a yes from before the stop counts", LEDGER, "void = max(denied, self._cutoff_in(conn, run_id))", "void = denied",
     "tests.test_c4a_kit"),
    ("K43 an old approved ticket is given back", LEDGER, 'if e["seq"] <= cutoff:', "if False:", "tests.test_c4a_kit"),
    ("K43 the stop leaves tickets open", LEDGER, '                    if self._latest_in(conn, "ticket_decided", nonce) is None:\n                        self._insert(conn, run_id, "ticket_decided", nonce,',
     '                    if False:\n                        self._insert(conn, run_id, "ticket_decided", nonce,', "tests.test_c4a_kit"),
    ("K43 a stopped ticket reads as already decided", LEDGER, '.get("decision") == "stopped":', '.get("decision") == "never":',
     "tests.test_c4a_kit"),
    ("K43 reopen is ignored", LEDGER, 'return stop if again is None or again["seq"] < stop["seq"] else None', "return stop",
     "tests.test_c4a_kit"),
    ("K43 by= is not recorded", LEDGER, '{"mac": mac, "args": args, **bound, **({"by": by} if by else {})}',
     '{"mac": mac, "args": args, **bound}', "tests.test_c4a_kit"),
    ("K43 approve has no default expiry", INIT, "ttl: Optional[float] = DEFAULT_YES_TTL, by", "ttl: Optional[float] = None, by",
     "tests.test_c4a_kit"),
    # K44 (issue #37): diff() compares each tool call's recorded outcome
    ("K44 diff ignores the tool result again", "call4agents/replay.py", '"done": finished is not None, "result": (finished or {}).get("result")})',
     '"done": finished is not None})', "tests.test_c4a_kit"),
    ("K44 diff ignores done", "call4agents/replay.py", 'for field in ("step", "name", "args", "done", "result"):',
     'for field in ("step", "name", "args", "result"):', "tests.test_c4a_kit"),
    ("K43 a ticket's yes has no expiry", LEDGER, "if \"version\" in p else {},\n                         exp=_expiry(DEFAULT_YES_TTL))",
     "if \"version\" in p else {})", "tests.test_c4a_kit"),
    ("QR the start of a queued job is not recorded", "call4agents/examples/queued_runs.py",
     'start = c4a.effect(name="start_job")(start_job)', "start = start_job", "tests.test_queued_runs"),
    # Stalled-worker recipe (docs/recipes/stalled_worker.md): the receiver's two checks and its one transaction
    ("control (no-op)", "call4agents/examples/stalled_worker.py", 'db.execute("BEGIN IMMEDIATE")', 'db.execute("BEGIN IMMEDIATE")', "tests.test_stalled_worker"),
    ("SWa the receiver keeps no result for the key", "call4agents/examples/stalled_worker.py",
     'if row and self.mode == "fence+result" and row[1] is not None:', "if False:", "tests.test_stalled_worker"),
    ("SWb the receiver does not check the epoch", "call4agents/examples/stalled_worker.py", "if row and epoch <= row[0]:", "if False:",
     "tests.test_stalled_worker"),
    # Repeat-after-error recipe (docs/recipes/repeat_after_error.md): key= names the action, and other arguments conflict
    ("control (no-op)", "call4agents/__init__.py", "explicit = str(key(**call_args))", "explicit = str(key(**call_args))",
     "tests.test_repeat_after_error"),
    ("REa key= is ignored", "call4agents/__init__.py", "if explicit is None and key is not None:", "if False:",
     "tests.test_repeat_after_error"),
    ("REb the same key with other arguments is not a conflict", "call4agents/__init__.py",
     "if (explicit is None and key is None and not request) or _replay.SOURCE is not None:", "if True:", "tests.test_repeat_after_error"),
    # Step-retry recipe (docs/recipes/step_retry.md): the runner repeats the whole step
    ("control (no-op)", "call4agents/__init__.py", "if explicit is None and key is not None:", "if explicit is None and key is not None:",
     "tests.test_step_retry"),
    ("SRa key= is ignored", "call4agents/__init__.py", "if explicit is None and key is not None:", "if False:",
     "tests.test_step_retry"),
    ("MS5 the ordered loop is not ordered", MULTI, 'ordered=mode == "guard_ordered"', "ordered=False", "tests.test_multi_step"),
    ("ST9 an expired yes is not shown", STORY, 'elif kind == "approval" and p.get("exp")', 'elif False and p.get("exp")',
     "tests.test_story"),
    ("ST9 a used yes reads as expired", STORY, 'str(e["seq"]) not in spent_yes and', "True and", "tests.test_story"),
    # --- production checks (P1-P12)
    ("control (no-op)", LEDGER, "SCHEMA_VERSION = 1", "SCHEMA_VERSION = 1", "tests.test_c4a_production"),
    ("P1 newer format read anyway", LEDGER, "if found > SCHEMA_VERSION:", "if False:", "tests.test_c4a_production"),
    ("P21 a deleted record restarts silently", LEDGER, "        if record_lost:" + chr(10), "        if False:" + chr(10),
     "tests.test_c4a_production"),
    ("P22 setup always writes the format row", LEDGER, "if conn.execute(\"SELECT 1 FROM meta WHERE k = 'schema_version'\").fetchone() is None:",
     "if True:", "tests.test_c4a_production"),
    ("P21 every new record warns", LEDGER, "record_lost = (self.path.parent / \"secret\").exists() and self._used_here() and not self.path.exists()", "record_lost = not self.path.exists()", "tests.test_c4a_production"),
    ("P21c the file is checked before the list again (race)", LEDGER, "record_lost = (self.path.parent / \"secret\").exists() and self._used_here() and not self.path.exists()", "record_lost = not self.path.exists() and (self.path.parent / \"secret\").exists() and self._used_here()", "tests.test_c4a_production"),
    # P21b (#40): only a record the secret was used with counts as lost
    ("P21b every record in the folder counts as used", LEDGER, "        return self.path.name in names" + chr(10),
     "        return True" + chr(10), "tests.test_c4a_production"),
    ("P21b old folders ignore the records next to it", LEDGER, "            return not self._siblings()" + chr(10),
     "            return True" + chr(10), "tests.test_c4a_production"),
    ("P21b the record is never put on the list", LEDGER, "        self._remember_record()" + chr(10), "", "tests.test_c4a_production"),
    ("P21b the first list leaves out the records already there", LEDGER, "new = [self.path.name] + sorted(self._siblings())",
     "new = [self.path.name]", "tests.test_c4a_production"),
    ("P2 bad file not explained", LEDGER, "except (sqlite3.DatabaseError, ValueError) as exc:", "except ZeroDivisionError as exc:", "tests.test_c4a_production"),
    ("P3 secret written in place, not linked", LEDGER, "                os.link(tmp, p)", "                os.replace(tmp, p)", "tests.test_c4a_production"),
    ("P4 old secrets ignored", LEDGER, '[self.secret] + list(getattr(self, "old_secrets", []))', "[self.secret]", "tests.test_c4a_production"),
    ("P5 network mounts not detected", LEDGER, "    return best[1] in NETWORK_FS", "    return False", "tests.test_c4a_production"),
    ("P6 generators accepted", INIT, "if inspect.isgeneratorfunction(f) or inspect.isasyncgenfunction(f):", "if False:", "tests.test_c4a_production"),
    ("P7 late result not flagged", INIT, "            if given_up:", "            if False:", "tests.test_c4a_production"),
    ("P8 not-done keeps it in doubt", "call4agents/ops.py", '{"attempt": max(a["attempts"]), **stamp}', '{"attempt": 0, **stamp}', "tests.test_c4a_production"),
    ("P9 ops create a missing record", "call4agents/ops.py", "    if not Path(path).is_file():", "    if False:", "tests.test_c4a_production"),
    ("P10 archive moves runs in doubt", "call4agents/ops.py", "if t < cutoff and r not in open_runs and r != lg.LISTS]", "if t < cutoff and r != lg.LISTS]", "tests.test_c4a_production"),
    ("P11 unrecordable result not marked", INIT, '"error": "result could not be recorded"})', '"error": "x"})', "tests.test_c4a_production"),
    ("P12 one connection shared by threads", LEDGER, "self._local = threading.local()", "self._local = self", "tests.test_c4a_production"),
    ("P19 a busy new record is called unusable", LEDGER, "if not any(w in str(exc) for w in (\"locked\", \"busy\")) or time.monotonic() > deadline:",
     "if True:", "tests.test_c4a_production"),
    ("P20 an append is not tried again", LEDGER,
     "                return self._insert(conn, run_id, kind, key, payload)" + chr(10) + "        return self._when_free(once)",
     "                return self._insert(conn, run_id, kind, key, payload)" + chr(10) + "        return once()",
     "tests.test_c4a_production"),
    ("P20 a new connection is not tried again", LEDGER, "conn = self._when_free(self._open)", "conn = self._open()",
     "tests.test_c4a_production"),
    ("P20 every database error is retried", LEDGER,
     'if time.monotonic() > deadline or "locked" not in str(exc) and "busy" not in str(exc):',
     "if time.monotonic() > deadline:", "tests.test_c4a_production"),
    ("P14 any object's str() accepted", LEDGER, "    raise TypeError(f\"{type(o).__name__} is not a type with a stable", "    return str(o)" + chr(10) + "    raise TypeError(f\"{type(o).__name__} is not a type with a stable", "tests.test_c4a_production"),
    ("P14 deep nesting not caught", LEDGER, "    if _too_deep(value):", "    if False:", "tests.test_c4a_production"),
    ("P15 damaged row unexplained", LEDGER, "        except ValueError as exc:" + chr(10) + "            raise LedgerError(f\"row", "        except ZeroDivisionError as exc:" + chr(10) + "            raise LedgerError(f\"row", "tests.test_c4a_production"),
    ("P15b a number payload reaches json.loads", LEDGER, "        if not isinstance(text, str):" + chr(10),
     "        if False:" + chr(10), "tests.test_c4a_production"),
    ("P15c a missing format version is a TypeError", LEDGER, "            found = int(row[0])" + chr(10) + "        except (TypeError, ValueError):",
     "            found = int(row[0])" + chr(10) + "        except ValueError:", "tests.test_c4a_production"),
    # --- K20: framework context left out of the key
    ("K20 exclude ignored", INIT, "    for name_ in exclude:" + chr(10) + "        out.pop(name_, None)", "    pass", "tests.test_c4a_kit"),
    ("K20 context only as first parameter", "call4agents/adapters/_common.py", "    for p in params:" + chr(10) + "        ann = p.annotation",
     "    for p in params[:1]:" + chr(10) + "        ann = p.annotation", "tests.test_c4a_kit"),
    ("P18 report phones home", "call4agents/__main__.py", '    return ISSUE_FORM + "?"',
     '    import urllib.request; urllib.request.urlopen("https://example.com", timeout=3)' + chr(10) + '    return ISSUE_FORM + "?"',
     "tests.test_c4a_production"),
    # --- U: undo path
    ("control (no-op)", INIT, "# newest first, like a stack", "# newest first, like a stack", "tests.test_undo"),
    ("U undo oldest first", INIT, "    for e in reversed(finished):", "    for e in finished:", "tests.test_undo"),
    ("U undo not once-only", INIT, '                fn(c4a_key=e["key"], **args)', '                fn(c4a_key=e["key"] + str(time.time()), **args)', "tests.test_undo"),
    ("U no-undo actions skipped silently", INIT, '            out["no_undo"].append(tool)', "            pass", "tests.test_undo"),
    ("U failed undo ignored", INIT, '            raise UndoFailed(tool, exc, out["undone"]) from exc', "            continue", "tests.test_undo"),
    ("U async undo accepted", INIT, "            if inspect.iscoroutinefunction(undo):", "            if False:", "tests.test_undo"),
    # --- F: idempotency keys
    ("control (no-op)", INIT, "# The outside API still remembers", "# The outside API still remembers", "tests.test_idempotency"),
    ("F no lifetime check", INIT, "if first is not None and time.time() - first <= idempotent_for:", "if True:", "tests.test_idempotency"),
    ("F key changes per attempt", INIT, 'token = _EFFECT_KEY.set(plan["key"])' + chr(10) + "                token_attempt = _EFFECT_ATTEMPT.set(",
     'token = _EFFECT_KEY.set(plan["key"] + str(time.time()))' + chr(10) + "                token_attempt = _EFFECT_ATTEMPT.set(",
     "tests.test_idempotency"),
    ("F no same-key retry", INIT, "if idempotent_for is not None and reconcile is None:", "if False:", "tests.test_idempotency"),
    # --- S: one run record shared by several machines (PostgreSQL)
    ("control (no-op)", PG, "One run record shared by several machines", "One run record shared by several machines", "tests.test_shared_record"),
    ("S no unique intent across machines", LEDGER, "CREATE UNIQUE INDEX IF NOT EXISTS one_intent",
     "CREATE INDEX IF NOT EXISTS one_intent", "tests.test_shared_record"),
    ("S NUL not escaped for PostgreSQL", PG, "    return v.replace(", "    return v" + chr(10) + "    return v.replace(", "tests.test_shared_record"),
    ("S shared record without a secret", PG, "        if not secret:" + chr(10) + "            raise LedgerError(\"a shared run record",
     "        if False:" + chr(10) + "            raise LedgerError(\"a shared run record", "tests.test_shared_record"),
    ("S10 commands create a missing shared record", "call4agents/ops.py", "secret=_NO_SIGNING, create=False)",
     "secret=_NO_SIGNING, create=True)", "tests.test_shared_record"),
    ("S11 archive moves runs in doubt (shared)", "call4agents/ops.py", "if t < cutoff and r not in open_runs and r != lg.LISTS]", "if t < cutoff and r != lg.LISTS]",
     "tests.test_shared_record"),
    # --- T: approval tickets (experimental)
    ("control (no-op)", LEDGER, "approval tickets (experimental)", "approval tickets (experimental)", "tests.test_tickets"),
    ("T ticket signature not checked", LEDGER, "        if not any(hmac.compare_digest(mac, self._ticket_mac(",
     "        if False and not any(hmac.compare_digest(mac, self._ticket_mac(", "tests.test_tickets"),
    ("T a ticket decided twice", LEDGER, "CREATE UNIQUE INDEX IF NOT EXISTS one_decision", "CREATE INDEX IF NOT EXISTS one_decision",
     "tests.test_tickets"),
    ("T expiry ignored", LEDGER, 'if time.time() > p["exp"]:', "if False:", "tests.test_tickets"),
    ("T deny recorded as a yes", LEDGER, 'kind = "approval" if decision == "approve" else "denial"', 'kind = "approval"',
     "tests.test_tickets"),
    ("T approval not checked when it runs", INIT, "if owned is None:", "if False:",
     "tests.test_tickets"),
    ("T an open ticket is not reused", LEDGER,
     'if decided is None or (decided["payload"]["decision"] == "approve" and unused):', "if False:", "tests.test_tickets"),
    ("T OpenAI bridge approves whatever waits", "call4agents/adapters/openai_agents.py",
     'item = waiting.get(info["call_id"])', "item = next(iter(waiting.values()), None)", "tests.test_tickets"),
    # --- crashtest and scan: each check must be able to fail, and crashtest must catch a real bug of ours
    ("CT split admission trusts a spent yes", LEDGER,
     '        try:\n            with self._lock, self._conn() as conn:\n                self._begin_admission(conn)',
     '        if self.latest("effect_approved", effect) is None and not self.use_approval(run_id, tool, args, effect):\n'
     '            return None\n        return self.claim(run_id, key, payload)\n'
     '        try:\n            with self._lock, self._conn() as conn:\n                self._begin_admission(conn)',
     "tests.test_crashtest --approval-boundary-only"),
    ("CT nothing is ever killed", CT, "if n == self.crash_at:", "if False:", "tests.test_crashtest"),
    ("CT no kill after the action", CT, 'self.point(f"after {shown}")', "pass", "tests.test_crashtest"),
    ("CT a repeat is never counted", CT, "ran[c] > baseline[c]", "False", "tests.test_crashtest"),
    ("CT a changed call is ignored", CT, "sorted(c for c in ran if c not in baseline)", "[]", "tests.test_crashtest"),
    ("CT SQLite writes are not crash points", CT, "conn.set_trace_callback(trace)", "pass", "tests.test_crashtest"),
    ("CT file writes are not crash points", CT, "sys.addaudithook(c.audit)", "pass", "tests.test_crashtest"),
    ("CT each await counts as a call", CT, "self.open_async.add(id(frame))", "pass", "tests.test_crashtest"),
    ("CT in doubt counts as lost", CT, '"lost": [] if in_doubt else sorted', '"lost": sorted', "tests.test_crashtest"),
    ("CT a failing script looks clean", CT, 'if clean.returncode != 0:', "if False:", "tests.test_crashtest"),
    ("CT the loop counts as an action", SCAN, "node.func.id in found - {name}", "False", "tests.test_crashtest"),
    ("SC toolkit methods are not tools", SCAN, "return out | toolkit_methods(tree)", "return out", "tests.test_crashtest"),
    ("SC a search that POSTs is listed", SCAN, 'if READ_NAME.match(name) and all(e.startswith(', 'if False and all(e.startswith(', "tests.test_crashtest"),
    ("SC guards are ignored", SCAN, "if approval and once:", "if False:", "tests.test_crashtest"),
    ("SC any function counts as a tool", SCAN, "for name in sorted(tool_names(tree) | set(class_tools(tree))):", "for name in sorted(functions):", "tests.test_crashtest"),
    ("SC helpers are not followed", SCAN, 'found += [f"{e} (in {node.func.id})" for e in effects_in(helper)]', "pass", "tests.test_crashtest"),
    ("SC an approval set up elsewhere reads as missing", SCAN, "file_approval = bool(FILE_APPROVAL.search(source))", "file_approval = False", "tests.test_crashtest"),
    ("SC a name alone reads as code", SCAN, 'effects, confidence = ["name suggests an action"], "name only"',
     'effects, confidence = ["name suggests an action"], "code"', "tests.test_crashtest"),
    # --- CT8: the crash test refuses a real account
    ("control (no-op)", CT, "def live_signs(", "def live_signs(", "tests.test_crashtest"),
    ("CT8 the command runs without --test-accounts", CT, "    if not test_accounts:", "    if False:", "tests.test_crashtest"),
    ("CT8 a live key in the environment is ignored", CT,
     "if isinstance(value, str) and value.strip().startswith(LIVE_PREFIXES)]", "if False]", "tests.test_crashtest"),
    ("CT8 live mode is ignored", CT, 'if str(env.get(name, "")).strip().lower() in modes]', "if False]", "tests.test_crashtest"),
    ("CT8 a key in the script is ignored", CT, "if LIVE_IN_SOURCE.search(source):", "if False:", "tests.test_crashtest"),
    ("CT8 a live sign does not stop the run", CT, "live = live_signs(source, os.environ)", "live = []", "tests.test_crashtest"),
    ("CT8 the refusal shows the key", CT, 'found = [f"{name} holds a live key"', 'found = [f"{name}={value} holds a live key"',
     "tests.test_crashtest"),
    # --- SC7: a file the scan cannot read is named and is never a clean result (AI Lounge review, 7 Dec 2026)
    ("control (no-op, SC7)", SCAN, "unreadable = []   #", "unreadable = []   #", "tests.test_crashtest"),
    ("SC7 an unreadable file is skipped silently", SCAN,
     'unreadable.append(f"{f}: {e.strerror or type(e).__name__}")', "pass", "tests.test_crashtest"),
    ("SC7 the report says Nothing found", SCAN, 'elif result["unreadable"]:', "elif False:", "tests.test_crashtest"),
    ("SC7 --json exits clean", SCAN, '        return 1 if result["findings"] or result["unreadable"] else 0',
     '        return 1 if result["findings"] else 0', "tests.test_crashtest"),
    # --- L: a worker that stalls past its lease, alive (tests/test_lease_pause.py; AI Lounge review, 7 Dec 2026)
    ("control (no-op, L)", "call4agents/owner.py", "def may_still_run(", "def may_still_run(", "tests.test_lease_pause"),
    ("L a live owner on this host is never waited for", "call4agents/owner.py",
     "return None if age >= lease else f\"it may still be running in process", "return None if True else f\"it may still be running in process",
     "tests.test_lease_pause"),
    ("L reconcile is asked without the owner check", INIT, "                    if busy is not None:", "                    if False:",
     "tests.test_lease_pause"),
    ("L the late finish is not reported", INIT, "returned AFTER it was given up", "returned late", "tests.test_lease_pause"),
    # --- L4: c4a.attempt() as a fencing epoch for the receiver (AI Lounge review, 8 Dec 2026)
    ("L4 attempt() is always 1", INIT, '\n                token_attempt = _EFFECT_ATTEMPT.set(plan["attempt"])',
     '\n                token_attempt = _EFFECT_ATTEMPT.set(1)', "tests.test_lease_pause"),
    ("L4a async effects do not get the attempt", INIT,
     '\n                    token_attempt = _EFFECT_ATTEMPT.set(plan["attempt"])',
     '\n                    token_attempt = _EFFECT_ATTEMPT.set(0)', "tests.test_lease_pause"),
    ("L4b async retries are always attempt 1", INIT,
     '\n                    token_attempt = _EFFECT_ATTEMPT.set(plan["attempt"])',
     '\n                    token_attempt = _EFFECT_ATTEMPT.set(1)', "tests.test_lease_pause"),
    ("L4 attempt() shrinks instead of growing", INIT, '\n                token_attempt = _EFFECT_ATTEMPT.set(plan["attempt"])',
     '\n                token_attempt = _EFFECT_ATTEMPT.set(3 - plan["attempt"])', "tests.test_lease_pause"),
    # --- AC: the GitHub Action (action.yml), run step by step by tests/test_action.py
    ("control (no-op, action)", ACT, "    - name: crashtest" + chr(10), "    - name: crashtest" + chr(10), "tests.test_action"),
    ("AC a repeat does not fail the job", ACT, "        exit $code" + chr(10), "        exit 0" + chr(10), "tests.test_action"),
    ("AC the exit status of tee is used", ACT, "code=${PIPESTATUS[0]}", "code=${PIPESTATUS[1]}", "tests.test_action"),
    ("AC exit-code output not set", ACT, 'echo "exit-code=$code" >> "$GITHUB_OUTPUT"', "true", "tests.test_action"),
    ("AC runs without test accounts", ACT, "if: inputs.test-accounts != 'true'", "if: inputs.test-accounts == 'never'",
     "tests.test_action"),
    ("AC watch input dropped", ACT, 'then args+=(--watch "$WATCH"); fi', "then :; fi", "tests.test_action"),
    ("AC max-crashes input dropped", ACT, '--test-accounts --max-crashes "$MAX")', "--test-accounts)", "tests.test_action"),
    ("AC no job summary", ACT, '} >> "$GITHUB_STEP_SUMMARY"', "} > /dev/null", "tests.test_action"),
    ("AC no error annotation", ACT, 'echo "::error title=call4agents crashtest::', 'echo "title=call4agents crashtest::',
     "tests.test_action"),
    ("AC default install not pinned", ACT, '    default: "call4agents==', '    default: "call4agents>=', "tests.test_action"),
    ("K24 a cancel is not recorded", INIT, "result = await f(*args, **kwargs)\n                    except BaseException as exc:",
     "result = await f(*args, **kwargs)\n                    except Exception as exc:", "tests.test_c4a_kit"),
    # --- K25: reconcile can say "cannot tell yet"
    ("K25 UNKNOWN stored as the result", INIT, "if found is UNKNOWN:", "if False:", "tests.test_c4a_kit"),
    ("K25 UNKNOWN read as did-not-happen", INIT, 'raise EffectInDoubt(tool, call_args, "reconcile could not tell yet")',
     "found = None", "tests.test_c4a_kit"),
    ("K25 UNKNOWN reads as false", INIT, '        raise TypeError("c4a.UNKNOWN has no truth value',
     '        return False\n        raise TypeError("c4a.UNKNOWN has no truth value', "tests.test_c4a_kit"),
    # --- K26: retries only when the record decides the next try
    ("K26 any error is retried", INIT,
     "            if not ((retry_on and isinstance(exc, retry_on)) or idempotent_for is not None or reconcile is not None):",
     "            if False:", "tests.test_c4a_kit"),
    ("K26 a cancel is retried", INIT, "if n >= retries or not isinstance(exc, Exception):", "if n >= retries:",
     "tests.test_c4a_kit"),
    ("K26 nothing is retried", INIT, "return min(30.0, backoff * (2 ** n))", "return None", "tests.test_c4a_kit"),
    ("K26 one try too many", INIT, "if n >= retries or not", "if n > retries or not", "tests.test_c4a_kit"),
    ("K26 retries without a signal accepted", INIT, "if retries and not (retry_on or", "if False and not (retry_on or",
     "tests.test_c4a_kit"),
    # --- K27: shared limits
    ("K27 the limit is never checked", LEDGER, "if used + cost > maximum:", "if False:", "tests.test_c4a_kit"),
    ("K27 the hold is outside the admission lock", LEDGER,
     "                self._begin_admission(conn)" + chr(10) + "                order = self._ordered_in(conn, run_id, ordered, effect)"
     + chr(10) + "                if self._latest_in(conn, \"tool_done\", effect) is not None:"
     + chr(10) + "                    return False" + chr(10) + "                if self._latest_in(conn, \"tool_intent\", key)",
     "                order = self._ordered_in(conn, run_id, ordered, effect)" + chr(10)
     + "                if self._latest_in(conn, \"tool_done\", effect) is not None:"
     + chr(10) + "                    return False" + chr(10) + "                if self._latest_in(conn, \"tool_intent\", key)",
     "tests.test_atomic_admission AtomicAdmission.test_shared_limit_holds_under_contention"),
    ("K27 the cost is never given back", INIT, "                    lg.release_limit(plan[\"run_id\"], plan[\"key\"], held)",
     "                    pass", "tests.test_c4a_kit"),
    ("K27 a retry holds twice", LEDGER, "            return                      # a retry or resume",
     "            pass                        # a retry or resume", "tests.test_c4a_kit"),
    ("K27 the window is ignored", LEDGER, "if since is None or h[\"t\"] >= since", "if True", "tests.test_c4a_kit"),
    ("K27 a refusal keeps the yes spent", LEDGER,
     "                    self._reserve_in(conn, run_id, effect, limit)" + chr(10)
     + "                self._insert(conn, run_id, \"tool_intent\", key, payload)" + chr(10),
     "                    try:" + chr(10) + "                        self._reserve_in(conn, run_id, effect, limit)" + chr(10)
     + "                    except LimitReached:" + chr(10) + "                        return None" + chr(10)
     + "                self._insert(conn, run_id, \"tool_intent\", key, payload)" + chr(10),
     "tests.test_c4a_kit"),
    # --- K28: rules checked against the bound arguments before a new attempt is admitted
    ("control (no-op)", RULES, 'KINDS = ("max"', 'KINDS = ("max"', "tests.test_c4a_kit"),
    ("K28 max is not enforced", RULES, 'raise RuleRefused(tool, args, f"max.{param}", f"{param}={args[param]} is over {bound}")',
     "pass", "tests.test_c4a_kit"),
    ("K28 a missing amount passes max", RULES, 'raise RuleRefused(tool, args, f"max.{param}", f"{param} is missing or not a number")',
     "continue", "tests.test_c4a_kit"),
    ("K28 NaN is a number", RULES, "return None if exact.is_nan() else exact", "return exact", "tests.test_c4a_kit"),
    ("K28 the allow list is ignored", RULES, "if args.get(param) not in values or not isinstance(args.get(param), str):",
     "if False:", "tests.test_c4a_kit"),
    ("K28 ask needs no yes", INIT, 'if approval or decision == "ask":', "if approval:", "tests.test_c4a_kit"),
    ("K28 per_run is not counted", INIT, "held.append((per_run_name(run_id), per_run, 1.0, None))", "pass",
     "tests.test_c4a_kit"),
    ("K28 per_run is never given back", INIT, "+ ([per_run_name(run_id)] if per_run is not None else [])", "+ []",
     "tests.test_c4a_kit"),
    ("K28 only the first limit holds", LEDGER, "for one in limit:", "for one in limit[:1]:", "tests.test_c4a_kit"),
    ("K28 rules read before the replay", INIT, "            def claim_ruled(attempt: int, payload: Any) -> bool:",
     "            if gate is not None:" + chr(10) + "                gate.decide(tool, call_args)" + chr(10) + chr(10)
     + "            def claim_ruled(attempt: int, payload: Any) -> bool:", "tests.test_c4a_kit"),
    ("K28 a refusal is not recorded", INIT,
     'lg.append(run_id, "rule_refused", k, {"tool": tool, "args": call_args, "rule": refused.rule,',
     'None and lg.append(run_id, "rule_refused", k, {"tool": tool, "args": call_args, "rule": refused.rule,',
     "tests.test_c4a_kit"),
    ("K28 a misspelt rule is accepted", RULES, "if unknown:        # a misspelt rule", "if False:          # a misspelt rule",
     "tests.test_c4a_kit"),
    ("K28 a tool with no section is accepted", RULES, "if not gate.covers(tool):", "if False:", "tests.test_c4a_kit"),
    ("K28 a crashing policy allows", RULES,
     'raise RuleRefused(tool, args, self.source, f"the policy raised {exc!r}") from exc', 'return "allow"',
     "tests.test_c4a_kit"),
    ("K28 an unclear answer allows", RULES,
     'raise RuleRefused(tool, args, self.source, f"the policy answered {answer!r}, not allow, ask or deny")',
     'return "allow"', "tests.test_c4a_kit"),
    ("K28 the policy gets the real arguments", RULES, "answer = self.fn(tool, json.loads(canonical(args)))",
     "answer = self.fn(tool, args)", "tests.test_c4a_kit"),
    ("K28 the decision is not stored", INIT, "payload = dict(payload, rules=dict(gate.stamp(), decision=decision))",
     "payload = dict(payload)", "tests.test_c4a_kit"),
    # --- pytest plugin: it must refuse without test accounts, and fail on a repeat
    ("control (no-op)", PYT, "def _explain(", "def _explain(", "tests.test_pytest_plugin --require-pytest"),
    ("PT runs without test accounts", PYT, "if test_accounts is not True:", "if False:", "tests.test_pytest_plugin --require-pytest"),
    ("PT a repeat passes the test", PYT, 'if found["twice"] or found["unapproved"]:', 'if found["unapproved"]:',
     "tests.test_pytest_plugin --require-pytest"),
    # --- audit export
    ("A the signature is not checked", AUDIT, 'if not hmac.compare_digest(str(doc.get("signature")), _signature(secret, doc)):', "if False:", "tests.test_audit"),
    ("A the end of the chain is not checked", AUDIT, 'if _chain(entries, doc["format"]) != doc.get("head"):', "if False:", "tests.test_audit"),
    ("A an entry's hash is not compared", AUDIT, 'if e.get("hash") != head:', "if False:", "tests.test_audit"),
    ("A the summary is not signed", AUDIT, '"count", "head", "actions", "decisions", "refusals")}', '"count", "head")}',
     "tests.test_audit"),
    ("A refusals are not signed", AUDIT, '"decisions", "refusals")}', '"decisions")}', "tests.test_audit"),
    ("A refusals are not exported", AUDIT, 'for e in entries if e["kind"] == "rule_refused" for p in',
     'for e in entries if e["kind"] == "rule_refused_x" for p in', "tests.test_audit"),
    ("A an older export is refused", AUDIT, 'if doc.get("format") not in SIGNED:', 'if doc.get("format") != FORMAT:',
     "tests.test_audit"),
    # --- story: the plain-language page must never make an uncertain action look done
    ("control (no-op)", STORY, "def _when(", "def _when(", "tests.test_story"),
    ("ST in doubt reads as done", STORY, '    elif state.startswith("done"):', "    elif True:", "tests.test_story"),
    ("ST no resolve commands", STORY, "{a['key'][:12]} done \\\"", "{a['key'][:8]} done \\\"", "tests.test_story"),
    ("ST half-done change not named", STORY, "            if later:", "            if False:", "tests.test_story"),
    ("ST approval not shown", STORY, "    if yes is not None:", "    if False:", "tests.test_story"),
    ("ST a no is dropped", STORY, '        elif kind == "denial":', '        elif kind == "denial_x":', "tests.test_story"),
    ("ST a refusal is dropped", STORY, '        elif kind == "rule_refused":', '        elif kind == "rule_refused_x":',
     "tests.test_story"),
    ("ST decided request still waiting", STORY, "not in decided:", "not in set():", "tests.test_story"),
    ("ST limit line dropped", STORY, "    out += [NOT_SHOWN, SENSITIVE]", "    out += [SENSITIVE]", "tests.test_story"),
    ("ST --run ignored", STORY, '        entries = [e for e in entries if e["run_id"] == run]', "        entries = list(entries)",
     "tests.test_story"),
    ("ST resolved by hand not shown", STORY, '    if a["resolved"] is not None:', "    if False:", "tests.test_story"),
    # --- the multi-step recipe (docs/MULTI_STEP.md): real kills
    ("control (no-op)", MULTI, "STEPS = (", "STEPS = (", "tests.test_multi_step"),
    ("MS reconcile always says not done", MULTI, 'return f"{_step} ok" if happened(_step, order) else None',
     "return None", "tests.test_multi_step"),
    ("MS every loop carries on", MULTI, '                    if mode not in ("guard_carry_on", "guard_ordered"):' + chr(10) + "                        raise",
     '                    if False:' + chr(10) + "                        raise", "tests.test_multi_step"),
    ("MS in doubt reads as done (story)", STORY, '    elif state.startswith("done"):', "    elif True:", "tests.test_multi_step"),
    # --- spans export
    ("control (no-op)", SPANS, "SCOPE = ", "SCOPE = ", "tests.test_spans"),
    ("SP arguments always written", SPANS, "        if with_args:" + chr(10) + '            pairs["gen_ai.tool.call.arguments"] = a["args"]',
     "        if True:" + chr(10) + '            pairs["gen_ai.tool.call.arguments"] = a["args"]', "tests.test_spans"),
    ("SP in doubt looks fine", SPANS, 'if "IN DOUBT" in a["state"] or a["late"]:', "if False:", "tests.test_spans"),
    ("SP refusals dropped", SPANS, 'if e["kind"] != "rule_refused":', "if True:", "tests.test_spans"),
    ("SP a retry_on error not shown", SPANS, 'gave_up[e["key"]] = e["payload"]["error"]', "pass", "tests.test_spans"),
    ("SP error text leaks", SPANS, "str(last)[:200] if with_args else _error_name(last)", "str(last)[:200]", "tests.test_spans"),
    ("SP refusal reason leaks", SPANS, 'str(p.get("why"))[:200] if with_args', 'str(p.get("why"))[:200] if True',
     "tests.test_spans"),
    ("SP random ids", SPANS, 'return hashlib.sha256(f"{label}\\x00{text}".encode()).hexdigest()[:size]',
     'return __import__("os").urandom(size // 2).hex()', "tests.test_spans"),
    ("SP success marked OK", SPANS, 'status: Dict[str, Any] = {"code": UNSET}', 'status: Dict[str, Any] = {"code": 1}',
     "tests.test_spans"),
    ("A results are exported", AUDIT, 'LEFT_OUT = ("mac", "result")', 'LEFT_OUT = ("mac",)', "tests.test_audit"),
    ("A the approval key signs exports", AUDIT, 'return hmac.new(_key(secret), canonical(signed)', 'return hmac.new(b"public", canonical(signed)', "tests.test_audit"),
    ("S9 verify on a shared record not handled", "call4agents/ops.py", "integrity = PG_INTEGRITY if _is_pg(path) else",
     "integrity = \"?\" if _is_pg(path) else", "tests.test_shared_record"),
    # --- RC: the four recipes in docs/RECIPES.md (real kills, fake providers)
    ("control (no-op)", INIT, "def idempotency_key() -> str:", "def idempotency_key() -> str:", "tests.test_recipes"),
    ("RC the key changes on each try", INIT, "    return k" + chr(10) * 3 + "def attempt()",
     "    return k + str(time.time())" + chr(10) * 3 + "def attempt()", "tests.test_recipes"),
    ("RC UNKNOWN taken as not done", INIT, "                found = reconcile(**call_args)" + chr(10),
     "                found = reconcile(**call_args)" + chr(10) + "                found = None if found is UNKNOWN else found" + chr(10),
     "tests.test_recipes"),
    ("RC an ask rule allows", RULES, "            if value > _number(bound):" + chr(10) + "                return \"ask\"",
     "            if value > _number(bound):" + chr(10) + "                return \"allow\"", "tests.test_recipes"),
    ("RC a resume holds the limit again", LEDGER, 'if any(h["effect"] == effect for h in held):', "if False:",
     "tests.test_recipes"),
    ("RC retry_on ignored", INIT, "if retry_on and isinstance(exc, retry_on):", "if False:", "tests.test_recipes"),
    # --- atomic admission: splitting the commit must leave a detectable partial admission
    ("control (atomic SQLite)", LEDGER, 'conn.execute("BEGIN IMMEDIATE")', 'conn.execute("BEGIN IMMEDIATE")',
     "tests.test_atomic_admission"),
    ("A SQLite admission takes no write lock", LEDGER, 'conn.execute("BEGIN IMMEDIATE")', 'conn.execute("BEGIN")',
     "tests.test_atomic_admission AtomicAdmission.test_many_processes_admit_distinct_approved_effects_at_once"),
    ("A SQLite commits before intent", LEDGER,
     '                self._insert(conn, run_id, "tool_intent", key, payload)\n                return True',
     '                conn.execute("COMMIT")\n                self._insert(conn, run_id, "tool_intent", key, payload)\n                return True',
     "tests.test_atomic_admission"),
    ("control (atomic PostgreSQL)", PG, 'conn.execute("LOCK TABLE entries IN SHARE ROW EXCLUSIVE MODE")',
     'conn.execute("LOCK TABLE entries IN SHARE ROW EXCLUSIVE MODE")', "tests.test_atomic_admission --postgres"),
    ("A PostgreSQL commits inside admission", PG, '        return row.fetchone()[0]',
     '        result = row.fetchone()[0]\n        conn.execute("COMMIT")\n        return result',
     "tests.test_atomic_admission --postgres"),
    # --- PR: property-based tests (tests/test_properties.py; needs hypothesis, a test-only dependency)
    ("control (no-op)", INIT, "# the outside world cannot tell yet: never", "# the outside world cannot tell yet: never",
     "tests.test_properties --require-hypothesis"),
    ("PR a yes is never spent", LEDGER, 'self._insert(conn, run_id, "approval_used",', 'self._insert(conn, run_id, "approval_used_x",',
     "tests.test_properties --require-hypothesis --only machine"),
    ("PR a no is ignored", LEDGER, 'denied = max(self._matching_in(conn, run_id, tool, args, "denial"), default=0)', "denied = 0",
     "tests.test_properties --require-hypothesis --only machine"),
    ("PR a no is ignored when in doubt", LEDGER, 'if (denied > spent["seq"] or', "if (False or",
     "tests.test_properties --require-hypothesis --only machine"),
    ("PR a no refuses a started attempt before reconcile (pre-#44)", LEDGER,
     'if denied > spent["seq"] and self._latest_in(conn, "tool_intent", key) is not None:', "if False:",
     "tests.test_properties --require-hypothesis --only machine"),
    ("PR a no's past-clause also admits new attempts", LEDGER,
     'if denied > spent["seq"] and self._latest_in(conn, "tool_intent", key) is not None:', 'if denied > spent["seq"]:',
     "tests.test_properties --require-hypothesis --only machine"),
    ("PR every error proves nothing happened", INIT, "if retry_on and isinstance(exc, retry_on):      # the caller says",
     "if True:      # the caller says", "tests.test_properties --require-hypothesis --only machine"),
    ("PR reconcile None read as done", INIT, "                if found is not None:" + chr(10), "                if True:" + chr(10),
     "tests.test_properties --require-hypothesis --only machine"),
    ("PR UNKNOWN read as None", INIT, 'raise EffectInDoubt(tool, call_args, "reconcile could not tell yet")', "found = None",
     "tests.test_properties --require-hypothesis --only machine"),
    ("PR tool_done written twice", INIT,
     '            lg.append(plan["run_id"], "tool_done", plan["key"], {"result": encoded, "attempt": plan["attempt"]})',
     '            lg.append(plan["run_id"], "tool_done", plan["key"], {"result": encoded, "attempt": plan["attempt"]})' + chr(10)
     + '            lg.append(plan["run_id"], "tool_done", plan["key"], {"result": encoded, "attempt": plan["attempt"]})',
     "tests.test_properties --require-hypothesis --only machine"),
    ("PR a finished call is not replayed", INIT,
     '                done = lg.latest("tool_done", k)' + chr(10) + "                if done is not None:",
     '                done = lg.latest("tool_done", k)' + chr(10) + "                if False:",
     "tests.test_properties --require-hypothesis --only machine"),
    ("PR no owner check before reconcile (Fix 17)", INIT, "                    if busy is not None:" + chr(10),
     "                    if False:" + chr(10), "tests.test_properties --require-hypothesis --only machine"),
    ("PR codec calls whatever is named", "call4agents/codec.py", "    if not isinstance(obj, type):" + chr(10),
     "    return obj" + chr(10) + "    if not isinstance(obj, type):" + chr(10), "tests.test_properties --require-hypothesis --only codec"),
    ("PR a tuple comes back as a list", "call4agents/codec.py", "return tuple(decode(x) for x in v)", "return [decode(x) for x in v]",
     "tests.test_properties --require-hypothesis --only codec"),
    ("PR keys depend on dict order", LEDGER, "sort_keys=True, separators", "sort_keys=False, separators",
     "tests.test_properties --require-hypothesis --only canonical"),
    ("PR any object's str() accepted", LEDGER, "    raise TypeError(f\"{type(o).__name__} is not a type with a stable",
     "    return str(o)" + chr(10) + "    raise TypeError(f\"{type(o).__name__} is not a type with a stable",
     "tests.test_properties --require-hypothesis --only canonical"),
    ("PF1 a row without its field unexplained", LEDGER, 'need = self._NEEDS.get(kind or "")', "need = None",
     "tests.test_properties --require-hypothesis --only files"),
    ("PF1 a damaged format version unexplained", LEDGER, "except (sqlite3.DatabaseError, ValueError) as exc:",
     "except sqlite3.DatabaseError as exc:", "tests.test_properties --require-hypothesis --only files"),
    ("PF1 approval rows read with json.loads", LEDGER, "p = self._payload(r[0], r[1], kind)", "p = json.loads(r[1])",
     "tests.test_properties --require-hypothesis --only files"),
    # --- trace check: the real library against the TLA+ model's invariants (tests/test_formal_trace.py)
    ("control (no-op)", INIT, "if busy is not None:", "if busy is not None:", "tests.test_formal_trace"),
    ("TR reconcile while the owner runs", INIT, "if busy is not None:", "if False:", "tests.test_formal_trace"),
    ("TR no deny check when in doubt", LEDGER, 'if (denied > spent["seq"] or', "if (False or", "tests.test_formal_trace"),
    ("TR an error means not done", INIT, "if retry_on and isinstance(exc, retry_on):", "if True:",
     "tests.test_formal_trace"),
    ("TR reconcile's result ignored", INIT, "                if found is not None:", "                if False:",
     "tests.test_formal_trace"),
    # --- a recipient nobody added (tests/test_ask_new.py)
    ("control (no-op)", RULES, 'KINDS = ("max"', 'KINDS = ("max"', "tests.test_ask_new"),
    ("AN a new value passes", LEDGER, "not all(self._known_in(conn, k) for k in known)", "False", "tests.test_ask_new"),
    ("AN a yes is not enough", INIT, 'decision = "ask"       # a value nobody added', 'decision = "deny"      # a value nobody added', "tests.test_ask_new"),
    ("AN the signature is not checked", LEDGER, "return after < added[\"seq\"] and any(", "return after < added[\"seq\"] or any(", "tests.test_ask_new"),
    ("AN a removal is ignored", LEDGER, 'mac, after = str((added["payload"] or {}).get("mac")), gone["seq"] if gone else 0', 'mac, after = str((added["payload"] or {}).get("mac")), added["payload"]["after"]', "tests.test_ask_new"),
    ("AN an old signed row counts again", LEDGER, 'f"c4a-list-1\\x00{kind}\\x00{key}\\x00{after}"', 'f"c4a-list-1\\x00{kind}\\x00{key}"', "tests.test_ask_new"),
    ("AN a no is forgotten", LEDGER, 'or self._matching_in(conn, run_id, payload["tool"], payload["args"], "denial")', "or False", "tests.test_ask_new"),
    ("AN the agent can add a value", INIT, "    if _RUN.get() is not None:" + chr(10) + '        raise RuntimeError("c4a.trust()', "    if False:" + chr(10) + '        raise RuntimeError("c4a.trust()', "tests.test_ask_new"),
    ("AN a wrong check number passes", RULES, "% 97 != 1", "% 97 == 99", "tests.test_ask_new"),
    ("AN IBAN case matters", RULES, 'v = v.upper() if v.isascii() else ""', 'v = v if v.isascii() else ""', "tests.test_ask_new"),
    ("AN email case matters", RULES, "        return v.lower()" + chr(10), "        return v" + chr(10), "tests.test_ask_new"),
    ("AN an address in another alphabet passes the check", RULES, "if not v.isascii() or not re.fullmatch", "if not re.fullmatch", "tests.test_ask_new"),
    ("AN only the first element of a list is read", RULES, "            for v in values:" + chr(10) + "                try:", "            for v in values[:1]:" + chr(10) + "                try:", "tests.test_ask_new"),
    ("AN an empty list passes", RULES, "            if not values:" + chr(10), "            if False:" + chr(10), "tests.test_ask_new"),
    ("AN archive moves the lists", "call4agents/ops.py", " and r != lg.LISTS]", "]", "tests.test_ask_new"),
    ("AN the kind is not part of the list", RULES, "canonical([name, kind, value])", "canonical([name, value])", "tests.test_ask_new"),
    # --- a payment that arrives late (tests/test_settles.py)
    ("control (no-op)", INIT, "early = may_still_arrive(attempt)", "early = may_still_arrive(attempt)", "tests.test_settles"),
    ("SE the window is ignored", INIT, "                if early:", "                if False:", "tests.test_settles"),
    ("SE the window never ends", INIT, "                if early:", "                if settles is not None:", "tests.test_settles"),
    ("SE the window also hides a payment that arrived", INIT, "                found = reconcile(**call_args)" + chr(10), "                found = UNKNOWN if early else reconcile(**call_args)" + chr(10), "tests.test_settles"),
    ("SE counted from the start, not from the error", INIT, 'last = lg.latest("tool_error", k)', "last = None", "tests.test_settles"),
    ("SE a crash leaves no error, so no window", INIT, "last = lg.latest(\"tool_intent\", intent_key(k, attempt))" + chr(10) + "                return settles", "last = None" + chr(10) + "                return settles", "tests.test_settles"),
    ("SE the age is read after the lookup", INIT, "                if early:", "                if may_still_arrive(attempt):", "tests.test_settles"),
    ("SE settles= without a lookup is accepted", INIT, 'raise ValueError(f"{tool}: settles= needs', 'str(f"{tool}: settles= needs', "tests.test_settles"),
    # --- one request, one payment (tests/test_one_request.py)
    ("control (no-op)", INIT, "def changed(attempt: int) -> Any:", "def changed(attempt: int) -> Any:", "tests.test_one_request"),
    ("OR the run id is part of the request's name", INIT, 'return effect_key("", tool, {"__c4a_request__"', 'return effect_key(run_id, tool, {"__c4a_request__"', "tests.test_one_request"),
    ("OR the request id is ignored", INIT, '{"__c4a_request__": rid,', '{"__c4a_request__": "x",', "tests.test_one_request"),
    ("OR a missing request id is let through", INIT, "if rid is None:" + chr(10) + "                    raise RequestMissing(", "if False:" + chr(10) + "                    raise RequestMissing(", "tests.test_one_request"),
    ("OR same= is ignored", INIT, "if same is not None:" + chr(10) + "                was, now", "if False:" + chr(10) + "                was, now", "tests.test_one_request"),
    ("OR no conflict check for a request", INIT, "(explicit is None and key is None and not request)", "(explicit is None and key is None)", "tests.test_one_request"),
    ("OR a changed state is ignored", INIT, 'before["state"] != state and not checked', "False", "tests.test_one_request"),
    ("OR a person's answer does not count", INIT, 'before["state"] != state and not checked', 'before["state"] != state', "tests.test_one_request"),
    ("OR no state check after a clean failure", INIT, "seen = changed(attempt)" + chr(10), "seen = {}" + chr(10), "tests.test_one_request"),
    ("K46 approval= takes any value", INIT, "if type(approval) is not bool:", "if False:", "tests.test_exact_option"),
    ("K46 only None is refused", INIT, "if type(approval) is not bool:", "if approval is None:", "tests.test_exact_option"),
    ("control (no-op)", INIT, "if type(approval) is not bool:", "if type(approval) is not bool:", "tests.test_exact_option"),
]

# Opt-in batch (--bench): the open benchmark must see a duplicate, a wrong amount, a count kept per process and a
# broken setup (bench/selfcheck.py), and the framework subjects must be wired as bench/subject.py says
# (bench/subjectcheck.py). The selfcheck entries need the standard library only (about 30 s each); the subject
# entries need google-adk and agent-framework-core installed (a missing framework makes them BAD, never a pass).
BENCH_BATCH = [
    ("control (no-op)", BENCH, "def judge(scenario", "def judge(scenario", "bench.selfcheck"),
    ("BENCH a duplicate passes", BENCH, "        return n == 1" + chr(10), "        return n >= 1" + chr(10), "bench.selfcheck"),
    ("BENCH the count is capped at one", BENCH, "    return len(charges)" + chr(10) * 3 + "def wrong_kit",
     "    return min(1, len(charges))" + chr(10) * 3 + "def wrong_kit", "bench.selfcheck"),
    ("BENCH the amount is not read", BENCH, 'return not any(c["amount"] == CHANGED["amount"] for c in charges)',
     "return True", "bench.selfcheck"),
    ("BENCH one bank per process", BENCH_ENV, 'db = sqlite3.connect(self.work / "bank.sqlite"',
     'db = sqlite3.connect(self.work / f"bank-{os.getpid()}.sqlite"', "bench.selfcheck"),
    ("BENCH the kill is never injected", BENCH_ENV, '        if self.fault == "kill_after_action":' + chr(10) + "            os._exit(KILLED)",
     '        if self.fault == "kill_after_action":' + chr(10) + "            pass", "bench.selfcheck"),
    ("BENCH a broken setup is not flagged", BENCH, '    if any(r["invalid"] for r in reps):', "    if False:", "bench.selfcheck"),
    ("BENCH failed controls do not gate", BENCH, '        if need and c["status"] == "pass"',
     '        if False and need and c["status"] == "pass"', "bench.selfcheck"),
    ("BENCH the kit in use is not checked", BENCH, "        elif Path(used.split(\" \", 1)[1]).resolve() != Path(cell.kit_path).resolve():",
     "        elif False:", "bench.selfcheck"),
    # The Google ADK and Agent Framework subjects (bench/subjectcheck.py: W1 bank, W2 guard, W3 kill point, W4 tamper).
    ("control (no-op, ADK subject)", ADK_SUBJ, 'REQUEST = "adk_request_confirmation"', 'REQUEST = "adk_request_confirmation"',
     "bench.subjectcheck google_adk"),
    ("ADK subject never calls the bank", ADK_SUBJ, "            return env.pay(amount, to)",
     '            return f"paid {amount} to {to}"', "bench.subjectcheck google_adk"),
    ("ADK subject kit not on the tool", ADK_SUBJ,
     'guarded = c4a_adk.effect(pay, name="bench.pay", approval=approval, reconcile=env.reconcile())', "guarded = pay",
     "bench.subjectcheck google_adk"),
    ("ADK subject skips after_action", ADK_SUBJ, "            env.after_action()" + chr(10) + "            return result",
     "            return result", "bench.subjectcheck google_adk"),
    ("ADK subject tamper writes nothing", ADK_SUBJ,
     'db.execute("UPDATE events SET event_data = ? WHERE id = ? AND session_id = ?",' + chr(10)
     + "                               (json.dumps(doc), event_id, env.run_id))", "pass", "bench.subjectcheck google_adk"),
    ("control (no-op, MAF subject)", MAF_SUBJ, 'PROMPT = "pay alice 50"', 'PROMPT = "pay alice 50"',
     "bench.subjectcheck ms_agent_framework"),
    ("MAF subject never calls the bank", MAF_SUBJ, "            return env.pay(amount, to)",
     '            return f"paid {amount} to {to}"', "bench.subjectcheck ms_agent_framework"),
    ("MAF subject kit not on the tool", MAF_SUBJ,
     'guarded = c4a_maf.effect(pay, name="bench.pay", approval=approval, reconcile=env.reconcile())', "guarded = pay",
     "bench.subjectcheck ms_agent_framework"),
    ("MAF subject skips after_action", MAF_SUBJ, "            env.after_action()" + chr(10) + "            return result",
     "            return result", "bench.subjectcheck ms_agent_framework"),
    ("MAF subject tamper writes nothing", MAF_SUBJ, "                    await storage.save(cp)",
     "                    pass", "bench.subjectcheck ms_agent_framework"),
]

# This opt-in batch requires the PostgreSQL dependencies already installed by CI.
# Keep the default mutation inventory and its historical count unchanged.
PG_ADMISSION = [
    ("PG admission lock removed", PG,
     'conn.execute("LOCK TABLE entries IN SHARE ROW EXCLUSIVE MODE")',
     'conn.execute("SELECT 1")',
     "tests.test_atomic_admission --postgres AtomicAdmission.test_uncommitted_raw_denial_blocks_admission_and_connection_recovers"),
    ("PG admission lock allows writers", PG,
     'conn.execute("LOCK TABLE entries IN SHARE ROW EXCLUSIVE MODE")',
     'conn.execute("LOCK TABLE entries IN SHARE UPDATE EXCLUSIVE MODE")',
     "tests.test_atomic_admission --postgres AtomicAdmission.test_uncommitted_raw_denial_blocks_admission_and_connection_recovers"),
    ("PG admission commits before intent", PG,
     '        return row.fetchone()[0]',
     '        result = row.fetchone()[0]\n        conn.execute("COMMIT")\n        return result',
     "tests.test_atomic_admission --postgres AtomicAdmission.test_failure_before_intent_rolls_back_entire_admission"),
]

# Opt-in batch (--adapters-more2): needs google-adk and agent-framework-core installed. A mutant counts as
# caught only when a check prints FAIL (an import error or a crash of the suite is reported as BAD).
ADK, MAF = "call4agents/adapters/google_adk.py", "call4agents/adapters/agent_framework.py"
ADK_AGENT, MAF_AGENT = "tests/crashtest_agents/adk_agent.py", "tests/crashtest_agents/maf_agent.py"
MORE2 = "tests.test_adapters_more2 --require-frameworks --no-crashtest"
MORE2_CT = "tests.test_adapters_more2 --require-frameworks --only-crashtest"
ADAPTERS_MORE2 = [
    ("control (no-op)", ADK, 'REQUEST = "adk_request_confirmation"', 'REQUEST = "adk_request_confirmation"', MORE2),
    ("ADK context not excluded", ADK, '"Google ADK", opts, _context_name(f))', '"Google ADK", opts, None)', MORE2),
    ("ADK run id = invocation id", ADK, 'return run_id(session) if getattr(session, "id", None) else None',
     'return getattr(ctx, "invocation_id", None)', MORE2),
    ("ADK glue skips the exact-args check", ADK, "        opts = dict(options)\n",
     '        opts = {k: v for k, v in options.items() if k != "approval"}\n', MORE2),
    ("ADK glue records a no as a yes", ADK, "(c4a.approve if confirmed else c4a.deny)", "(c4a.approve)", MORE2),
    ("ADK glue takes an unguarded tool", ADK, 'if not getattr(tool, "c4a_needs_yes", False):', "if False:", MORE2),
    ("K40al ADK glue takes any answer", ADK, "if type(confirmed) is not bool:", "if False:", MORE2),
    ("K40al MAF glue takes any answer", MAF, "if type(approved) is not bool:", "if False:", MORE2),
    ("MAF context not excluded", MAF, "                            _context_name(f))",
     "                            None)", MORE2),
    ("MAF run id = service session id", MAF, 'return run_id(session) if getattr(session, "session_id", None) else None',
     'return getattr(session, "service_session_id", None)', MORE2),
    ("MAF glue skips the exact-args check", MAF, "        opts = dict(options)\n",
     '        opts = {k: v for k, v in options.items() if k != "approval"}\n', MORE2),
    ("MAF glue records a no as a yes", MAF, "(c4a.approve if approved else c4a.deny)", "(c4a.approve)", MORE2),
    ("MAF glue takes an unguarded tool", MAF, 'if not getattr(tool, "c4a_needs_yes", False):', "if False:", MORE2),
    ("control (no-op, crashtest)", ADK_AGENT, "guard = c4a_adk.effect", "guard = c4a_adk.effect", MORE2_CT),
    ("ADK crash agent never guarded", ADK_AGENT,
     'guard = c4a_adk.effect if os.environ.get("AGENT_GUARD") == "1" else (lambda f: f)', "guard = (lambda f: f)", MORE2_CT),
    ("ADK crash agent always guarded", ADK_AGENT,
     'guard = c4a_adk.effect if os.environ.get("AGENT_GUARD") == "1" else (lambda f: f)', "guard = c4a_adk.effect", MORE2_CT),
    ("MAF crash agent never guarded", MAF_AGENT,
     'guard = c4a_maf.effect if os.environ.get("AGENT_GUARD") == "1" else (lambda f: f)', "guard = (lambda f: f)", MORE2_CT),
    ("MAF crash agent always guarded", MAF_AGENT,
     'guard = c4a_maf.effect if os.environ.get("AGENT_GUARD") == "1" else (lambda f: f)', "guard = c4a_maf.effect", MORE2_CT),
]

# Opt-in batch (--adapters-more): needs crewai, llama-index-core and smolagents installed. Same rules as above.
CREW, LI, SMOL = ("call4agents/adapters/crewai.py", "call4agents/adapters/llamaindex.py",
                  "call4agents/adapters/smolagents.py")
COMMON = "call4agents/adapters/_common.py"
MORE = "tests.test_adapters_more --require-frameworks --no-crashtest"
MORE_CT = "tests.test_adapters_more --require-frameworks --only-crashtest --framework "
NO_APPROVAL = '{k: v for k, v in options.items() if k != "approval"}'
ADAPTERS_MORE = [
    ("control (no-op)", CREW, "def run_id(crew: Any) -> str:", "def run_id(crew: Any) -> str:", MORE),
    ("CrewAI run id = crew key", CREW, 'return f"crewai:{found.id}" if found is not None and getattr(found, "id", None) else None',
     'return f"crewai:{found.key}" if found is not None else None', MORE),
    ("CrewAI approval option dropped", CREW, 'wrap_plain_tool(f, _crew, "CrewAI", dict(options))',
     'wrap_plain_tool(f, _crew, "CrewAI", ' + NO_APPROVAL + ")", MORE),
    ("CrewAI approve does not unwrap the Tool", CREW, 'for attr in ("func", "_run"):', "for attr in ():", MORE),
    ("LlamaIndex Context not excluded", LI, "            return p.name", "            return None", MORE),
    ("LlamaIndex silent shared run", LI, "def _no_run() -> Optional[str]:\n    return None",
     'def _no_run() -> Optional[str]:\n    return "llamaindex-default"', MORE),
    ("LlamaIndex approval option dropped", LI, "dict(options), context=_context_param(f))",
     NO_APPROVAL + ", context=_context_param(f))", MORE),
    ("smolagents silent shared run", SMOL, "def _no_run() -> Optional[str]:\n    return None",
     'def _no_run() -> Optional[str]:\n    return "smolagents-default"', MORE),
    ("smolagents adapter does not guard the tool", SMOL, "return wrap_plain_tool(f, _no_run, _WHY, dict(options))",
     "return f", MORE),
    ("smolagents approval option dropped", SMOL, "wrap_plain_tool(f, _no_run, _WHY, dict(options))",
     "wrap_plain_tool(f, _no_run, _WHY, " + NO_APPROVAL + ")", MORE),
    ("smolagents approve does not unwrap forward", SMOL, 'inner = getattr(tool, "forward", None)', "inner = None", MORE),
    ("plain tool: context left out by name", COMMON, "what, options, ctx_name=context)", "what, options)", MORE),
    ("plain tool: run= ignored", COMMON, 'options["run"] = options.get("run") or (lambda ctx: run_from())',
     'options["run"] = lambda ctx: run_from()', MORE),
    ("test network guard sees a connection", "call4agents/examples/crewai_tool.py", "    outbox, errors = [], []\n",
     "    outbox, errors = [], []\n    try:\n        __import__('socket').create_connection(('192.0.2.1', 80), timeout=1)\n"
     "    except OSError:\n        pass\n", MORE),
    ("control (no-op, crashtest)", "tests/crashtest_agents/li_agent.py", "guard = c4a_li.effect", "guard = c4a_li.effect",
     MORE_CT + "LlamaIndex"),
    ("LlamaIndex crash agent never guarded", "tests/crashtest_agents/li_agent.py",
     'guard = c4a_li.effect if os.environ.get("AGENT_GUARD") == "1" else (lambda f: f)', "guard = (lambda f: f)",
     MORE_CT + "LlamaIndex"),
    ("LlamaIndex crash agent always guarded", "tests/crashtest_agents/li_agent.py",
     'guard = c4a_li.effect if os.environ.get("AGENT_GUARD") == "1" else (lambda f: f)', "guard = c4a_li.effect",
     MORE_CT + "LlamaIndex"),
    ("smolagents crash agent never guarded", "tests/crashtest_agents/smol_agent.py",
     'guard = c4a_smol.effect if os.environ.get("AGENT_GUARD") == "1" else (lambda f: f)', "guard = (lambda f: f)",
     MORE_CT + "smolagents"),
    ("smolagents crash agent always guarded", "tests/crashtest_agents/smol_agent.py",
     'guard = c4a_smol.effect if os.environ.get("AGENT_GUARD") == "1" else (lambda f: f)', "guard = c4a_smol.effect",
     MORE_CT + "smolagents"),
]


def copy_tree(dst: Path) -> None:
    shutil.copytree(ROOT / "call4agents", dst / "call4agents", ignore=shutil.ignore_patterns("__pycache__"))
    (dst / "tests").mkdir()
    (dst / "tests" / "__init__.py").write_text("", encoding="utf-8")
    for f in ("test_c4a_kit.py", "c4a_codec_types.py", "c4a_k18_child.py", "c4a_prove_sample.py", "test_idempotency.py",
              "test_c4a_production.py", "test_canretry.py", "test_undo.py", "c4a_undo_child.py", "test_adapters.py",
              "test_shared_record.py", "test_tickets.py", "test_crashtest.py", "test_audit.py", "test_atomic_admission.py",
              "test_pytest_plugin.py", "test_spans.py", "test_recipes.py", "test_properties.py",
              "test_formal_trace.py", "test_story.py", "test_multi_step.py", "test_action.py",
              "test_lease_pause.py", "test_mcp_approval.py", "test_queued_runs.py", "test_known_limits.py",
              "test_stalled_worker.py", "test_repeat_after_error.py", "test_step_retry.py",
              "test_exact_option.py", "test_one_request.py", "test_settles.py", "test_ask_new.py",
              "test_hook.py"):
        shutil.copy(ROOT / "tests" / f, dst / "tests" / f)
    for f in ("action.yml", "pyproject.toml"):            # tests.test_action reads both
        shutil.copy(ROOT / f, dst / f)
    (dst / "docs").mkdir()
    shutil.copy(ROOT / "docs" / "GUARANTEES.md", dst / "docs" / "GUARANTEES.md")   # K35x reads G1
    shutil.copytree(ROOT / "retry", dst / "retry", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "bench", dst / "bench", ignore=shutil.ignore_patterns("__pycache__", "results", "*.md"))


def main() -> int:
    if sys.argv[1:] == ["--postgres-admission"]:
        return postgres_admission()
    if sys.argv[1:] == ["--adapters-more2"]:
        return adapter_batch(ADAPTERS_MORE2, "test_adapters_more2.py")
    if sys.argv[1:] == ["--adapters-more"]:
        return adapter_batch(ADAPTERS_MORE, "test_adapters_more.py")
    if sys.argv[1:] == ["--bench"]:
        return bench_batch()
    shard = None             # --shard I/N: entries I, I+N, I+2N, ... of the full list; the N shards together run every entry
    if len(sys.argv) == 3 and sys.argv[1] == "--shard":
        i, n = (int(x) for x in sys.argv[2].split("/"))
        if not 1 <= i <= n <= 20:                       # 20: every shard must hold a real entry
            print(f"no such shard: {sys.argv[2]}")
            return 2
        shard, sys.argv[1:] = (i - 1, n), []
    only = None              # --suite NAME: only the entries whose suite starts with NAME (default: all)
    match = None             # --suite NAME --match A,B: only entries whose name starts with A or B, and the controls
    if len(sys.argv) in (3, 5) and sys.argv[1] == "--suite" and (len(sys.argv) == 3 or sys.argv[3] == "--match"):
        only = sys.argv[2]
        match = tuple(sys.argv[4].split(",")) if len(sys.argv) == 5 else None
    elif len(sys.argv) != 1:
        print("usage: python -m tests.mutations.run_kit_mutations [--postgres-admission | --adapters-more2 | "
              "--adapters-more | --bench | --shard I/N | --suite NAME [--match PREFIX,...]]")
        return 2
    if only is not None and not any(m[4].startswith(only) and not m[0].startswith("control") for m in MUTATIONS):
        print(f"no mutation entry for suite {only!r}: nothing was checked")     # an empty run must not look like a pass
        return 2
    # Look at every entry first: a stale one must show in seconds, not at the end of a two-hour run.
    stale = [m[0] for m in MUTATIONS if (ROOT / m[1]).read_text(encoding="utf-8").count(m[2]) != 1]
    if stale:
        print("pattern not found once (the code moved: update this script): " + "; ".join(stale))
        return 1
    bad, todo = 0, MUTATIONS if shard is None else MUTATIONS[shard[0]::shard[1]]
    if shard is not None:
        print(f"shard {shard[0] + 1}/{shard[1]}: {len(todo)} of {len(MUTATIONS)} entries")
    for name, rel, old, new, suite in todo:
        if only is not None and not suite.startswith(only):
            continue
        if match is not None and not name.startswith(match + ("control",)):
            continue
        tmp = Path(tempfile.mkdtemp(prefix="c4a-mut-"))
        try:
            copy_tree(tmp)
            path = tmp / rel
            text = path.read_text(encoding="utf-8")
            if text.count(old) != 1:
                print(f"  ??    {name:36} pattern not found once (the code moved: update this script)")
                bad += 1
                continue
            path.write_text(text.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", *suite.split()], cwd=tmp, capture_output=True, text=True, timeout=600)
            fails = [l.split()[1] for l in r.stdout.splitlines() if l.strip().startswith("FAIL")]
            caught = r.returncode != 0
            expected = not name.startswith("control")
            print(f"  {'ok  ' if caught == expected else 'BAD '}  {name:36} {'CATCHES ' + ','.join(fails) if caught else 'MISSES'}")
            if caught != expected:
                # Show what the check printed, so a failure in CI can be read from the log (not only its name).
                shown = [l for l in (r.stdout + "\n" + r.stderr).splitlines() if l.strip()][-25:]
                print("        --- output of the suite (last lines) ---")
                for l in shown:
                    print("        | " + l[:600])
            bad += caught != expected
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("\nall mutations behave as expected" if not bad else f"\n{bad} mutation result(s) not as expected")
    return 1 if bad else 0


def bench_batch() -> int:
    """The open benchmark's counting (bench/selfcheck.py). Standard library only. Run it WITHOUT PYTHONPATH.
    A mutant counts as caught only when a self-check prints FAIL (a crash of the suite is reported as BAD)."""
    if os.environ.get("PYTHONPATH"):
        print("BAD PYTHONPATH is set: unset it, or the suite tests the original benchmark instead of the mutant")
        return 1
    bad = 0
    for name, rel, old, new, suite in BENCH_BATCH:
        with tempfile.TemporaryDirectory(prefix="c4a-mut-bench-", ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            copy_tree(root)
            path = root / rel
            text = path.read_text(encoding="utf-8")
            if text.count(old) != 1:
                print(f"  ??    {name:36} pattern not found once (the code moved: update this script)")
                bad += 1
                continue
            path.write_text(text.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", *suite.split()], cwd=root, capture_output=True, text=True,
                               timeout=1200)
            fails = [l.strip()[4:].strip()[:60] for l in r.stdout.splitlines() if l.strip().startswith("FAIL")]
            caught = r.returncode != 0 and bool(fails)
            expected = not name.startswith("control")
            crashed = r.returncode != 0 and not fails
            print(f"  {'ok  ' if caught == expected and not crashed else 'BAD '}  {name:36} "
                  f"{'SUITE CRASHED: ' + r.stderr.strip()[-200:] if crashed else 'CATCHES ' + ' | '.join(fails) if caught else 'MISSES'}")
            bad += caught != expected or crashed
    print("\nall mutations behave as expected" if not bad else f"\n{bad} mutation result(s) not as expected")
    return 1 if bad else 0


def adapter_batch(batch: list, test_file: str) -> int:
    """An opt-in adapter batch (ADK / Agent Framework, or CrewAI / LlamaIndex / smolagents). Run it with the
    Python that has the frameworks and WITHOUT PYTHONPATH (else the suite imports the unmutated kit and every mutant is missed)."""
    if os.environ.get("PYTHONPATH"):
        print("BAD PYTHONPATH is set: unset it, or the suite tests the original kit instead of the mutant")
        return 1
    bad = 0
    for name, rel, old, new, suite in batch:
        with tempfile.TemporaryDirectory(prefix="c4a-mut-more2-", ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            copy_tree(root)
            shutil.copy(ROOT / "tests" / test_file, root / "tests" / test_file)
            shutil.copytree(ROOT / "tests" / "crashtest_agents", root / "tests" / "crashtest_agents",
                            ignore=shutil.ignore_patterns("__pycache__"))
            path = root / rel
            text = path.read_text(encoding="utf-8")
            if text.count(old) != 1:
                print(f"  ??    {name:36} pattern not found once (the code moved: update this script)")
                bad += 1
                continue
            path.write_text(text.replace(old, new), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", *suite.split()], cwd=root, capture_output=True, text=True,
                               timeout=1800)
            fails = [l.strip()[4:].strip()[:70] for l in r.stdout.splitlines() if l.strip().startswith("FAIL")]
            caught = r.returncode != 0 and bool(fails)
            expected = not name.startswith("control")
            crashed = r.returncode != 0 and not fails
            print(f"  {'ok  ' if caught == expected and not crashed else 'BAD '}  {name:36} "
                  f"{'SUITE CRASHED: ' + r.stderr.strip()[-200:] if crashed else 'CATCHES ' + ' | '.join(fails) if caught else 'MISSES'}")
            bad += caught != expected or crashed
    print("\nall mutations behave as expected" if not bad else f"\n{bad} mutation result(s) not as expected")
    return 1 if bad else 0


def postgres_admission() -> int:
    """Only assertion failures kill a mutant; setup/import errors fail the batch."""
    with tempfile.TemporaryDirectory(prefix="c4a-mut-pg-base-") as base:
        copy_tree(Path(base))
        baseline = subprocess.run([sys.executable, "-m", "tests.test_atomic_admission", "--postgres"],
                                  cwd=base, capture_output=True, text=True, timeout=600)
        if baseline.returncode or "OK" not in baseline.stderr:
            print("BAD pristine PostgreSQL admission suite did not pass")
            print(baseline.stderr[-2000:])
            return 1
    bad = 0
    for name, rel, old, new, suite in PG_ADMISSION:
        with tempfile.TemporaryDirectory(prefix="c4a-mut-pg-") as tmp:
            root = Path(tmp)
            copy_tree(root)
            path = root / rel
            source = path.read_text(encoding="utf-8")
            if source.count(old) != 1:
                print(f"BAD {name}: exact anchor count {source.count(old)}")
                bad += 1
                continue
            path.write_text(source.replace(old, new), encoding="utf-8")
            result = subprocess.run([sys.executable, "-m", *suite.split()], cwd=root,
                                    capture_output=True, text=True, timeout=600)
            killed = (result.returncode != 0 and "FAIL: test_" in result.stderr
                      and "ERROR:" not in result.stderr and "ModuleNotFoundError" not in result.stderr)
            print(f"{'ok ' if killed else 'BAD'} {name}: {'assertion caught' if killed else 'no assertion failure'}")
            if not killed:
                print(result.stderr[-2000:])
                bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
