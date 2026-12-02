import codecs
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

from memdex import studio_auto, studio_credentials, studio_messages, studio_models, studio_workspace
from memdex.project import resolve
from memdex.store import Store


class StudioConnections(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(os.path.realpath(tmp.name)) / "checkout"  # CI temp is a symlink or a short name
        self.folder.mkdir()
        self.project = resolve(self.folder)
        self.db = Path(tmp.name) / "messages.db"
        self.file = self.folder / "map.js"
        self.file.write_bytes(codecs.BOM_UTF8 + b"const size = 7;\r\n")

    def send(self, name):
        with patch.object(studio_auto, "start"):
            return studio_messages.send(self.db, self.project, dict(to="model:qwen", models=["model:qwen"],
                key="qa", file=name, text="Change the map size to 9."))["id"]

    def proposal(self, mid):
        result = json.dumps(dict(answer="Raised size", edits=[dict(before="size = 7", after="size = 9")]))
        with patch.object(studio_auto, "run_model", return_value=("completed", result)) as adapter:
            studio_auto.worker(self.db, mid, 1)
        self.assertIn("const size = 7;", json.loads(adapter.call_args.args[1])["content"])
        with closing(Store(str(self.db))) as store:
            return store.db.execute("SELECT reply FROM studio_file_edits").fetchone()[0]

    def test_inspect_and_apply_is_idempotent_preserves_bom_and_crlf(self):
        mid = self.send("map.js")
        reply = self.proposal(mid)
        self.assertIn(b"size = 7", self.file.read_bytes())
        rows = [{"id":mid, "to":"model:qwen"}, {"id":reply, "to":"studio-user"}]
        studio_auto.annotate(self.db, rows)
        self.assertEqual(rows[0]["fileName"], "map.js")
        self.assertIn("+const size = 9;", rows[1]["fileEdit"]["diff"])
        for _ in range(2):
            self.assertTrue(studio_workspace.apply(self.db, self.project, {"reply":reply}))
        self.assertEqual(self.file.read_bytes(), codecs.BOM_UTF8 + b"const size = 9;\r\n")

    def test_changed_checkout_or_content_cannot_be_overwritten(self):
        mid = self.send(":auto")
        reply = self.proposal(mid)
        self.file.write_text("external change", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "File changed"):
            studio_workspace.apply(self.db, self.project, {"reply":reply})
        with self.assertRaisesRegex(ValueError, "original project checkout"):
            studio_workspace.apply(self.db, resolve(self.folder.parent), {"reply":reply})
        self.assertEqual(self.file.read_text(), "external change")

    def test_chat_search_groups_nested_matches_and_isolates_projects(self):
        def post(project, text, key, reply=None):
            with patch.object(studio_auto, "start"):
                return studio_messages.send(self.db, project, dict(models=["model:qwen"], text=text,
                                           key=key, reply=reply))["id"]
        root = post(self.project, "원래 대화", "root")
        first = post(self.project, "초기 관련어 100%", "one", root)
        last = post(self.project, "세부 관련어 100% " * 30, "two", first)
        post(resolve(self.folder.parent), "타 프로젝트 관련어 100%", "outside")
        hits = studio_messages.search_chats(self.db, self.project, "관련어 100%")
        self.assertEqual([(r["id"], r["root"], r["title"]) for r in hits], [(last, root, "원래 대화")])
        self.assertIn("세부", hits[0]["excerpt"])
        self.assertEqual(studio_messages.search_chats(self.db, self.project, "#"+str(first))[0]["id"], first)
        self.assertEqual(studio_messages.search_chats(self.db, self.project, "없는 내용"), [])

    def test_continue_legacy_reply_only_for_current_participant_in_studio_thread(self):
        with patch.object(studio_auto, "start"):
            def send(key, parent=None):
                return studio_messages.send(self.db, self.project, dict(models=["model:qwen"], key=key,
                                            text="후속", reply=parent))["id"]
            root = send("root")
            with closing(Store(str(self.db))) as store:
                legacy = store.post(self.project, "model:qwen", "기존 답", to="studio-user", reply_to=root)
                foreign = store.post(self.project, "model:claude", "다른 AI", to="studio-user", reply_to=root)
            follow = send("follow", legacy)
            with closing(Store(str(self.db))) as store:
                row = store.db.execute("SELECT reply_to,recipient FROM messages WHERE id=?", (follow,)).fetchone()
                self.assertEqual(tuple(row), (legacy, "model:qwen"))
            with self.assertRaisesRegex(ValueError, "between this AI and Studio"):
                send("foreign", foreign)

    def test_hidden_files_traversal_and_invalid_ai_edits(self):
        (self.folder / ".env").write_text("private")
        self.assertEqual(studio_workspace.files(self.project), ["map.js"])
        for name in (".env", "../map.js", "file:stream", ".git/config"):
            with self.assertRaises(ValueError):
                self.send(name)
        mid = self.send("map.js")
        result = json.dumps(dict(answer="changed", edits=[dict(before="absent", after="after")]))
        with patch.object(studio_auto,"run_model",return_value=("completed",result)):
            studio_auto.worker(self.db,mid,1)
        with closing(Store(str(self.db))) as store:
            self.assertEqual(store.db.execute("SELECT state FROM studio_model_attempts").fetchone()[0],"failed")

    def test_project_folder_reference_reads_selected_context(self):
        (self.folder/"renderer.js").write_text("export const draw = true;", encoding="utf-8")
        (self.folder/"accounts.json").write_text("private", encoding="utf-8")
        question = str(self.folder) + " 여기야 3D 맵 개선해줘"
        with patch.object(studio_auto,"start"):
            mid = studio_messages.send(self.db,self.project,dict(to="model:qwen",key="folder",file=":project",text=question))["id"]
        def respond(ai, payload, config, system):
            data = json.loads(payload)
            if system == studio_workspace.PROJECT_SYSTEM:
                self.assertEqual(set(data["paths"]), {"map.js","renderer.js"})
                return "completed",json.dumps({"path":"map.js","related":["renderer.js","../x","accounts.json"]})
            self.assertIn("draw = true",data["related"][0]["content"])
            self.assertEqual(len(data["related"]),1)
            return "completed",json.dumps({"answer":"맵 개선안","edits":[{"before":"size = 7","after":"size = 9"}]})
        with patch.object(studio_auto,"run_model",side_effect=respond):
            studio_auto.worker(self.db,mid,1)
        rows=[{"id":mid,"to":"model:qwen"}]
        studio_auto.annotate(self.db,rows)
        self.assertEqual(rows[0]["fileName"],"map.js")
        self.assertEqual(rows[0]["referenceFiles"],["renderer.js"])
        self.assertEqual(rows[0]["fileCheckout"],self.project.root)
        with closing(Store(str(self.db))) as store:
            reply = store.db.execute("SELECT reply FROM studio_file_edits").fetchone()[0]
            self.assertIsNone(studio_workspace.previous_file_request(store.db,self.project,reply,["model:claude"]))
        with patch.object(studio_auto,"start"):
            follow = studio_messages.send(self.db,self.project,dict(to="model:qwen",models=["model:qwen"],reply=reply,
                       key="follow",file=":linked",text="방금 수정한 코드를 확인해줘."))["id"]
        with closing(Store(str(self.db))) as store:
            candidates = json.loads(studio_workspace.request(store.db,follow)["candidates"])
            self.assertEqual(candidates["previousPaths"],["map.js","renderer.js"])

    def test_folder_boundaries_do_not_grant_other_checkouts(self):
        root = str(self.folder)
        for text in (root+"-other",root+"/private","x"+root,root+"/../other","a normal message"):
            self.assertFalse(studio_workspace.mentions_checkout(text,root))
        self.assertTrue(studio_workspace.mentions_checkout('프로젝트 "'+root+'/" 확인',root))
        with self.assertRaisesRegex(ValueError, "must match"):
            self.send(":project")

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_credentials_are_isolated_bound_to_destination_and_replaceable(self):
        base = "https://example.test/v1"
        def register(name, key):
            return studio_models.register(self.db, self.project, dict(provider="claude-api", model="test",
                       name=name, base=base, apiKey=key))["id"]
        old, other, new = [secrets.token_hex(24) for _ in range(3)]
        one, two = register("one", old), register("two", other)
        self.assertEqual(register("one", new), one)
        configs = studio_models.listing(self.db, self.project)
        with closing(Store(str(self.db))) as store:
            for addr, key in [(one, new), (two, other)]:
                self.assertNotIn(key, json.dumps(configs))
                self.assertEqual(studio_credentials.for_request(store.db, self.project.key, configs[addr])["api_key"], key)
                with self.assertRaises(ValueError):
                    studio_credentials.for_request(store.db,self.project.key,dict(configs[addr],base="https://other.test"))
        for key in [old, other, new]:
            self.assertNotIn(key.encode(), self.db.read_bytes())
