"""Problems found in a month of real use on one machine: lock waits, a wrong skill cue, several open
threads in one folder, and a database that was never backed up. Temporary databases only."""
import contextlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from memdex import autohandoff, database, skills
from memdex import cli as cli_module
from memdex.cli import main
from memdex.project import resolve
from memdex.store import Store
from memdex.tools import other_threads, render_brief


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "home")
        self.root = os.path.join(self.tmp, "proj")
        os.makedirs(self.root)
        self.path = os.path.join(self.tmp, "db", "memdex.db")
        self.store = Store(self.path)
        self.project = resolve(self.root)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        # A hook reads its host's JSON from stdin; under a test runner that is a pipe nobody closes.
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(cli_module, "_hook_payload", return_value={}):
            code = main([*args, "--path", self.root, "--agent", "qa", "--db", self.path])
        return code, out.getvalue(), err.getvalue()

    @contextlib.contextmanager
    def writer(self):
        """Another process in the middle of a write: holds the one write lock until the block ends."""
        other = sqlite3.connect(self.path, timeout=1)
        other.execute("BEGIN IMMEDIATE")
        try:
            yield other
        finally:
            other.rollback()
            other.close()


class OpenWhileAnotherWritesTests(Base):
    def test_opening_does_not_wait_for_the_write_lock(self):
        with self.writer():
            started = time.monotonic()
            second = Store(self.path)
            waited = time.monotonic() - started
            try:
                self.assertEqual(second.db.execute("SELECT count(*) FROM notes").fetchone()[0], 0)
            finally:
                second.close()
        self.assertLess(waited, 2.0)  # it used to wait out the lock: ten seconds, then "database is locked"

    def test_an_old_row_is_still_repaired_on_open(self):
        nid = self.store.add_note(self.project, "note", "old", "body", "qa")
        self.store.db.execute("UPDATE notes SET archived=1, archived_at=NULL, updated_at=NULL WHERE id=?", (nid,))
        self.store.db.commit()
        again = Store(self.path)
        try:
            row = again.db.execute("SELECT archived_at, updated_at FROM notes WHERE id=?", (nid,)).fetchone()
        finally:
            again.close()
        self.assertIsNotNone(row["archived_at"])
        self.assertIsNotNone(row["updated_at"])

    def test_a_busy_database_is_one_line_not_a_traceback(self):
        busy = sqlite3.OperationalError("database is locked")
        with mock.patch.object(cli_module, "cmd_stats", side_effect=busy):
            code, out, err = self.cli("stats")
        self.assertEqual(code, 75)
        self.assertIn("database is busy", err)
        self.assertEqual(out, "")

    def test_a_busy_database_does_not_fail_a_hook(self):
        busy = sqlite3.OperationalError("database is locked")
        with mock.patch.object(cli_module, "cmd_hook", side_effect=busy):
            code, out, _ = self.cli("hook", "session-start")
            self.assertEqual(code, 0)
            self.assertIn("call project_brief", out)  # the agent reads stdout: tell it the brief is missing
            code, out, err = self.cli("hook", "pre-edit")
        self.assertEqual((code, out), (0, ""))  # exit 2 would block the edit over a check that could not run
        self.assertIn("database is busy", err)

    def test_another_error_is_not_swallowed(self):
        with mock.patch.object(cli_module, "cmd_stats", side_effect=sqlite3.OperationalError("no such table: x")):
            with self.assertRaises(sqlite3.OperationalError):
                self.cli("stats")


