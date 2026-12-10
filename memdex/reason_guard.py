"""Optional stdio policy proxy for Reason Network. Standard library only.

Native IDs come from host metadata (or Reason's own native-session resolver), never titles or model
arguments. This guards the configured MCP transport; it cannot intercept a separately invoked binary.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Optional


class Refused(ValueError):
    pass


@contextmanager
def readonly(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        yield db
    finally:
        db.close()


def native_id(key):
    provider, sep, value = (key or "").partition(":")
    if not sep or provider not in ("codex", "claude-code", "dsh", "deepseek", "reason") or not value:
        raise Refused("unknown native session identity; no task can be assigned by agent name alone")
    return value


def provider_family(agent):
    base = agent.lower().split("@", 1)[0].split("/", 1)[0]
    aliases = {"gpt": "codex", "claude": "claude-code", "deepseek": "dsh"}
    return "dsh" if base.startswith("dsh-") else aliases.get(base, base)


ADDRESS = re.compile(r"([^/@\s*]+)/([^/@\s*]+)(?:@([^/@\s*]+))?")
MACHINE = re.compile(r"([^/@\s*]+)@([^/@\s*]+)")


class Guard:
    def __init__(self, backend, reason_db, memdex_db, ledger, inventory=None, trusted=None):
        self.backend, self.reason_db, self.memdex_db = backend, reason_db, memdex_db
        self.inventory = inventory
        # Machines the user chose to reach: a JSON file beside the ledger, read on every send.
        self.trusted = Path(trusted) if trusted else Path(ledger).with_name("reason-remote.json")
        self.lock = threading.Lock()
        self.local = threading.local()
        Path(ledger).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(ledger), check_same_thread=False, timeout=2)
        self.db.execute("CREATE TABLE IF NOT EXISTS approved(message TEXT PRIMARY KEY, source TEXT, "
                        "target TEXT, project TEXT, task_id INTEGER, created_at REAL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS audit(created_at REAL, allowed INTEGER, "
                        "target TEXT, reason TEXT)")
        self.db.commit()

    def close(self):
        self.db.close()

    def who(self, everything=False):
        if self.inventory is not None:
            return self.inventory()
        p = subprocess.run([self.backend, "who", "--json"] + (["--all"] if everything else []),
                           capture_output=True, timeout=8,
                           env=getattr(self.local, "environment", None),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if p.returncode:
            raise Refused("Reason session metadata unavailable; no send was attempted")
        return json.loads(p.stdout)

    @contextmanager
    def context(self, meta):
        """Use the host's native ID for both identity discovery and the actual downstream transport."""
        if not isinstance(meta, dict):
            raise Refused("invalid host envelope")
        ids = [meta[k] for k in ("memdex.dev/conversation-id", "threadId", "thread_id", "codex/threadId",
                                 "session_id", "claude/sessionId") if k in meta]
        if ids and any(not isinstance(i, str) or not i.strip() or len(i) > 512 or not i.isprintable()
                       or i != ids[0] for i in ids):
            raise Refused("conflicting or invalid host native IDs")
        env = os.environ.copy()
        if ids:
            with readonly(self.reason_db) as db:
                keys = [r[0] for r in db.execute("SELECT key FROM sessions")
                        if (r[0] or "").partition(":")[2] == ids[0]]
            if len(keys) != 1:
                raise Refused("host native identity is missing/ambiguous; no environment will be guessed")
            native_id(keys[0])
            provider = provider_family(keys[0].partition(":")[0])
            configured = os.environ.get("REASON_NETWORK_AGENT", "")
            if configured and provider_family(configured) != provider:
                raise Refused("host native provider conflicts with the configured Reason agent")
            for key in ("CODEX_THREAD_ID", "CODEX_SESSION_ID", "CLAUDE_SESSION_ID", "DSH_SESSION_ID",
                        "DSH_SHELL", "MEMDEX_CONVERSATION_ID"):
                env.pop(key, None)
            if provider == "codex":
                env.update(CODEX_THREAD_ID=ids[0], CODEX_SESSION_ID=ids[0])
            elif provider == "claude-code":
                env["CLAUDE_SESSION_ID"] = ids[0]
            elif provider == "dsh":
                env["DSH_SESSION_ID"] = ids[0]
            else:
                raise Refused("native provider has no supported downstream transport identity")
            env["REASON_NETWORK_AGENT"] = provider
        previous = getattr(self.local, "environment", None)
        self.local.environment = env
        try:
            yield env
        finally:
            self.local.environment = previous

    @staticmethod
    def address(value, person, machine):
        if not isinstance(value, str) or len(value) > 256:
            raise Refused("use one exact person/session address")
        match = ADDRESS.fullmatch(value)
        if not match or match[1] != person or (match[3] and match[3] != machine):
            raise Refused("destination has no verifiable local native metadata; broadcasts/remote guesses refused")
        return match[2]

    def trusted_machines(self):
        """(person, machine) pairs the user trusted. A missing file is an empty list; a broken one refuses."""
        try:
            raw = json.loads(self.trusted.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return set()
        except (OSError, ValueError) as exc:
            raise Refused("the trusted-machine list cannot be read; no remote send was attempted") from exc
        entries = raw.get("machines") if isinstance(raw, dict) else None
        if not isinstance(entries, list) or any(not isinstance(e, str) or not MACHINE.fullmatch(e) for e in entries):
            raise Refused("the trusted-machine list is malformed; no remote send was attempted")
        return {tuple(e.split("@")) for e in entries}

    def trust(self, value, add=True):
        """The user's own command: add or drop one person@machine. Adding needs the machine on the network."""
        if not isinstance(value, str) or not MACHINE.fullmatch(value):
            raise Refused("name one machine as person@machine, as `reason network team` lists it")
        pair = tuple(value.split("@"))
        snapshot = self.who()
        if add:
            if pair == (snapshot.get("person"), snapshot.get("machine")):
                raise Refused("that is this machine; its own sessions need a shared memdex task, not trust")
            known = {(m.get("person"), m.get("machine")) for m in snapshot.get("machines", [])}
            if pair not in known:
                raise Refused("no such machine on this Reason network; join it first (`reason network team`)")
        machines = self.trusted_machines()
        machines.add(pair) if add else machines.discard(pair)
        self.trusted.parent.mkdir(parents=True, exist_ok=True)
        scratch = self.trusted.with_name(self.trusted.name + ".tmp")
        scratch.write_text(json.dumps({"machines": sorted("@".join(m) for m in machines)}, ensure_ascii=False,
                                      indent=1) + "\n", encoding="utf-8")
        os.replace(scratch, self.trusted)
        return sorted("@".join(m) for m in machines)

    def remote(self, args, ids, snapshot, destination):
        """A session on a machine the user trusted. Its chat cannot be bound to a memdex task from here, so
        the exact listed session on that machine stands in for the binding; the source is still native."""
        person, name, machine = destination
        task = args.get("task_id")
        with readonly(self.reason_db) as db:
            db.row_factory = sqlite3.Row
            source = self.source(db.execute("SELECT name,key,agent FROM sessions").fetchall(), snapshot, ids)
            reply, original = args.get("reply_to"), None
            if reply is not None:
                original = db.execute("SELECT sender,recipient FROM messages WHERE id=?", (reply,)).fetchone()
                if original is None:
                    raise Refused("reply origin is unknown; no new recipient will be guessed")
        native_id(source["key"])
        listed = [s for s in self.who(everything=True).get("sessions", [])
                  if (s.get("person"), s.get("name"), s.get("machine")) == destination and not s.get("is_me")]
        if len(listed) != 1:
            raise Refused(f"no session named {name} is listed on {person}@{machine}; copy the address from "
                          "list_team (all=true also lists ones that went offline); no nearest match is used")
        if original is not None:
            ends = []
            for end in (original["sender"], original["recipient"]):
                match = ADDRESS.fullmatch(end or "")
                if not match:
                    raise Refused("reply origin has an unreadable endpoint; no new recipient will be guessed")
                ends.append(match.groups())
            mine = (snapshot.get("person"), source["name"])
            if not any(a[:2] == mine and a[2] in (None, snapshot.get("machine"))
                       and b[:2] == (person, name) and b[2] in (None, machine)
                       for a, b in (ends, ends[::-1])):
                raise Refused("reply recipient does not match the original message endpoints")
        project = None
        if task is not None:
            try:
                project, task = self.scopes(source["key"], task)
            except Refused as exc:
                raise Refused("source " + source["name"] + ": " + str(exc)) from exc
        return {"source": source["key"], "target": f"remote:{person}/{name}@{machine}", "project": project,
                "task_id": task, "basis": "trusted remote machine"}

    @staticmethod
    def source(rows, snapshot, ids):
        own = [r for r in snapshot.get("sessions", []) if r.get("is_me")]
        if ids:
            sources = [r for r in rows if r["key"] and r["key"].partition(":")[2] == ids[0]]
            if len(own) != 1 or len(sources) != 1 or sources[0]["name"] != own[0].get("name"):
                raise Refused("host/backend native identity mismatch; reconnect in the intended chat")
        else:
            # Reason itself resolves the calling native session from the host process environment.
            # Neither the recipient nor the model supplies this identity.
            sources = [r for r in rows if len(own) == 1 and r["name"] == own[0].get("name")]
        if len(sources) != 1:
            raise Refused("source native session is missing/ambiguous; no nearest/idle fallback")
        return sources[0]

    def scopes(self, key, expected_task=None):
        raw_id = native_id(key)
        family = key.partition(":")[0]
        if family == "deepseek":
            family = "dsh"

        with readonly(self.memdex_db) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT DISTINCT r.project,r.task_id,r.agent FROM chat_routes r JOIN tasks t "
                              "ON t.project=r.project AND t.id=r.task_id WHERE r.conversation_id=? "
                              "AND t.status NOT IN ('verified','self_verified','dropped')", (raw_id,)).fetchall()
        scopes = {(r["project"], r["task_id"]) for r in rows if provider_family(r["agent"]) == family}
        if expected_task is not None:
            scopes = {s for s in scopes if s[1] == expected_task}
        if len(scopes) != 1:
            raise Refused("native chat has no unique open project/task binding; register session_routes(task_id=…) "
                          "inside the intended chat; do not reuse an idle chat or infer work from its title")
        return next(iter(scopes))

    def authorize(self, args, meta):
        try:
            return self._authorize(args, meta)
        except (sqlite3.Error, OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            raise Refused("required metadata could not be read; no send was attempted") from exc

    def _authorize(self, args, meta):
        if not isinstance(args, dict) or not isinstance(meta, dict):
            raise Refused("invalid host envelope")
        if args.get("session_id") is not None:
            raise Refused("source session_id must come from host metadata, not model arguments")
        snapshot = self.who()
        person, machine = snapshot.get("person"), snapshot.get("machine")
        task = args.get("task_id")
        if task is not None and (type(task) is not int or task <= 0):
            raise Refused("task_id must be a positive integer")
        ids = [meta[k] for k in ("memdex.dev/conversation-id", "threadId", "thread_id", "codex/threadId",
                                 "session_id", "claude/sessionId") if k in meta]
        if ids and any(not isinstance(i, str) or not i.strip() or len(i) > 512 or not i.isprintable()
                       or i != ids[0] for i in ids):
            raise Refused("conflicting or invalid host native IDs")
        to = args.get("to")
        match = ADDRESS.fullmatch(to) if isinstance(to, str) and len(to) <= 256 else None
        if match and match[3] and (match[1], match[3]) != (person, machine):
            if (match[1], match[3]) not in self.trusted_machines():
                raise Refused(f"{match[1]}@{match[3]} is another machine the user has not trusted; only the user "
                              f"adds one: python -m memdex.reason_guard --trust {match[1]}@{match[3]}")
            return self.remote(args, ids, snapshot, (match[1], match[2], match[3]))
        target_name = self.address(to, person, machine)
        with readonly(self.reason_db) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT name,key,agent FROM sessions").fetchall()
            targets = [r for r in rows if r["name"] == target_name]
            source = self.source(rows, snapshot, ids)
            if len(targets) != 1:
                raise Refused("destination native session is missing/ambiguous; no nearest/idle fallback")
            target = targets[0]
            if source["key"] == target["key"]:
                raise Refused("destination is your own native chat")
            source_id, target_id = native_id(source["key"]), native_id(target["key"])
            reply = args.get("reply_to")
            original = None
            if reply is not None:
                original = db.execute("SELECT sender,recipient FROM messages WHERE id=?", (reply,)).fetchone()
                if original is None:
                    raise Refused("reply origin is unknown; no new recipient will be guessed")
                endpoints = {self.address(original["sender"], person, machine),
                             self.address(original["recipient"], person, machine)}
                if endpoints != {source["name"], target["name"]}:
                    raise Refused("reply recipient does not match the original message endpoints")
        # A recorded, previously approved conversation may finish after a chat changes tasks. Names are
        # insufficient: both native keys must still match (including after session-name reuse).
        if original is not None:
            with self.lock:
                approved = self.db.execute("SELECT source,target,project,task_id FROM approved WHERE message=?",
                                           (reply,)).fetchone()
            if approved and {approved[0], approved[1]} == {source["key"], target["key"]}:
                if task is not None and task != approved[3]:
                    raise Refused("a reply cannot repurpose the original conversation for another task")
                return {"source": source["key"], "target": target["key"], "project": approved[2],
                        "task_id": approved[3]}
        try:
            a = self.scopes(source["key"], task)
        except Refused as exc:
            raise Refused("source " + source["name"] + ": " + str(exc)) from exc
        try:
            b = self.scopes(target["key"])
        except Refused as exc:
            project, task_id = a
            raise Refused(f"destination {target['name']}: {exc}. In that chat, open project "
                          f"{json.dumps(project, ensure_ascii=False)} and call "
                          f"session_routes(task_id={task_id}) before retrying") from exc
        if a != b:
            raise Refused("project/task mismatch: this destination belongs to different work; no send attempted")
        return {"source": source["key"], "target": target["key"], "project": a[0], "task_id": a[1]}

    def audit(self, target, allowed, reason):
        with self.lock, self.db:
            self.db.execute("INSERT INTO audit VALUES(?,?,?,?)", (time.time(), int(allowed), str(target)[:256], reason))

    def receipt(self, result, proof):
        if result.get("isError"):
            return
        text = "\n".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
        match = re.search(r"\bmessage id ([A-Z0-9]{26})\b", text)
        if match:
            with self.lock, self.db:
                self.db.execute("INSERT OR IGNORE INTO approved VALUES(?,?,?,?,?,?)",
                                (match[1], proof["source"], proof["target"], proof["project"],
                                 proof["task_id"], time.time()))


GUIDANCE = ("\nLocal routing guard is active. New work requires the exact native source and destination to be "
            "bound to the same open memdex project/task ID via session_routes(task_id=…). Titles, cwd=C:/Dev, "
            "idle status and agent names do not prove task assignment. Missing metadata is a refusal. "
            "Do not bypass refusals with the Reason binary, CLI, broadcasts or another chat. Replies must "
            "match the original message endpoints and an approved or currently same-task conversation. "
            "A session on another machine is reachable only as its exact person/session@machine from "
            "list_team, and only on a machine the user trusted; it needs no task_id. Trusting a machine is "
            "the user's decision: never add one yourself.")


def decorate(message):
    result = message.get("result", {})
    if "serverInfo" in result:
        result["instructions"] = result.get("instructions", "") + GUIDANCE
    for tool in result.get("tools", []):
        if tool.get("name") == "send_message":
            tool["description"] += GUIDANCE
            tool.setdefault("inputSchema", {}).setdefault("properties", {})["task_id"] = {
                "type": "integer", "minimum": 1, "description": "Open memdex task ID; must match native chat bindings"}
    return message


def proxy(guard):
    output_lock, pending_lock = threading.Lock(), threading.Lock()
    pending = {}
    channels = {}
    initialization = None

    def emit(message):
        with output_lock:
            sys.stdout.buffer.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
            sys.stdout.buffer.flush()

    def read_backend(key, channel):
        for raw in channel["process"].stdout:
            try:
                message = json.loads(raw)
                if message.get("id") == channel["init_id"]:
                    channel["init_error"] = "error" in message
                    channel["ready"].set()
                    continue
                with pending_lock:
                    proof = pending.pop((key, json.dumps(message.get("id"))), None)
                if proof and "result" in message:
                    guard.receipt(message["result"], proof)
                emit(decorate(message))
            except (ValueError, sqlite3.Error, OSError) as exc:
                print("Reason guard response error: " + type(exc).__name__, file=sys.stderr)

    def get_channel(key, environment):
        if key in channels:
            channel = channels[key]
            if channel.get("requires_init") and (not channel["ready"].is_set() or channel["init_error"]):
                raise Refused("native backend did not initialize; reconnect before retrying")
            return channel["process"]
        if len(channels) >= 8:
            raise Refused("too many native conversations on one MCP connection; reconnect")
        child = subprocess.Popen([guard.backend, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=sys.stderr, env=environment,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        channel = {"process": child, "ready": threading.Event(), "init_error": False,
                   "init_id": "__memdex_guard_init_" + str(len(channels)),
                   "requires_init": key is not None and initialization is not None}
        channels[key] = channel
        channel["thread"] = threading.Thread(target=read_backend, args=(key, channel), daemon=True)
        channel["thread"].start()
        if key is not None and initialization is not None:
            replay = dict(initialization, id=channel["init_id"])
            child.stdin.write(json.dumps(replay, ensure_ascii=False).encode() + b"\n")
            child.stdin.flush()
            if not channel["ready"].wait(5) or channel["init_error"]:
                raise Refused("native backend did not initialize; no tool call was forwarded")
            child.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            child.stdin.flush()
        return child

    try:
        for raw in sys.stdin.buffer:
            try:
                batch = json.loads(raw)
            except ValueError:
                emit({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "invalid JSON"}})
                continue
            for msg in batch if isinstance(batch, list) else [batch]:
                if not isinstance(msg, dict):
                    continue
                params = msg.get("params") or {}
                if msg.get("method") == "initialize":
                    initialization = msg
                is_call = msg.get("method") == "tools/call"
                is_send = is_call and params.get("name") == "send_message"
                args = params.get("arguments") or {}
                try:
                    meta = (params.get("_meta") or {}) if is_call else {}
                    with guard.context(meta) as environment:
                        key = next((meta[k] for k in ("memdex.dev/conversation-id", "threadId", "thread_id",
                                   "codex/threadId", "session_id", "claude/sessionId") if k in meta), None)
                        proof = None
                        if is_send:
                            if "id" not in msg:
                                raise Refused("send_message requires a request ID")
                            proof = guard.authorize(args, meta)
                            guard.audit(args.get("to"), True,
                                        proof.get("basis", "native project/task binding verified"))
                        child = get_channel(key, environment)
                        if proof:
                            with pending_lock:
                                pending[(key, json.dumps(msg["id"]))] = proof
                            params["arguments"] = {k: v for k, v in args.items() if k != "task_id"}
                        child.stdin.write(json.dumps(msg, ensure_ascii=False).encode() + b"\n")
                        child.stdin.flush()
                except (Refused, sqlite3.Error, OSError) as exc:
                    try:
                        guard.audit(args.get("to") if isinstance(args, dict) else None, False, str(exc))
                    except sqlite3.Error:
                        pass
                    emit({"jsonrpc": "2.0", "id": msg.get("id"), "result": {
                        "isError": True, "content": [{"type": "text", "text": "Reason guard refused: " + str(exc)}]}})
    finally:
        for channel in channels.values():
            child = channel["process"]
            child.stdin.close()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=5)
            channel["thread"].join(timeout=2)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--backend", default=str(Path.home() / ".reason/bin/reason-network.exe"))
    p.add_argument("--reason-db", default=str(Path.home() / ".reason/network/network.db"))
    p.add_argument("--memdex-db", default=str(Path(os.environ.get("MEMDEX_HOME") or Path.home() / ".memdex") / "memdex.db"))
    p.add_argument("--ledger", default=str(Path.home() / ".memdex/reason-guard.db"))
    p.add_argument("--check", help="only validate this destination, never send")
    p.add_argument("--task-id", type=int)
    p.add_argument("--trust", metavar="PERSON@MACHINE", help="let sends reach sessions on this other machine")
    p.add_argument("--untrust", metavar="PERSON@MACHINE", help="stop sends to this machine")
    p.add_argument("--trusted", action="store_true", help="list the machines sends may reach")
    a = p.parse_args()
    guard = Guard(a.backend, a.reason_db, a.memdex_db, a.ledger)
    try:
        if a.trust or a.untrust or a.trusted:
            try:
                machines = (guard.trust(a.trust or a.untrust, add=bool(a.trust)) if a.trust or a.untrust
                            else sorted("@".join(m) for m in guard.trusted_machines()))
            except (Refused, OSError, subprocess.SubprocessError, ValueError) as exc:
                print("REFUSED: " + str(exc))
                return 2
            print("\n".join(machines) if machines else "no trusted machine")
        elif a.check:
            try:
                print(json.dumps(guard.authorize({"to": a.check, "task_id": a.task_id}, {})))
            except Refused as exc:
                print("REFUSED: " + str(exc))
                return 2
        else:
            proxy(guard)
    finally:
        guard.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
