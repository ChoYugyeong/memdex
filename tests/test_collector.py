from contextlib import closing
import json
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from memdex import collector
from memdex.project import resolve
from memdex.store import Store
from memdex.studio_chats import LocalChats
from memdex.studio_rpc import Studio


def turn(text, role="user", channel=None):
    return {"type": "response_item", "payload": {"type": "message", "role": role, "channel": channel,
            "content": [{"type": "input_text", "text": text}]}}


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(os.path.realpath(self.tmp.name))  # CI temp is a symlink or a short name
        self.project = resolve(str(self.root))
        self.db = str(self.root / "memory.db")
        self.chats = LocalChats(self.root/"codex", self.root/"claude", self.db,
                                self.root/"antigravity", self.root/"gemini")
        collector.configure(self.db, self.project, {"model": "test:small", "max_chunks": 3})
        self.answer = patch.object(collector.providers, "run_ollama", return_value=("completed", json.dumps({
            "title": "SQLite WAL decision", "summary": "Use WAL for concurrent readers; verification is pending."})))
        self.model = self.answer.start()
        self.addCleanup(self.answer.stop)

    def transcript(self, texts, cwd=None):
        uid = str(uuid4())
        path = self.root/"codex/sessions/2026/11/24"/("rollout-"+uid+".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [{"type":"session_meta", "payload":{"id":uid,"cwd":str(cwd or self.root)}}]+texts
        path.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
        return path, "codex:"+uid

    def run_collect(self, due=False):
        rid = collector.reserve(self.db, self.project, due)
        self.assertIsNotNone(rid)
        self.chats.refresh(force=True)
        return collector.run(self.db, self.project, rid, self.chats)

    def test_incremental_idempotent_project_scoped_and_searchable(self):
        path, key = self.transcript([turn("Use WAL for concurrent readers")])
        self.transcript([turn("foreign project secret")], self.root/"elsewhere")
        first = self.run_collect()
        self.assertEqual(first["run"]["state"], "completed")
        self.assertEqual(first["run"]["notes"], 1)
        self.assertEqual(first["notes"][0]["source"], key)
        again = self.run_collect()
        self.assertEqual(again["run"]["chunks"], 0)
        self.assertEqual(self.model.call_count, 1)
        with path.open("a", encoding="utf8") as f:
            f.write(json.dumps(turn("Backup every day", "assistant"))+"\n")
        self.assertEqual(self.run_collect()["total"], 2)
        with closing(Store(self.db)) as store:
            hits = store.search(self.project, "WAL", kinds=["note"])
            self.assertTrue(hits)
            from memdex.tools import render_brief
            brief = render_brief(store, self.project, "test", max_chars=9000)
            self.assertIn("collected memory (automatic, unverified", brief)
        payloads = str(self.model.call_args_list)
        self.assertNotIn("foreign project secret", payloads)

    def test_failure_does_not_advance_then_retry(self):
        self.transcript([turn("persist this")])
        self.model.return_value = ("failed", "offline")
        result = self.run_collect()
        self.assertEqual(result["run"]["state"], "failed")
        self.assertEqual(result["total"], 0)
        self.model.return_value = ("completed", '{"title":"Recovered","summary":"persist this"}')
        self.assertEqual(self.run_collect()["run"]["notes"], 1)

    def test_invalid_or_truncated_output_never_stored(self):
        self.transcript([turn("decision")])
        for output in [("completed", "not json"), ("completed", '{"title":9,"summary":"x"}'),
                       ("truncated", '{"title":"x","summary":"x"}')]:
            self.model.return_value = output
            self.assertEqual(self.run_collect()["run"]["state"], "failed")
        self.assertEqual(collector.status(self.db, self.project)["total"], 0)

    def test_empty_summary_is_checkpointed_without_note(self):
        self.transcript([turn("hello")])
        self.model.return_value = ("completed", '{"title":"","summary":""}')
        self.assertEqual(self.run_collect()["total"], 0)
        self.run_collect()
        self.assertEqual(self.model.call_count, 1)

    def test_secret_redaction_and_analysis_exclusion(self):
        self.transcript([turn("API_KEY=private-123 and use WAL"), turn("hidden thought", "assistant", "analysis"),
                         turn("# AGENTS.md instructions\nhidden instructions"), turn("Done", "assistant", "final")])
        self.run_collect()
        payload = self.model.call_args.args[0]
        self.assertNotIn("private-123", payload)
        self.assertNotIn("hidden thought", payload)
        self.assertNotIn("hidden instructions", payload)
        self.assertIn("[REDACTED]", payload)
        self.assertNotIn("private-json-value", collector.redact('{"api_key":"private-json-value"}'))
        self.assertNotIn("private-bearer-value", collector.redact('Authorization: Bearer private-bearer-value'))

    def test_partial_json_record_waits_for_completion(self):
        path, _ = self.transcript([turn("first")])
        raw = json.dumps(turn("second"))
        with path.open("a") as f:
            f.write(raw[:25])
        self.run_collect()
        with path.open("a") as f:
            f.write(raw[25:]+"\n")
        self.run_collect()
        self.assertIn("second", self.model.call_args.args[0])

    def test_long_turn_budget_and_restart_resume_without_losing_tail(self):
        self.transcript([turn("한글 내용 " * 2200 + "ENDMARK")])
        collector.configure(self.db, self.project, {"max_chunks": 1})
        payloads=[]
        for _ in range(30):
            result=self.run_collect()
            self.assertLessEqual(result["run"]["chunks"], 1)
            payloads.append(self.model.call_args.args[0])
            if "ENDMARK" in payloads[-1]:
                break
        self.assertIn("ENDMARK", payloads[-1])
        self.assertTrue(all(len(p.encode()) + len(collector.SYSTEM.encode()) < 12000 for p in payloads))

    def test_rewritten_file_restarts_and_deduplicates_prior_content(self):
        path, _ = self.transcript([turn("old decision")])
        self.run_collect()
        raw=path.read_text()
        path.write_text(raw.replace("old decision", "new decision"))
        self.run_collect()
        self.assertIn("new decision", self.model.call_args.args[0])
        path.write_text(raw)
        self.run_collect()
        self.assertEqual(self.model.call_count, 2)

    def test_concurrent_reservation_and_due_interval(self):
        self.assertIsNone(collector.reserve(self.db, self.project, due=True))
        collector.configure(self.db, self.project, {"enabled": True})
        first=collector.reserve(self.db, self.project, due=True)
        self.assertIsNotNone(first)
        self.assertIsNone(collector.reserve(self.db, self.project))
        collector.run(self.db, self.project, first, self.chats)
        self.assertIsNone(collector.reserve(self.db, self.project, due=True))

    def test_roll_back_note_if_processing_stops_before_receipt(self):
        self.transcript([turn("WAL decision")])
        original=Store.add_note
        def crash(store,*args,**kw):
            original(store,*args,**kw)
            raise RuntimeError("crash before checkpoint commit")
        with patch.object(Store,"add_note",crash):
            result = self.run_collect()
            self.assertEqual(result["run"]["state"], "failed")
            self.assertEqual(result["total"], 0)
        self.model.return_value=("completed", '{"title":"Different title","summary":"WAL"}')
        self.assertEqual(self.run_collect()["total"], 1)

    def test_claude_and_gemini(self):
        uid=str(uuid4());path=self.root/"claude/projects/group"/(uid+".jsonl");path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"type":"user","sessionId":uid,"cwd":str(self.root),
                                   "message":{"role":"user","content":"Claude memory"}})+"\n")
        uid=str(uuid4());path=self.root/"gemini/tmp/group/chats"/("session-"+uid+".json");path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"cwd":str(self.root),"messages":[{"type":"user","content":"Gemini memory"}]}))
        self.assertEqual(self.run_collect()["run"]["chunks"], 2)
        doc=json.loads(path.read_text());doc["messages"].append({"type":"gemini","content":"New Gemini turn"});path.write_text(json.dumps(doc))
        self.assertEqual(self.run_collect()["run"]["chunks"], 1)

    def test_rpc_token_history_scope_and_config_validation(self):
        studio=Studio(self.db,25);studio.project=self.project;studio.live=True;studio.token="valid"
        with self.assertRaises(ValueError):
            studio.dispatch("write",{"token":"wrong","action":"memory/run","body":{}})
        response=studio.dispatch("read",{"token":"valid","endpoint":"memory/status?WAL"})
        self.assertEqual(response["total"],0)
        studio.live=False
        with self.assertRaises(ValueError):
            studio.dispatch("write",{"token":"valid","action":"memory/run","body":{}})
        for config in ({"interval":1},{"max_chunks":6},{"enabled":"yes"}):
            with self.assertRaises(ValueError):
                collector.configure(self.db,self.project,config)

    def test_cli_uses_default_database_and_reports_bad_config(self):
        from memdex.cli import main
        with patch.dict(os.environ,{"MEMDEX_HOME":str(self.root/"default")}), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["collect","configure","--path",str(self.root),"--model","test:small"]),0)
            self.assertEqual(main(["collect","status","--path",str(self.root)]),0)
            self.assertEqual(main(["collect","configure","--path",str(self.root),"--interval","1"]),1)
        self.assertTrue((self.root/"default/memdex.db").is_file())
        self.assertIn("error",output.getvalue())

    def test_real_concurrent_reservation_has_one_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            ids=list(pool.map(lambda _:collector.reserve(self.db,self.project), range(2)))
        self.assertEqual(sum(i is not None for i in ids),1)

    def test_control_characters_stay_in_prompt_budget(self):
        self.transcript([turn("\x01"*9000)])
        result=self.run_collect()
        self.assertEqual(result["run"]["state"],"completed")
        self.assertTrue(all(len(c.args[0].encode())<collector.INPUT_BYTES for c in self.model.call_args_list))


if __name__ == "__main__":
    unittest.main()