class SkillScanLockTests(Base):
    def skill(self, name, text="does a thing"):
        folder = os.path.join(self.home, ".claude", "skills", name)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write(f"---\nname: {name}\ndescription: {text}\n---\n\nbody\n")

    def test_the_walk_holds_no_write_lock(self):
        for i in range(4):
            self.skill(f"skill-{i}")
        seen = []
        real = skills.parse

        def parse(path):
            # While the scan is still reading files, another process must be able to write.
            other = sqlite3.connect(self.path, timeout=0.2)
            try:
                other.execute("BEGIN IMMEDIATE")
                other.rollback()
                seen.append(True)
            except sqlite3.OperationalError:
                seen.append(False)
            finally:
                other.close()
            return real(path)

        with mock.patch.object(skills, "parse", side_effect=parse):
            rep = skills.scan(self.store, "claude", self.root, home=self.home)
        self.assertEqual(rep["found"], 4)
        self.assertEqual(seen, [True] * 4)

    def test_a_skill_that_moved_folders_stays_in_the_registry(self):
        self.skill("mover")
        skills.scan(self.store, "claude", self.root, home=self.home)
        base = os.path.join(self.home, ".claude", "skills")
        os.rename(os.path.join(base, "mover"), os.path.join(base, "moved-here"))
        skills.scan(self.store, "claude", self.root, home=self.home)
        rows = self.store.db.execute("SELECT name, path FROM skills").fetchall()
        self.assertEqual([r["name"] for r in rows], ["mover"])
        self.assertIn("moved-here", rows[0]["path"])


class SkillCueTests(Base):
    def seed(self):
        skills.share(self.store, "claude", "doc-pipeline", "사용자가 준 문서를 정리해 보관한다")
        skills.share(self.store, "claude", "notion-router", "사용자가 말한 내용을 노션에 넣는다")
        skills.share(self.store, "claude", "deploy", "ship the service to staging for the user")
        skills.share(self.store, "claude", "office", "word excel documents for the user")

    def test_one_ordinary_word_of_a_sentence_is_not_a_cue(self):
        self.seed()
        with mock.patch("memdex.skills.embed.embed", return_value=None):
            self.assertEqual(skills.suggest(self.store, [], text="사용자가 인용 문장을 지울지 결정"), [])
            self.assertEqual(skills.suggest(self.store, [], text="ask the user which one to keep"), [])

    def test_a_word_in_a_skill_name_is(self):
        self.seed()
        with mock.patch("memdex.skills.embed.embed", return_value=None):
            found = skills.suggest(self.store, [], text="deploy the branch after the user confirms")
        self.assertEqual([m["name"] for m in found], ["deploy"])

    def test_two_specific_words_are(self):
        self.seed()
        with mock.patch("memdex.skills.embed.embed", return_value=None):
            found = skills.suggest(self.store, [], text="정리해 둔 문서를 다시 보관한다")
        self.assertEqual([m["name"] for m in found], ["doc-pipeline"])

    def test_a_word_most_skills_use_is_not(self):
        for i in range(12):
            skills.share(self.store, "claude", f"tool-{i}", "review changes carefully before merge")
        with mock.patch("memdex.skills.embed.embed", return_value=None):
            self.assertEqual(skills.suggest(self.store, [], text="review changes on the branch"), [])

    def test_the_brief_no_longer_cues_on_the_next_line_wording(self):
        self.seed()
        self.store.add_note(self.project, "handoff", "문서 옮김",
                            "Done: 문서 옮김\nNext: 사용자가 남은 문장을 지울지 결정", "claude")
        with mock.patch("memdex.skills.embed.embed", return_value=None):
            text = render_brief(self.store, self.project, "claude", home=self.home)
        self.assertNotIn("skills for what's next", text)
        self.assertIn("do first: 사용자가", text)


