"""Tests for Antigravity integration, multi-model Gemini support, and cross-harness auto-handoff."""
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from memdex import autohandoff, connect, review_providers, skills, studio_models
from memdex.project import resolve
from memdex.studio_rpc import Studio


class AntigravityAndGeminiTests(unittest.TestCase):
    def test_connect_clients_includes_antigravity(self):
        slugs = {c.slug: c for c in connect.clients()}
        self.assertIn("antigravity", slugs)
        self.assertTrue(slugs["antigravity"].path.replace("\\", "/").endswith(".gemini/config/mcp_config.json"))

    def test_review_provider_selection_supports_gemini_and_antigravity(self):
        self.assertEqual(review_providers.selection("gemini", ""), "gemini-4-hydrogen")
        self.assertEqual(review_providers.selection("gemini", "gemini-4-argon"), "gemini-4-argon")
        self.assertEqual(review_providers.selection("antigravity", ""), "gemini-4-hydrogen")
        self.assertEqual(review_providers.selection("antigravity", "gemini-4-carbon"), "gemini-4-carbon")

    def test_gemini_native_models_catalog_filters_deprecated_and_includes_curated(self):
        raw = json.dumps({
            "models": [
                {"name": "models/gemini-2.0-flash"},
                {"name": "models/gemini-1.5-pro"},
                {"name": "models/gemini-4-argon"},
                {"name": "models/gemini-3.8-flash"},
                {"name": "models/gemini-custom-preview"},
            ]
        }).encode("utf-8")
        with patch.object(studio_models, "build_opener") as build:
            build.return_value.open.return_value = BytesIO(raw)
            choices = studio_models.compatible_choices({
                "provider": "gemini-api",
                "base": "https://generativelanguage.googleapis.com/v1",
                "api_key": "test-key",
            })
        self.assertIn("gemini-4-neon", choices)
        self.assertIn("gemini-4-neon:high", choices)
        self.assertIn("gemini-4-neon:low", choices)
        self.assertIn("gemini-4-carbon", choices)
        self.assertIn("gemini-4-argon", choices)
        self.assertIn("gemini-4-hydrogen", choices)
        self.assertIn("gemini-3.8-flash", choices)
        self.assertIn("gemini-custom-preview", choices)
        self.assertNotIn("gemini-2.0-flash", choices)
        self.assertNotIn("gemini-1.5-pro", choices)

    def test_gemini_4_neon_thinking_levels_and_antigravity_cli_mapping(self):
        self.assertIn("gemini-4-neon", studio_models.GEMINI_MODELS)
        self.assertIn("gemini-4-neon:high", studio_models.GEMINI_MODELS)
        self.assertIn("gemini-4-neon:low", studio_models.GEMINI_MODELS)
        self.assertIn("gemini-4-neon", studio_models.ANTIGRAVITY_MODELS)
        self.assertIn("gemini-4-neon:high", studio_models.ANTIGRAVITY_MODELS)
        self.assertIn("gemini-4-neon:low", studio_models.ANTIGRAVITY_MODELS)
        self.assertEqual(studio_models.MODELS["model:antigravity"], "gemini-4-neon")

        # Interactions API splits ':high' suffix into model="gemini-4-neon" + thinking_level="high"
        with patch.dict(os.environ, {"GEMINI_API_KEY": "neon-key"}), \
             patch.object(studio_models, "build_opener") as build:
            build.return_value.open.return_value = BytesIO(json.dumps({
                "status": "completed",
                "steps": [{"type": "model_output", "content": [{"type": "text", "text": "neon high ok"}]}],
            }).encode("utf-8"))
            state, text = studio_models.run_gemini_interactions(
                {"model": "gemini-4-neon:high", "api_key": "neon-key"}, "solve", "sys", 10
            )
            req = build.return_value.open.call_args.args[0]
            payload = json.loads(req.data.decode("utf-8"))
        self.assertEqual((state, text), ("completed", "neon high ok"))
        self.assertEqual(payload["model"], "gemini-4-neon")
        self.assertEqual(payload["generation_config"], {"thinking_level": "high"})

        # Antigravity CLI maps gemini-4-neon:high -> "Gemini 4 Neon (High)"
        with patch.object(studio_models, "antigravity_command", return_value=["agy"]), \
             patch.object(studio_models.subprocess, "run") as cli:
            cli.return_value.returncode = 0
            cli.return_value.stdout = '{"event":"result","result":{"status":"SUCCESS","response":"neon agy ok"}}'
            cli.return_value.stderr = ""
            state, text = studio_models.run_antigravity(Path("."), "hello", "gemini-4-neon:high", "sys", 10)
            argv = cli.call_args.args[0]
        self.assertEqual((state, text), ("completed", "neon agy ok"))
        self.assertIn("Gemini 4 Neon (High)", argv)

    def test_gemini_openai_compat_base_still_uses_chat_completions(self):
        resp = json.dumps({"choices": [{"message": {"content": "compat ok"}}]}).encode("utf-8")
        with patch.object(studio_models, "build_opener") as build:
            build.return_value.open.return_value = BytesIO(resp)
            state, text = studio_models.run_compatible({
                "provider": "gemini-api",
                "base": "https://generativelanguage.googleapis.com/v1beta/openai",
                "model": "gemini-4-hydrogen",
                "api_key": "test-key",
            }, "hi", "sys", 5)
            req = build.return_value.open.call_args.args[0]
        self.assertEqual((state, text), ("completed", "compat ok"))
        self.assertTrue(req.full_url.endswith("/v1beta/openai/chat/completions"))

    def test_autohandoff_reads_antigravity_and_codex_transcripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)  # CI temp is a symlink or a short name
            root = Path(tmp) / "repo"
            root.mkdir()
            project = resolve(root)
            ag_log = Path(tmp) / "ag.jsonl"
            ag_log.write_text("\n".join([
                json.dumps({"type": "USER_INPUT", "content": "Add Gemini 4 support", "created_at": "2026-11-20T10:00:00Z"}),
                json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "content": "Updated studio_models.py with Gemini 4.",
                    "created_at": "2026-11-20T10:01:00Z",
                    "tool_calls": [{"name": "edit_file", "arguments": {"Path": str(root / "memdex/studio_models.py")}}],
                }),
            ]) + "\n", encoding="utf-8")
            parsed_ag = autohandoff.read_transcript(str(ag_log), project)
            self.assertEqual(parsed_ag["prompts"][0][1], "Add Gemini 4 support")
            self.assertEqual(parsed_ag["last"], "Updated studio_models.py with Gemini 4.")
            self.assertIn(os.path.normpath(str(root / "memdex/studio_models.py")), parsed_ag["edited"])

            codex_log = Path(tmp) / "codex.jsonl"
            codex_log.write_text("\n".join([
                json.dumps({"type": "response_item", "timestamp": "2026-11-20T11:00:00Z",
                            "payload": {"type": "message", "role": "user",
                                        "content": [{"type": "input_text", "text": "Fix lock check"}]}}),
                json.dumps({"type": "response_item", "timestamp": "2026-11-20T11:01:00Z",
                            "payload": {"type": "custom_tool_call", "name": "apply_patch",
                                        "input": "*** Begin Patch\n*** Update File: memdex/cli.py\n@@\n*** End Patch"}}),
                json.dumps({"type": "response_item", "timestamp": "2026-11-20T11:02:00Z",
                            "payload": {"type": "message", "role": "assistant",
                                        "content": [{"type": "output_text", "text": "Lock check fixed."}]}}),
            ]) + "\n", encoding="utf-8")
            parsed_codex = autohandoff.read_transcript(str(codex_log), project)
            self.assertEqual(parsed_codex["prompts"][0][1], "Fix lock check")
            self.assertEqual(parsed_codex["last"], "Lock check fixed.")
            self.assertIn(os.path.normpath(str(root / "memdex/cli.py")), parsed_codex["edited"])

    def test_custom_model_update_remove_and_studio_skills_rpc(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            (root / "skills" / "demo-craft").mkdir(parents=True)
            (root / "skills" / "demo-craft" / "SKILL.md").write_text(
                "---\nname: demo-craft\ndescription: Demo IDE skill.\n---\n\n# Body\nSecret instructions.\n",
                encoding="utf-8",
            )
            db = Path(tmp) / "studio.db"
            with patch.dict(os.environ, {"MEMDEX_HOME": tmp}):
                studio = Studio(db, 20)
                cur = studio.dispatch("folder", {"folder": str(root)})
                tok = cur["token"]
                added = studio.dispatch("write", {"token": tok, "action": "model/add", "body": {
                    "name": "My Gemini", "provider": "antigravity", "model": "gemini-4-hydrogen"}})
                mid = added["id"]
                updated = studio.dispatch("write", {"token": tok, "action": "model/update", "body": {
                    "id": mid, "name": "My Gemini 4 Carbon", "model": "gemini-4-carbon"}})
                self.assertEqual(updated["id"], mid)
                self.assertEqual(updated["name"], "My Gemini 4 Carbon")
                self.assertEqual(updated["model"], "gemini-4-carbon")
                self.assertEqual(studio.dispatch("read", {"token": tok, "endpoint": "state"})["customModels"][mid],
                                 "My Gemini 4 Carbon")
                removed = studio.dispatch("write", {"token": tok, "action": "model/remove", "body": {"id": mid}})
                self.assertTrue(removed["removed"])
                self.assertNotIn(mid, studio.dispatch("read", {"token": tok, "endpoint": "state"})["customModels"])

                # Skills scan / list / show via Studio RPC keeps unapproved body withheld.
                with patch.object(skills, "HOME_ROOTS", {}):
                    rep = studio.dispatch("write", {"token": tok, "action": "skills/scan", "body": {}})
                self.assertGreaterEqual(rep["found"], 1)
                listed = studio.dispatch("read", {"token": tok, "endpoint": "skills/list"})
                demo = next(r for r in listed if r["name"] == "demo-craft")
                self.assertFalse(demo["approved"])
                shown = studio.dispatch("read", {"token": tok, "endpoint": f"skills/show/{demo['id']}"})
                self.assertEqual(shown["name"], "demo-craft")
                self.assertFalse(shown["approved"])
                self.assertEqual(shown["body"], "")

    def test_project_ide_studio_craft_skill_is_valid(self):
        skill_file = Path(__file__).resolve().parents[1] / "skills" / "ide-studio-craft" / "SKILL.md"
        self.assertTrue(skill_file.is_file())
        name, desc = skills.parse(str(skill_file))
        self.assertEqual(name, "ide-studio-craft")
        self.assertIn("Memdex Studio", desc)


if __name__ == "__main__":
    unittest.main()
