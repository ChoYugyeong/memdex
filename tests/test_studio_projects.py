"""Tests for metadata-based project clustering and Antigravity transcript path inference."""
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from memdex import skills, studio_chats, studio_projects, studio_workspace
from memdex.studio_rpc import Studio


class StudioProjectsClusteringTests(unittest.TestCase):
    def test_clusters_by_git_remote_manifest_slug_and_isolates_container_and_temp(self):
        with tempfile.TemporaryDirectory() as tmp:
            dev = Path(tmp) / "Dev"
            dev.mkdir()

            # 1. Versioned folder family (strawberry-writer + P0.4/P0.5/P0.6)
            sw_base = dev / "strawberry-writer"
            sw_p5 = dev / "strawberry-writer-P0.5"
            sw_p6 = dev / "strawberry-writer-P0.6"
            for p in (sw_base, sw_p5, sw_p6):
                p.mkdir()

            # 2. Two folders sharing the exact same Git remote URL
            sh_a = dev / "shearwater"
            sh_src = sh_a / "source"
            sh_alt = dev / "agentkube"
            for p in (sh_src, sh_alt):
                (p / ".git").mkdir(parents=True)
                (p / ".git" / "config").write_text(
                    '[remote "origin"]\n\turl = https://github.com/example/shearwater.git\n',
                    encoding="utf-8",
                )

            # 3. Real project + deleted stale path inside another folder
            memdex = dev / "memdex"
            memdex.mkdir()
            (memdex / "pyproject.toml").write_text('[project]\nname = "memdex-mcp"\n', encoding="utf-8")
            yeop = dev / "yeopjari"
            yeop.mkdir()
            (yeop / "package.json").write_text(json.dumps({"name": "yeopjari", "dependencies": {"react": "19.0.0"}}), encoding="utf-8")
            stale_yeop = memdex / "yeopjari"  # does not exist on disk

            # 4. Temp / scratchpad folder
            temp_ws = Path(tmp) / "scratchpad" / "e2e" / "repo"
            temp_ws.mkdir(parents=True)

            def row(p: Path, msgs=0, tasks=0, seen=100.0):
                k = os.path.normcase(os.path.normpath(str(p)))
                return {"key": k, "name": p.name, "messages": msgs, "tasks": tasks,
                        "seen": seen, "checkouts": [str(p)], "codex": 0, "claude": 0, "antigravity": 0, "gemini": 0}

            groups = [
                row(dev, msgs=2, seen=500),
                row(memdex, msgs=60, tasks=20, seen=490),
                row(sh_a, msgs=50, tasks=70, seen=480),
                row(sh_src, msgs=2, seen=470),
                row(sh_alt, msgs=30, tasks=20, seen=460),
                row(yeop, msgs=40, tasks=15, seen=450),
                row(stale_yeop, msgs=0, tasks=0, seen=440),
                row(sw_base, msgs=3, seen=430),
                row(sw_p5, msgs=1, seen=420),
                row(sw_p6, msgs=1, seen=410),
                row(temp_ws, msgs=0, seen=400),
            ]
            # TemporaryDirectory itself resides under AppData\Local\Temp on Windows; narrow temp regex for fixture paths.
            with patch.object(studio_projects, "TEMP_PATH_PATTERNS", (re.compile(r"[\\/]scratchpad[\\/]", re.I),)):
                annotated = {r["key"]: r for r in studio_projects.annotate_groups(groups)}

            # Container folder C:\...\Dev is classified as workspace and stays separate
            dev_key = os.path.normcase(os.path.normpath(str(dev)))
            self.assertEqual(annotated[dev_key]["meta"]["category"], "workspace")
            self.assertEqual(annotated[dev_key]["cluster"]["size"], 1)

            # Strawberry-writer variants cluster together
            sw_keys = [os.path.normcase(os.path.normpath(str(p))) for p in (sw_base, sw_p5, sw_p6)]
            self.assertEqual({annotated[k]["cluster"]["id"] for k in sw_keys}, {annotated[sw_keys[0]]["cluster"]["id"]})
            self.assertEqual(annotated[sw_keys[0]]["cluster"]["size"], 3)

            # Shearwater, shearwater/source, and agentkube cluster together via git remote + subfolder
            sh_keys = [os.path.normcase(os.path.normpath(str(p))) for p in (sh_a, sh_src, sh_alt)]
            self.assertEqual({annotated[k]["cluster"]["id"] for k in sh_keys}, {annotated[sh_keys[0]]["cluster"]["id"]})
            self.assertEqual(annotated[sh_keys[0]]["cluster"]["primary"], sh_keys[0])

            # Non-existent memdex/yeopjari clusters with real yeopjari, NOT memdex
            yeop_key = os.path.normcase(os.path.normpath(str(yeop)))
            stale_key = os.path.normcase(os.path.normpath(str(stale_yeop)))
            memdex_key = os.path.normcase(os.path.normpath(str(memdex)))
            self.assertEqual(annotated[stale_key]["cluster"]["id"], annotated[yeop_key]["cluster"]["id"])
            self.assertNotEqual(annotated[stale_key]["cluster"]["id"], annotated[memdex_key]["cluster"]["id"])
            self.assertIn("react", annotated[yeop_key]["meta"]["stack"])
            self.assertIn("python", annotated[memdex_key]["meta"]["stack"])

            # Temp scratchpad classified as temp
            temp_key = os.path.normcase(os.path.normpath(str(temp_ws)))
            self.assertEqual(annotated[temp_key]["meta"]["category"], "temp")

    def test_antigravity_transcript_infers_cwd_and_cleans_user_request_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "demo-repo"
            (repo / ".git").mkdir(parents=True)
            (repo / "app.py").write_text("print(1)\n", encoding="utf-8")

            uid = "11111111-2222-3333-4444-555555555555"
            ag_home = Path(tmp) / "ag"
            log = ag_home / "brain" / uid / ".system_generated" / "logs" / "transcript.jsonl"
            log.parent.mkdir(parents=True)
            log.write_text("\n".join([
                json.dumps({
                    "type": "USER_INPUT",
                    "content": f"<USER_REQUEST>\n{repo} 개선해줘\n</USER_REQUEST>\n<ADDITIONAL_METADATA>x</ADDITIONAL_METADATA>",
                    "created_at": "2026-11-21T10:00:00Z",
                }),
                json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "content": "수정했습니다.",
                    "tool_calls": [{"name": "read_file", "arguments": {"Path": str(repo / "app.py")}}],
                    "created_at": "2026-11-21T10:01:00Z",
                }),
            ]) + "\n", encoding="utf-8")

            with patch.object(studio_chats, "_IGNORE_AG_FRAGMENTS", ("\\.gemini\\", "/.gemini/")):
                cwd, title = studio_chats._metadata("antigravity", uid, log, need_title=True)
            self.assertEqual(os.path.normcase(cwd), os.path.normcase(str(repo)))
            self.assertNotIn("<USER_REQUEST>", title)
            self.assertIn("개선해줘", title)

    def test_create_project_templates_validation_and_studio_rpc(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "workspace"
            base.mkdir()
            db = Path(tmp) / "studio.db"

            # Invalid / reserved names rejected
            for bad in ("", "   ", "..", ".hidden", "foo/bar", "a:b", "CON", "NUL"):
                with self.assertRaises(ValueError):
                    studio_projects.create_project(str(base), bad, template="empty", init_git=False, db=db)

            # Create python project via Studio RPC
            with patch.dict(os.environ, {"MEMDEX_HOME": tmp}):
                studio = Studio(db, 20)
                cur = studio.dispatch("folder", {"folder": str(base)})
                tok = cur["token"]
                self.assertTrue(studio.dispatch("defaultParent", {"token": tok}))
                created = studio.dispatch("createProject", {
                    "token": tok, "parent": str(base), "name": "demo-py",
                    "template": "python", "initGit": False, "initMemdex": True,
                })
                new_dir = Path(created["folder"])
                self.assertEqual(new_dir.name, "demo-py")
                self.assertTrue((new_dir / "pyproject.toml").is_file())
                self.assertTrue((new_dir / "main.py").is_file())
                self.assertTrue((new_dir / "tests" / "test_main.py").is_file())

                # Duplicate folder creation rejected
                with self.assertRaises(ValueError):
                    studio.dispatch("createProject", {
                        "token": created["token"], "parent": str(base), "name": "demo-py",
                        "template": "empty", "initGit": False,
                    })

                # Skill template produces a valid parseable SKILL.md
                sk = studio_projects.create_project(str(base), "my-agent-skill", template="skill", init_git=False, db=db)
                sk_file = Path(sk["folder"]) / "SKILL.md"
                self.assertTrue(sk_file.is_file())
                sname, sdesc = skills.parse(str(sk_file))
                self.assertEqual(sname, "my-agent-skill")
                self.assertIn("my-agent-skill", sdesc)

                # Web and node templates
                w = studio.dispatch("createProject", {
                    "token": created["token"], "parent": str(base), "name": "demo-web",
                    "template": "web", "initGit": False, "initMemdex": True,
                })
                self.assertTrue((Path(w["folder"]) / "index.html").is_file())
                n = studio_projects.create_project(str(base), "demo-node", template="node", init_git=False, db=db)
                self.assertTrue((Path(n["folder"]) / "index.js").is_file())

                # Both newly created projects persist in project groups even after switching away
                group_keys = {g["key"] for g in studio.dispatch("groups", {})}
                self.assertIn(created["key"], group_keys)
                self.assertIn(w["key"], group_keys)

                # Generated Python starter template's unit test passes out of the box
                import subprocess, sys
                py_test = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                    cwd=created["folder"], capture_output=True, text=True,
                )
                self.assertEqual(py_test.returncode, 0, py_test.stderr)

    def test_manual_project_grouping_merge_ungroup_color_bucket_and_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "Dev"
            p1, p2, p3 = base / "alpha-app", base / "beta-tool", base / "alpha-app-v2"
            for p in (p1, p2, p3):
                p.mkdir(parents=True)
            db = Path(tmp) / "studio.db"
            k1 = os.path.normcase(os.path.normpath(str(p1)))
            k2 = os.path.normcase(os.path.normpath(str(p2)))
            k3 = os.path.normcase(os.path.normpath(str(p3)))

            def make_rows():
                return [
                    {"key": k1, "name": p1.name, "messages": 5, "tasks": 1, "seen": 300.0, "checkouts": [str(p1)]},
                    {"key": k2, "name": p2.name, "messages": 2, "tasks": 0, "seen": 200.0, "checkouts": [str(p2)]},
                    {"key": k3, "name": p3.name, "messages": 1, "tasks": 0, "seen": 100.0, "checkouts": [str(p3)]},
                ]

            with patch.dict(os.environ, {"MEMDEX_HOME": tmp}), \
                 patch.object(studio_projects, "TEMP_PATH_PATTERNS", ()):
                studio = Studio(db, 20)
                tok = studio.dispatch("folder", {"folder": str(p1)})["token"]

                # 1. Drag-drop merge p1 + p2 into a custom group
                prefs = studio.dispatch("projectPrefs", {
                    "token": tok, "body": {"op": "merge", "sources": [k2], "targets": [k1], "name": "My Bundle", "color": "emerald"},
                })
                gid = next(iter(prefs["groups"]))
                ann = {r["key"]: r for r in studio_projects.annotate_groups(make_rows(), db=db)}
                self.assertEqual(ann[k1]["cluster"]["id"], gid)
                self.assertEqual(ann[k2]["cluster"]["id"], gid)
                self.assertEqual(ann[k1]["cluster"]["name"], "My Bundle")
                self.assertEqual(ann[k1]["cluster"]["color"], "emerald")
                self.assertTrue(ann[k1]["cluster"]["manual"])

                # 2. Rename & change color via update_group
                studio.dispatch("projectPrefs", {
                    "token": tok, "body": {"op": "update_group", "id": gid, "name": "Renamed Suite", "color": "amber"},
                })
                ann2 = {r["key"]: r for r in studio_projects.annotate_groups(make_rows(), db=db)}
                self.assertEqual(ann2[k1]["cluster"]["name"], "Renamed Suite")
                self.assertEqual(ann2[k1]["cluster"]["color"], "amber")

                # 3. Ungroup p2 -> separates it cleanly
                studio.dispatch("projectPrefs", {"token": tok, "body": {"op": "ungroup", "key": k2}})
                ann3 = {r["key"]: r for r in studio_projects.annotate_groups(make_rows(), db=db)}
                self.assertNotEqual(ann3[k2]["cluster"]["id"], gid)
                self.assertTrue(ann3[k2]["meta"]["ungrouped"])

                # 4. Hide p2 into temp bucket + pin p1
                studio.dispatch("projectPrefs", {"token": tok, "body": {"op": "set_bucket", "key": k2, "bucket": "temp"}})
                studio.dispatch("projectPrefs", {"token": tok, "body": {"op": "toggle_pin", "key": k1}})
                ann4 = {r["key"]: r for r in studio_projects.annotate_groups(make_rows(), db=db)}
                self.assertEqual(ann4[k2]["meta"]["category"], "temp")
                self.assertTrue(ann4[k1]["cluster"]["pinned"])

                # 5. Restore all back to automatic clustering (alpha-app + alpha-app-v2 auto-group again!)
                studio.dispatch("projectPrefs", {"token": tok, "body": {"op": "restore_auto"}})
                ann5 = {r["key"]: r for r in studio_projects.annotate_groups(make_rows(), db=db)}
                self.assertEqual(ann5[k1]["cluster"]["id"], ann5[k3]["cluster"]["id"])
                self.assertFalse(ann5[k1]["cluster"]["manual"])
                self.assertEqual(ann5[k2]["meta"]["category"], "active")

    def test_ai_auto_file_selection_tolerates_prose_backslashes_and_large_repos(self):
        # Prose around JSON + Windows backslashes + leading ./
        parsed = studio_workspace.parse_json(
            'Sure, here is the best file:\n```json\n{"path": "./src\\\\App.py"}\n```\nHope that helps!'
        )
        self.assertEqual(parsed["path"], "./src\\App.py")
        cands = ["src/app.py", "src/utils.py", "README.md"]
        self.assertEqual(studio_workspace._match_candidate(parsed["path"], cands), "src/app.py")
        self.assertEqual(studio_workspace._match_candidate("utils.py", cands), "src/utils.py")

        # Trailing text after raw JSON object
        parsed2 = studio_workspace.parse_json('{"path": "README.md"} <- selected because docs')
        self.assertEqual(parsed2["path"], "README.md")

        # Large repo (>10KB path list) still shortlists cleanly for :auto instead of failing
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bigrepo"
            root.mkdir()
            (root / "target_auth.py").write_text("def login(): return True\n", encoding="utf-8")
            for i in range(420):
                p = root / f"module_long_directory_name_{i:03d}" / f"component_helper_file_{i:03d}.py"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(f"x = {i}\n", encoding="utf-8")
            from contextlib import closing
            from memdex.project import resolve
            from memdex.store import Store
            proj = resolve(root)
            db = Path(tmp) / "big.db"
            with closing(Store(str(db))) as store, store.db:
                studio_workspace.attach(store.db, proj, 1, ":auto", ["model:antigravity"], "Fix target_auth login bug")
                req = studio_workspace.request(store.db, 1)
                shortlisted = json.loads(req["candidates"])
                self.assertIn("target_auth.py", shortlisted)
                self.assertLessEqual(len(json.dumps(shortlisted).encode("utf-8")), 10000)


if __name__ == "__main__":
    unittest.main()