class OtherThreadsTests(Base):
    def handoff(self, title, nxt, age_hours=1.0, author="claude"):
        nid = self.store.add_note(self.project, "handoff", title, f"Done: {title}\nNext: {nxt}", author)
        self.store.db.execute("UPDATE notes SET created_at=? WHERE id=?", (time.time() - age_hours * 3600, nid))
        self.store.db.commit()
        return nid

    def brief(self):
        return render_brief(self.store, self.project, "claude", home=self.home, max_chars=0)

    def test_the_newest_handoff_of_each_other_thread_is_named(self):
        self.handoff("원룸 시트 책상 변경", "배송비 확인", 30)
        room = self.handoff("원룸 시트 옷장 확정", "행거 높이 문의", 20)
        psd = self.handoff("핸드아웃 PSD v6 3차", "도장 텍스트화 여부 결정", 10)
        self.handoff("노션으로 노트 옮김", "인용 문장을 지울지 결정", 1)
        text = self.brief()
        self.assertIn("other open threads", text)
        self.assertIn(f"#{psd} ", text)
        self.assertIn(f"#{room} ", text)
        self.assertIn("행거 높이 문의", text)
        self.assertNotIn("배송비 확인", text)  # the older handoff of the same thread

    def test_a_project_with_one_thread_gets_no_line(self):
        self.handoff("PSD v6 2차 손글씨", "3차 진행", 5)
        self.handoff("PSD v6 3차 도장", "4차 진행", 1)
        self.assertNotIn("other open threads", self.brief())

    def test_old_handoffs_and_drafts_are_left_out(self):
        self.handoff("migration plan written", "run it on staging", 24 * 9)
        self.handoff("auto: fix the login page", "Uncommitted: a.py.", 3)
        shown = self.handoff("release notes drafted", "publish", 1)
        row = self.store.db.execute("SELECT * FROM notes WHERE id=?", (shown,)).fetchone()
        self.assertEqual(other_threads(self.store, self.project, row), [])

    def test_at_most_three_and_the_setting_turns_it_off(self):
        for i, word in enumerate(["alpha", "bravo", "charlie", "delta", "echo"]):
            self.handoff(f"{word} work part one", f"continue {word}", 10 - i)
        self.assertEqual(self.brief().count("→ continue "), 3)
        with mock.patch.dict(os.environ, {"MEMDEX_THREAD_DAYS": "0"}):
            self.assertNotIn("other open threads", self.brief())

    def test_a_task_brief_does_not_list_them(self):
        self.handoff("alpha work part one", "continue alpha", 5)
        self.handoff("bravo work part one", "continue bravo", 1)
        text = render_brief(self.store, self.project, "claude", home=self.home, task="fix the parser")
        self.assertNotIn("other open threads", text)


class AutoBackupTests(Base):
    def age_first_session(self, days):
        self.store.touch_session(self.project, "claude")
        self.store.db.execute("UPDATE sessions SET started_at=?", (time.time() - days * 86400,))
        self.store.db.commit()

    @property
    def folder(self):
        return Path(self.path).parent / "backups"

    def test_a_new_database_is_not_due(self):
        self.store.touch_session(self.project, "claude")
        self.assertFalse(database.backup_due(self.path))
        self.assertIsNone(database.auto_backup(self.path))
        self.assertFalse(self.folder.exists())

    def test_a_database_in_use_for_a_day_gets_its_first_snapshot(self):
        self.age_first_session(2)
        result = database.auto_backup(self.path)
        self.assertTrue(Path(result["path"]).name.startswith(database.AUTO_PREFIX))
        self.assertEqual(result["integrity"], "ok")
        self.assertFalse(database.backup_due(self.path))  # the snapshot just taken is the newest
        self.assertIsNone(database.auto_backup(self.path))

    def test_a_manual_snapshot_counts_as_recent_and_is_never_removed(self):
        self.age_first_session(2)
        manual = Path(database.backup_database(self.path)["path"])
        self.assertFalse(database.backup_due(self.path))
        old = time.time() - 5 * 86400
        os.utime(manual, (old, old))
        for _ in range(3):
            made = Path(database.auto_backup(self.path, keep=1)["path"])
            past = time.time() - 2 * 86400
            os.utime(made, (past, past))
        names = sorted(p.name for p in self.folder.glob("*.db"))
        self.assertIn(manual.name, names)
        self.assertEqual(len([n for n in names if n.startswith(database.AUTO_PREFIX)]), 1)
        self.assertEqual(len(list(self.folder.glob(database.AUTO_PREFIX + "*.json"))), 1)

    def test_zero_days_turns_it_off(self):
        self.age_first_session(9)
        with mock.patch.dict(os.environ, {"MEMDEX_AUTO_BACKUP": "0"}):
            self.assertIsNone(database.auto_backup(self.path))
            code, out, _ = self.cli("backup", "--auto")
        self.assertEqual(code, 0)
        self.assertIn("off", out)

    def test_the_cli_takes_the_due_snapshot(self):
        self.age_first_session(2)
        code, out, _ = self.cli("backup", "--auto")
        self.assertEqual(code, 0)
        self.assertIn(database.AUTO_PREFIX, out)
        code, out, _ = self.cli("backup", "--auto")
        self.assertIn("nothing due", out)

    def test_session_start_starts_it_only_when_due(self):
        with mock.patch.object(cli_module, "_spawn_backup") as spawn:
            self.cli("hook", "session-start")
            spawn.assert_not_called()  # seconds old: nothing to save yet
            self.age_first_session(2)
            code, out, _ = self.cli("hook", "session-start")
            self.assertEqual(code, 0)
            self.assertIn("memdex ·", out)
            spawn.assert_called_once_with(self.path)

    def test_a_snapshot_that_cannot_start_does_not_fail_the_hook(self):
        self.age_first_session(2)
        with mock.patch.object(cli_module, "_spawn_backup", side_effect=OSError("no process")):
            code, out, _ = self.cli("hook", "session-start")
        self.assertEqual(code, 0)
        self.assertIn("memdex ·", out)



class ShortWordRankingTests(Base):
    """Korean nouns are mostly two characters, under the trigram index's reach: those queries go through
    LIKE, which has no rank of its own."""

    def note(self, title, body):
        return self.store.add_note(self.project, "note", title, body, "qa")

    def ids(self, query, limit=5):
        return [h["id"] for h in self.store.search(self.project, query, limit=limit) if h["src"] == "note"]

    def test_the_note_about_the_words_comes_before_one_that_mentions_them(self):
        for i in range(12):
            self.note(f"회의 기록 {i}", "지난 주 원룸 이야기와 시트 정리가 잠깐 나왔다")
        target = self.note("원룸 시트 옷장 확정", "원룸 시트에서 옷장을 행거로 바꿨다. 원룸 시트 최종 목록 반영")
        for i in range(12):
            self.note(f"다른 기록 {i}", "시트 얘기, 원룸 얘기")
        self.assertEqual(self.ids("원룸 시트")[0], target)

    def test_a_row_with_every_word_comes_before_rows_with_one(self):
        both = self.note("정리", "행거 높이 문의 필요")
        for i in range(8):
            self.note(f"행거 {i}", "행거 행거 행거 행거")
        self.store.db.execute("UPDATE notes SET created_at=created_at-100000 WHERE id=?", (both,))
        self.store.db.commit()
        hits = self.store._fts_hits(self.project, "행거 높이", 5, op_first="OR")
        self.assertEqual(hits[0][1], str(both))

    def test_the_newer_of_two_equal_matches_is_first(self):
        old = self.note("배송 확인", "책상 배송 일정")
        new = self.note("배송 확인", "책상 배송 일정")
        self.assertEqual(self.ids("책상 배송")[:2], [new, old])

    def test_a_single_latin_letter_is_not_a_search_term(self):
        for i in range(10):
            self.note(f"plain note {i}", "a banana and a papaya")
        target = self.note("책상 주문", "책상 배송 확인")
        hits = self.store._fts_hits(self.project, "a 책상", 5, op_first="OR")
        self.assertEqual([ref for _, ref, _ in hits], [str(target)])

    def test_a_title_that_holds_the_whole_query_outranks_a_passing_mention(self):
        self.note("handout vectorizing", "shapes traced; photoshop was only used to open the files. photoshop photoshop")
        target = self.note("photoshop startup hang", "main thread spins while reading preferences")
        self.note("figma import", "exported from photoshop, then imported")
        self.assertEqual(self.ids("photoshop")[0], target)


class OneProgramTwoNamesTests(Base):
    def transcript(self, *rows):
        path = os.path.join(self.tmp, "t.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return path

    def user(self, text, at):
        return {"type": "user", "timestamp": at, "message": {"role": "user", "content": text}}

    def edit(self, rel, at):
        return {"type": "assistant", "timestamp": at, "message": {"role": "assistant", "content": [
            {"type": "text", "text": "done"},
            {"type": "tool_use", "name": "Edit", "input": {"file_path": os.path.join(self.root, rel)}}]}}

    def test_a_handoff_written_as_claude_code_stops_the_draft_for_claude(self):
        now = time.time()
        log = self.transcript(self.user("label the mail", now - 600), self.edit("a.py", now - 500))
        self.store.add_note(self.project, "handoff", "labels made", "Done: labels made\nNext: check tomorrow",
                            "claude-code@proj")
        made = autohandoff.draft(self.store, self.project, "claude@proj", log, session="abc12345")
        self.assertIsNone(made)  # it used to draft "ended without a handoff" over the one just written

    def test_another_program_still_gets_its_draft(self):
        now = time.time()
        log = self.transcript(self.user("label the mail", now - 600), self.edit("a.py", now - 500))
        self.store.add_note(self.project, "handoff", "labels made", "Done: x\nNext: y", "codex@proj")
        made = autohandoff.draft(self.store, self.project, "claude@proj", log, session="abc12345")
        self.assertIn("ended without a handoff", made["body"])

    def test_names(self):
        self.assertTrue(autohandoff.same_program("claude@repo", "claude-code@repo"))
        self.assertFalse(autohandoff.same_program("claude@repo", "claude-code@other"))
        self.assertFalse(autohandoff.same_program("claude@repo", "codex@repo"))
        self.assertFalse(autohandoff.same_program("lead@repo", "reviewer@repo"))

    def test_the_edit_hook_does_not_block_on_the_same_programs_lock(self):
        target = os.path.join(self.root, "a.py")
        Path(target).write_text("x = 1\n", encoding="utf-8")
        self.store.index(self.project)
        self.store.claim(self.project, "claude-code@proj", ["a.py"], "editing", exclusive=True)
        payload = {"tool_input": {"file_path": target}, "cwd": self.root}
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(cli_module, "_hook_payload", return_value=payload):
            mine = main(["hook", "pre-edit", "--path", self.root, "--agent", "claude@proj", "--db", self.path])
            theirs = main(["hook", "pre-edit", "--path", self.root, "--agent", "codex@proj", "--db", self.path])
        self.assertEqual(mine, 0)
        self.assertEqual(theirs, 2)

    def test_a_draft_is_titled_by_the_request_not_by_its_attachments(self):
        now = time.time()
        asked = '@"C:\\Users\\me\\Downloads\\spec v2 (1).xlsx" @"C:\\Users\\me\\plan.md" 요구사항을 표로 정리해줘'
        log = self.transcript(self.user(asked, now - 600), self.edit("a.py", now - 500))
        made = autohandoff.draft(self.store, self.project, "claude@proj", log, session="abc12345")
        self.assertEqual(made["title"], "auto: 요구사항을 표로 정리해줘")
        self.assertEqual(autohandoff._prompt_text("@notes.md"), "@notes.md")  # nothing but a file: keep it


class StudioFieldTests(Base):
    """What Studio's backend showed on a machine with a few hundred chats and notes, mostly Korean."""

    def note(self, title, body):
        return self.store.add_note(self.project, "note", title, body, "qa")

    def found(self, query):
        from memdex import collector
        self.store.db.commit()
        return [n["id"] for n in collector.status(self.path, self.project, query)["notes"]]

    def test_memory_search_takes_words_in_any_order(self):
        both = self.note("VLAN 3009 필터", "macvtap 에서 VLAN 을 거는 곳")
        one = self.note("게이트웨이", "macvtap VM 의 기본 경로")
        self.note("무관", "다른 이야기")
        self.assertEqual(self.found("필터 VLAN"), [both])          # one phrase before: nothing
        self.assertEqual(set(self.found("macvtap")), {both, one})
        self.assertEqual(self.found("게이트웨이 없는말"), [one])      # no note has both: any of them
        self.assertEqual(self.found("100%"), [])                    # LIKE wildcards are text

    def test_memory_list_without_a_search_is_newest_first(self):
        first = self.note("a", "x")
        second = self.note("b", "y")
        self.store.db.execute("UPDATE notes SET created_at=created_at-50 WHERE id=?", (first,))
        self.assertEqual(self.found(""), [second, first])

    def test_a_chat_apps_scratch_folder_is_temporary(self):
        from memdex import studio_projects
        temp = r"c:\users\me\appdata\local\claude-data\claude_ab12\scratch-2026-12-15-379b46"
        self.assertTrue(studio_projects._is_temp_path(temp))
        self.assertFalse(studio_projects._is_temp_path(r"c:\dev\scratch-notes"))
        self.assertFalse(studio_projects._is_temp_path(r"c:\dev\scratch-2026-12-15-379b46\app"))

    def test_studio_does_not_start_in_a_scratch_folder(self):
        from memdex.studio_rpc import Studio
        scratch = Path(self.tmp) / "scratch-2026-12-15-379b46"
        scratch.mkdir()
        newer = resolve(str(scratch))
        self.store.add_note(self.project, "note", "kept", "x", "qa")
        self.store.add_note(newer, "note", "one-off", "x", "qa")
        self.store.db.execute("UPDATE notes SET created_at=created_at+500 WHERE project=?", (newer.key,))
        self.store.db.commit()
        studio = Studio(self.path, 25)
        studio.settings = Path(self.tmp) / "none.txt"
        studio.chats = mock.Mock(groups=lambda: {}, cursors={})
        with mock.patch("memdex.studio_projects._is_temp_path",
                        side_effect=lambda p: "scratch-2026-12-15-379b46" in p):
            self.assertEqual(studio.dispatch("initial", {})["key"], self.project.key)

    def test_chat_headers_are_kept_between_runs(self):
        from memdex import studio_chats
        claude = Path(self.tmp) / "claude"
        uid = "11111111-2222-4333-8444-555555555555"
        log = claude / "projects" / "any" / (uid + ".jsonl")
        log.parent.mkdir(parents=True)
        # The project's own root: a CI temp folder is a symlink or a short name, and a chat is filed under
        # the folder as its transcript spells it.
        row = {"sessionId": uid, "cwd": self.project.root, "type": "user",
               "message": {"role": "user", "content": [{"type": "text", "text": "first question"}]}}
        log.write_text(json.dumps(row) + "\n", encoding="utf-8")
        cache = Path(self.tmp) / "studio-chats.json"
        homes = dict(codex=Path(self.tmp) / "codex", claude=claude, antigravity=Path(self.tmp) / "ag",
                     gemini=Path(self.tmp) / "gem", cache=cache)
        first = studio_chats.LocalChats(**homes)
        listed = first.listing(self.project.key)
        self.assertEqual([c["title"] for c in listed], ["first question"])
        self.assertTrue(cache.is_file())

        with mock.patch.object(studio_chats, "_metadata", side_effect=AssertionError("read again")):
            again = studio_chats.LocalChats(**homes)
            self.assertEqual(again.listing(self.project.key), listed)

        with open(log, "a", encoding="utf-8") as f:      # a changed file is read again
            f.write(json.dumps({"sessionId": uid, "type": "custom-title", "customTitle": "renamed"}) + "\n")
        third = studio_chats.LocalChats(**homes)
        self.assertEqual([c["title"] for c in third.listing(self.project.key)], ["renamed"])

        cache.write_text("{not json", encoding="utf-8")  # a damaged cache is ignored, then replaced
        fourth = studio_chats.LocalChats(**homes)
        self.assertEqual([c["title"] for c in fourth.listing(self.project.key)], ["renamed"])
        self.assertEqual(json.loads(cache.read_text(encoding="utf-8"))["version"], studio_chats.CACHE_VERSION)


class ToolNotesTests(Base):
    """How an app or a site behaves on this machine is learnt in one project and needed in all of them."""

    def session(self, folder, agent="claude"):
        from memdex.tools import Session
        s = Session(self.store, agent_name=agent)
        s.cwd = folder
        return s

    def setUp(self):
        super().setUp()
        self.other = os.path.join(self.tmp, "other")
        os.makedirs(self.other)
        self.here = self.session(self.root)
        self.there = self.session(self.other, "codex")

    def test_a_tool_note_saved_in_one_project_is_in_every_brief_and_search(self):
        out = self.here.remember("tool", "ego-browser: sites that need a login open in the user's profile",
                                 "The built-in pane has no session for them.")
        self.assertIn("saved tool #", out)
        nid = int(out.split("#")[1].split(".")[0].split()[0])
        brief = render_brief(self.store, resolve(self.other), "codex@other")
        self.assertIn("tools on this machine", brief)
        self.assertIn(f"#{nid} ego-browser: sites that need a login", brief)
        self.assertIn(f"[tool #{nid}]", self.there.search("login profile"))
        self.assertIn("built-in pane has no session", self.there.note(nid))
        self.assertEqual(self.store.count_notes(self.project, "tool"), 0)  # it is not this project's note

    def test_archiving_from_another_project_takes_it_out_of_the_brief(self):
        out = self.here.remember("tool", "gh: two accounts, switch before pushing", "")
        nid = int(out.split("#")[1].split(".")[0])
        self.assertEqual(self.there.note(nid, "archive"), f"archived #{nid}.")
        self.assertNotIn("tools on this machine", render_brief(self.store, self.project, "claude@proj"))

    def test_what_is_not_a_tool_note_is_refused(self):
        self.assertIn("tool notes are titled", self.here.remember("tool", "works better with retries"))
        self.assertIn("tool notes are titled", self.here.remember("tool", "ego-browser:"))
        self.assertIn("belong to the machine", self.here.remember("tool", "git: x", files=["a.py"]))
        self.assertIn("leave keys, tokens and passwords out",
                      self.here.remember("tool", "portal: sign in", "password: hunter2-abc"))
        self.assertNotIn("tools on this machine", render_brief(self.store, self.project, "claude@proj"))

    def test_the_tool_named_in_the_task_is_listed_first_and_the_rest_are_counted(self):
        for i in range(8):
            self.here.remember("tool", f"slack: quirk number {i} of the web client", f"detail {i} " * (i + 3))
        self.here.remember("tool", "bunjang: the API answers 403 to curl, read the search page instead", "")
        self.store.db.execute("UPDATE notes SET created_at=created_at-9000 WHERE title LIKE 'bunjang%'")
        self.store.db.commit()
        line = next(l for l in render_brief(self.store, self.project, "claude@proj",
                                            task="find used parts on bunjang").splitlines()
                    if l.startswith("tools on this machine"))
        self.assertLess(line.index("bunjang:"), line.index("slack:"))
        self.assertIn("more: slack (3)", line)

    def test_cleaning_up_deleted_projects_keeps_the_machines_notes(self):
        from memdex import maintenance
        self.here.remember("tool", "ego-browser: keep me", "")
        gone = resolve(self.other)
        self.store.add_note(gone, "note", "from a folder that is gone", "x", "qa")
        shutil.rmtree(self.other)
        report = maintenance.prune(self.store, all_projects=True, vacuum=False)
        self.assertEqual(report["notes"], 1)
        self.assertIn("tools on this machine", render_brief(self.store, self.project, "claude@proj"))

    def test_studio_does_not_list_the_machine_as_a_project(self):
        from memdex.studio_rpc import project_groups
        self.here.remember("tool", "ego-browser: keep me", "")
        self.store.add_note(self.project, "note", "a", "b", "qa")
        self.store.db.commit()
        self.assertEqual([g["key"] for g in project_groups(self.path)], [self.project.key])

    def test_the_command_line_saves_one(self):
        code, out, _ = self.cli("remember", "tool", "ego-browser: from a terminal")
        self.assertEqual(code, 0)
        self.assertIn("saved tool #", out)
        code, out, _ = self.cli("remember", "tool", "no name here")
        self.assertEqual(code, 1)

if __name__ == "__main__":
    unittest.main()
