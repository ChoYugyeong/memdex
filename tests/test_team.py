"""Team roster: roles map to an agent and a model; tasks assigned by role wake that agent on that model.

All AI process launches are mocked.
"""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
import subprocess
import unittest
from unittest.mock import patch

from memdex import assigned_wake as watch
from memdex import cli, team
from memdex.tools import Session, render_brief
from tests import test_assigned_wake as wake_fixture

spawn_worker = wake_fixture.spawn_worker


class TeamBase(wake_fixture.GatedWakeTests):
    # Reuses the isolated wake fixture's setUp and helpers; its own tests are not inherited.
    locals().update({name: None for name in dir(wake_fixture.GatedWakeTests) if name.startswith("test_")})

    def seat(self, role, agent, model="", does="", project=None):
        return team.set_role(self.store.db, project or self.project.key, role, agent, model, does)

    def by_role(self, role, owner_agent):
        """A todo task assigned through a role, with the task-tagged request that makes it wakeable."""
        self.sender.tasks("create", title="unit", criterion="proof", owner="role:" + role)
        task = self.store.db.execute("SELECT max(id) FROM tasks").fetchone()[0]
        self.sender.post("unit", to=owner_agent, task_id=task, group=True)
        return task


class RosterTests(TeamBase):
    def test_a_project_role_replaces_the_machine_wide_one(self):
        self.seat("reviewer", "DeepSeek@Somewhere", project=team.GLOBAL)
        self.seat("pm", "claude", "opus-5.5", project=team.GLOBAL)
        self.seat("reviewer", "gpt", "gpt-6.2-astra", "code review")
        seats = team.roster(self.store.db, self.project.key)
        self.assertEqual(list(seats), ["pm", "reviewer"])
        self.assertEqual((seats["reviewer"]["agent"], seats["reviewer"]["scope"]), ("gpt", "project"))
        self.assertEqual((seats["pm"]["agent"], seats["pm"]["scope"]), ("claude", "machine"))
        self.assertTrue(team.remove_role(self.store.db, self.project.key, "reviewer"))
        self.assertEqual(team.roster(self.store.db, self.project.key)["reviewer"]["agent"], "deepseek")

    def test_names_that_could_reach_a_shell_are_refused(self):
        for model in ("opus & calc", 'a"b', "a b", "$(x)", "a|b", "-rf", "x" * 81):
            with self.assertRaises(ValueError, msg=model):
                self.seat("pm", "claude", model)
        for role in ("", "role:pm", "a b", "-x", "x" * 33):
            with self.assertRaises(ValueError, msg=role):
                self.seat(role, "claude")
        with self.assertRaises(ValueError):
            self.seat("pm", "claude; rm")
        self.assertEqual(team.roster(self.store.db, self.project.key), {})
        self.assertEqual(self.seat("리뷰", "claude", "claude-opus-5-5[1m]")["model"], "claude-opus-5-5[1m]")

    def test_readers_tolerate_a_database_without_the_tables(self):
        self.assertEqual(team.roster(self.store.db, self.project.key), {})
        self.assertIsNone(team.task_seat(self.store.db, self.project.key, 1, "gpt"))
        self.assertFalse(team.remove_role(self.store.db, self.project.key, "pm"))
        self.assertEqual(team.brief_line(self.store.db, self.project.key, "claude@x"), "")
        self.assertEqual(self.sender.tasks("create", title="t", criterion="c", owner="gpt")[:14], "created task #")


class BriefTests(TeamBase):
    def test_the_brief_names_the_roster_and_the_readers_own_seat(self):
        self.assertNotIn("team:", render_brief(self.store, self.project, "claude@fixture"))
        self.seat("pm", "claude", "opus-5.5", "plans and integrates")
        self.seat("reviewer", "deepseek", does="code review")
        mine = render_brief(self.store, self.project, "claude@fixture")
        self.assertIn("team: pm=claude (opus-5.5) · reviewer=deepseek — your role: pm (plans and integrates)", mine)
        other = render_brief(self.store, self.project, "codex@fixture")
        self.assertIn("team: pm=claude (opus-5.5) · reviewer=deepseek ·", other)
        self.assertNotIn("your role", other)


class TaskOwnerTests(TeamBase):
    def test_role_owner_resolves_to_the_agent_and_remembers_the_seat(self):
        self.seat("reviewer", "gpt", "gpt-6.2-astra")
        out = self.sender.tasks("create", title="Review", criterion="findings listed", owner="role:Reviewer")
        self.assertIn("owner gpt as reviewer", out)
        row = self.store.db.execute("SELECT id, owner FROM tasks").fetchone()
        self.assertEqual(row["owner"], "gpt")
        self.assertEqual(team.task_seat(self.store.db, self.project.key, row["id"], "gpt")["model"], "gpt-6.2-astra")

    def test_an_unknown_role_changes_nothing_and_lists_the_known_ones(self):
        self.seat("pm", "claude")
        with self.assertRaisesRegex(ValueError, r"no 'art' role .*roles: pm"):
            self.sender.tasks("create", title="Sprite", criterion="drawn", owner="role:art")
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)

    def test_assigning_by_name_clears_the_seat_and_by_role_sets_it(self):
        self.seat("reviewer", "gpt", "gpt-6.2-astra")
        self.seat("pm", "claude", "opus-5.5")
        self.sender.tasks("create", title="t", criterion="c", owner="role:reviewer")
        task = self.store.db.execute("SELECT id FROM tasks").fetchone()[0]
        self.sender.tasks("assign", id=task, owner="gpt")
        self.assertIsNone(team.task_seat(self.store.db, self.project.key, task, "gpt"))
        self.sender.tasks("assign", id=task, owner="role:pm")
        self.assertEqual(self.store.db.execute("SELECT owner FROM tasks").fetchone()[0], "claude")
        self.assertEqual(team.task_seat(self.store.db, self.project.key, task, "claude")["role"], "pm")
        self.assertIsNone(team.task_seat(self.store.db, self.project.key, task, "gpt"))  # no longer gpt's seat

    def test_a_seat_moved_to_another_agent_stops_applying_to_the_old_owner(self):
        self.seat("reviewer", "gpt", "gpt-6.2-astra")
        self.sender.tasks("create", title="t", criterion="c", owner="role:reviewer")
        self.seat("reviewer", "claude", "opus-5.5")
        self.assertIsNone(team.task_seat(self.store.db, self.project.key, 1, "gpt"))


class WakeModelTests(TeamBase):
    def test_a_task_held_through_a_seat_starts_the_agent_on_the_seats_model(self):
        self.seat("reviewer", "gpt", "gpt-6.2-astra", "code review")
        task = self.by_role("reviewer", "gpt")
        events = self.dispatch()
        self.child.assert_called_once()
        binary, args, agent, cwd, mails = self.child.call_args.args
        self.assertEqual(self.child.call_args.kwargs, {"model": "gpt-6.2-astra"})
        self.assertEqual(mails[0]["role"], {"name": "reviewer", "does": "code review"})
        self.assertEqual((mails[0]["task_id"], "model" in mails[0]), (task, False))
        self.assertEqual(events, [{"wake": "gpt", "project": self.project.key, "model": "gpt-6.2-astra"}])

    def test_the_model_is_read_at_launch_so_a_later_change_applies(self):
        self.seat("pm", "claude", "sonnet-5.5")
        self.by_role("pm", "claude")
        self.seat("pm", "claude", "opus-5.5")
        self.dispatch()
        self.assertEqual(self.child.call_args.kwargs, {"model": "opus-5.5"})

    def test_tasks_named_directly_or_on_a_seat_without_a_model_launch_as_before(self):
        self.seat("reviewer", "gpt")
        self.by_role("reviewer", "gpt")
        self.tagged("gpt")
        self.dispatch()
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.kwargs, {})
        self.assertEqual(len(self.child.call_args.args[-1]), 2)

    def test_seats_on_different_models_get_one_chat_per_model(self):
        self.seat("reviewer", "gpt", "gpt-6.2-astra")
        self.seat("coder", "gpt", "gpt-6.2-mini")
        first, second = self.by_role("reviewer", "gpt"), self.by_role("coder", "gpt")
        plain = self.task("gpt")
        self.tagged("gpt", plain)
        self.dispatch()
        seen = {call.kwargs.get("model", ""): [m["task_id"] for m in call.args[-1]]
                for call in self.child.call_args_list}
        self.assertEqual(seen, {"": [plain], "gpt-6.2-astra": [first], "gpt-6.2-mini": [second]})

    def test_the_model_reaches_each_cli_as_its_own_argument(self):
        mail = [{"task_id": 7, "message_id": 1, "sender": "teammate", "sender_route": None, "message": "m",
                 "role": {"name": "reviewer", "does": "code review"}}]
        for binary, args, agent, expected in (
                ("mock-claude.exe", ["-p"], "claude", ["mock-claude.exe", "-p"]),
                ("mock-codex.cmd", ["exec", "--skip-git-repo-check", "-"], "gpt",
                 ["cmd.exe", "/d", "/c", "mock-codex.cmd", "exec", "--skip-git-repo-check", "-m", "opus-5.5", "-"])):
            with patch.object(subprocess, "Popen") as popen:
                spawn_worker(binary, args, agent, self.project.root, mail, model="opus-5.5")
            command = popen.call_args.args[0]
            self.assertEqual(command[:len(expected)], expected, agent)
            self.assertEqual(command[command.index("opus-5.5") - 1], "-m" if agent == "gpt" else "--model")
            self.assertEqual(command.count("opus-5.5"), 1)
            prompt = popen.return_value.stdin.write.call_args.args[0].decode("utf-8")
            self.assertIn("`role` is the seat you hold", prompt)
            self.assertIn('"does": "code review"', prompt)

    def test_a_qwen_seat_picks_the_local_ollama_model(self):
        self.seat("checker", "qwen-code", "qwen3:14b")
        self.by_role("checker", "qwen-code")
        asked = {}

        class Reply:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, *a): return json.dumps({"response": "ok", "done": True}).encode()

        def opened(request, timeout):
            asked.update(json.loads(request.data))
            return Reply()

        with patch.object(watch, "build_opener") as opener:
            opener.return_value.open.side_effect = opened
            self.dispatch(qwen_ollama=True)
        self.assertEqual(asked["model"], "qwen3:14b")


class GuideTests(TeamBase):
    """A seat's standing instructions are a note the roster points at."""

    def note(self, title="How the reviewer decides", **kw):
        return self.store.add_note(self.project, "decision", title, "Pass only with a test that fails first.",
                                   "teammate", **kw)

    def test_the_guide_reaches_the_seats_agent_in_the_brief_and_only_that_agent(self):
        guide = self.note()
        seat = team.set_role(self.store.db, self.project.key, "reviewer", "gpt", does="code review", guide=guide)
        self.assertEqual(seat["guide"], guide)
        mine = render_brief(self.store, self.project, "gpt@fixture")
        self.assertIn(f"your role: reviewer (code review) · read your role's guide first: note({guide})", mine)
        self.assertNotIn("guide", render_brief(self.store, self.project, "claude@fixture"))
        self.assertIn(f"guide: note #{guide} How the reviewer decides", team.render(self.store.db, self.project.key))

    def test_a_superseded_guide_leads_to_its_successor(self):
        old = self.note("Reviewer rules v1")
        self.seat("reviewer", "gpt")
        team.set_role(self.store.db, self.project.key, "reviewer", "gpt", guide=old)
        new = self.note("Reviewer rules v2", supersedes=old)
        self.assertEqual(team.roster(self.store.db, self.project.key)["reviewer"]["guide"]["id"], new)
        self.assertIn(f"note({new})", render_brief(self.store, self.project, "gpt@fixture"))

    def test_a_guide_must_be_a_current_note_of_this_project(self):
        with self.assertRaisesRegex(ValueError, "no note #999"):
            team.set_role(self.store.db, self.project.key, "reviewer", "gpt", guide=999)
        guide = self.note()
        with self.assertRaisesRegex(ValueError, "not with --global"):
            team.set_role(self.store.db, team.GLOBAL, "reviewer", "gpt", guide=guide)
        other = self.new_project("elsewhere")
        with self.assertRaisesRegex(ValueError, f"no note #{guide}"):
            team.set_role(self.store.db, other.key, "reviewer", "gpt", guide=guide)
        self.assertEqual(team.roster(self.store.db, other.key), {})

    def test_an_archived_guide_is_not_sent_and_the_roster_says_so(self):
        guide = self.note()
        team.set_role(self.store.db, self.project.key, "reviewer", "gpt", guide=guide)
        self.store.db.execute("UPDATE notes SET archived=1 WHERE id=?", (guide,))
        self.store.db.commit()
        self.assertNotIn("guide", render_brief(self.store, self.project, "gpt@fixture"))
        self.assertIn("archived: point it at a current note", team.render(self.store.db, self.project.key))
        with self.assertRaisesRegex(ValueError, "is archived"):
            team.set_role(self.store.db, self.project.key, "pm", "claude", guide=guide)

    def test_setting_a_seat_again_without_a_guide_and_removing_it_clear_the_link(self):
        guide = self.note()
        team.set_role(self.store.db, self.project.key, "reviewer", "gpt", guide=guide)
        self.seat("reviewer", "gpt")
        self.assertIsNone(team.roster(self.store.db, self.project.key)["reviewer"]["guide"])
        team.set_role(self.store.db, self.project.key, "reviewer", "gpt", guide=guide)
        team.remove_role(self.store.db, self.project.key, "reviewer")
        self.seat("reviewer", "gpt")
        self.assertIsNone(team.roster(self.store.db, self.project.key)["reviewer"]["guide"])

    def test_a_roster_written_before_guides_existed_still_reads(self):
        self.seat("reviewer", "gpt")
        self.store.db.execute("DROP TABLE team_role_guides")
        self.store.db.commit()
        self.assertIsNone(team.roster(self.store.db, self.project.key)["reviewer"]["guide"])
        self.assertTrue(team.remove_role(self.store.db, self.project.key, "reviewer"))

    def test_a_woken_agent_is_told_which_note_guides_its_seat(self):
        guide = self.note()
        team.set_role(self.store.db, self.project.key, "reviewer", "gpt", "gpt-6.2-astra", "code review", guide)
        self.by_role("reviewer", "gpt")
        self.dispatch()
        self.assertEqual(self.child.call_args.args[-1][0]["role"],
                         {"name": "reviewer", "does": "code review", "guide_note": guide})


class ReadonlySeatTests(TeamBase):
    """A --readonly seat is enforced with the CLI's real permission flags, not prose."""

    def test_a_readonly_seat_launches_claude_in_plan_mode(self):
        self.seat("reviewer", "claude", "opus-5.5", readonly=True)
        self.by_role("reviewer", "claude")
        events = self.dispatch()
        self.assertEqual(self.child.call_args.kwargs, {"model": "opus-5.5", "readonly": True})
        self.assertEqual(events, [{"wake": "claude", "project": self.project.key,
                                   "model": "opus-5.5", "readonly": True}])
        self.assertNotIn("readonly", self.child.call_args.args[-1][0])  # launcher metadata, not mail

    def test_readonly_and_writable_seats_do_not_share_a_chat(self):
        self.seat("reviewer", "gpt", readonly=True)
        self.seat("coder", "gpt")
        locked, free = self.by_role("reviewer", "gpt"), self.by_role("coder", "gpt")
        self.dispatch()
        seen = {call.kwargs.get("readonly", False): [m["task_id"] for m in call.args[-1]]
                for call in self.child.call_args_list}
        self.assertEqual(seen, {True: [locked], False: [free]})

    def test_the_permission_flags_reach_each_cli(self):
        mail = [{"task_id": 7, "message_id": 1, "sender": "teammate", "sender_route": None, "message": "m"}]
        for binary, args, agent, flag in (
                ("mock-claude.exe", ["-p"], "claude", ["--permission-mode", "plan"]),
                ("mock-codex.cmd", ["exec", "--skip-git-repo-check", "-"], "gpt", ["--sandbox", "read-only"])):
            with patch.object(subprocess, "Popen") as popen:
                spawn_worker(binary, args, agent, self.project.root, mail, readonly=True)
            command = popen.call_args.args[0]
            where = command.index(flag[0])
            self.assertEqual(command[where:where + 2], flag, agent)
            if agent == "gpt":
                self.assertEqual(command[-1], "-")  # the stdin dash stays last
        with patch.object(subprocess, "Popen") as popen:
            spawn_worker("mock-claude.exe", ["-p"], "claude", self.project.root, mail)
        self.assertNotIn("--permission-mode", popen.call_args.args[0])

    def test_a_pre_readonly_roster_still_reads_and_upgrades_in_place(self):
        with self.store.db:
            self.store.db.execute("CREATE TABLE team_roles (project TEXT NOT NULL, role TEXT NOT NULL, "
                                  "agent TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', "
                                  "does TEXT NOT NULL DEFAULT '', updated REAL NOT NULL, "
                                  "PRIMARY KEY(project, role))")
            self.store.db.execute("INSERT INTO team_roles VALUES(?,?,?,?,?,?)",
                                  (self.project.key, "pm", "claude", "", "", 1.0))
        seats = team.roster(self.store.db, self.project.key)
        self.assertFalse(seats["pm"]["readonly"])
        self.seat("reviewer", "gpt", readonly=True)  # set_role adds the column
        seats = team.roster(self.store.db, self.project.key)
        self.assertEqual((seats["pm"]["readonly"], seats["reviewer"]["readonly"]), (False, True))

    def seat(self, role, agent, model="", does="", project=None, **kw):
        return team.set_role(self.store.db, project or self.project.key, role, agent, model, does, **kw)


class ReportPathTests(TeamBase):
    """The CAO trap: a worker that answers through its host's own messaging is never heard."""

    def test_the_woken_chat_is_told_to_answer_through_memdex_and_loses_sendmessage(self):
        mail = [{"task_id": 7, "message_id": 1, "sender": "teammate", "sender_route": None, "message": "m"}]
        with patch.object(subprocess, "Popen") as popen:
            spawn_worker("mock-claude.exe", ["-p"], "claude", self.project.root, mail)
        command = popen.call_args.args[0]
        where = command.index("--disallowedTools")
        self.assertEqual(command[where:where + 2], ["--disallowedTools", "SendMessage"])
        prompt = popen.return_value.stdin.write.call_args.args[0].decode("utf-8")
        self.assertIn("post(reply_to=the message_id) or tasks(action=report", prompt)
        with patch.object(subprocess, "Popen") as popen:
            spawn_worker("mock-codex.cmd", ["exec", "--skip-git-repo-check", "-"], "gpt",
                         self.project.root, mail)
        self.assertNotIn("--disallowedTools", popen.call_args.args[0])  # a Claude-only tool name
        self.assertIn("post(reply_to=", popen.return_value.stdin.write.call_args.args[0].decode("utf-8"))

    def test_the_brief_names_the_report_path_only_for_the_assigned_agent(self):
        self.sender.tasks("create", title="unit", criterion="proof", owner="gpt")
        assigned = render_brief(self.store, self.project, "gpt@fixture")
        self.assertIn("send results with post(reply_to=", assigned)
        bystander = render_brief(self.store, self.project, "deepseek@fixture")
        self.assertNotIn("send results with post(reply_to=", bystander)


class LessonTests(TeamBase):
    """Verification-time lessons wait in the ledger until a human promotes them into the seat guide."""

    def seat_task(self, role="reviewer", agent="gpt"):
        self.seat(role, agent, does="code review")
        self.sender.tasks("create", title="unit", criterion="proof", owner=f"role:{role}")
        task = self.store.db.execute("SELECT max(id) FROM tasks").fetchone()[0]
        worker = Session(self.store, agent_name=agent)
        worker._project = self.project
        worker.tasks("start", id=task)
        worker.tasks("report", id=task, evidence="tests pass")
        return task

    def test_a_lesson_at_verification_is_linked_to_the_seat(self):
        task = self.seat_task()
        out = self.sender.tasks("verify", id=task, evidence="checked",
                                lesson="Always run the suite before approving.")
        self.assertIn("lesson #", out)
        self.assertIn("memdex team promote reviewer", out)
        waiting = team.lessons(self.store.db, self.project.key, "reviewer")
        self.assertEqual(len(waiting), 1)
        self.assertEqual(waiting[0]["body"], "Always run the suite before approving.")

    def test_without_a_seat_the_lesson_is_declined_with_an_alternative(self):
        self.sender.tasks("create", title="unit", criterion="proof", owner="gpt")
        task = self.store.db.execute("SELECT max(id) FROM tasks").fetchone()[0]
        worker = Session(self.store, agent_name="gpt")
        worker._project = self.project
        worker.tasks("start", id=task)
        worker.tasks("report", id=task, evidence="done")
        out = self.sender.tasks("verify", id=task, evidence="checked", lesson="something")
        self.assertIn("lesson not recorded", out)
        self.assertEqual(team.lessons(self.store.db, self.project.key, "reviewer"), [])

    def test_an_archived_or_superseded_lesson_is_withdrawn(self):
        task = self.seat_task()
        self.sender.tasks("verify", id=task, evidence="checked", lesson="First thought.")
        nid = team.lessons(self.store.db, self.project.key, "reviewer")[0]["note"]
        self.store.archive_note(self.project, nid)
        self.assertEqual(team.lessons(self.store.db, self.project.key, "reviewer"), [])


class PromoteCliTests(TeamBase):
    def run_cli(self, *argv, tty=False, typed="yes"):
        from unittest import mock
        out, err = StringIO(), StringIO()
        answer = mock.Mock(side_effect=EOFError) if typed is None else mock.Mock(return_value=typed)
        with redirect_stdout(out), redirect_stderr(err), mock.patch("sys.stdin") as stdin, \
                mock.patch("builtins.input", answer):
            stdin.isatty.return_value = tty
            code = cli.main(["--db", watch.MEMDEX_DB, "team", *argv, "--path", self.project.root])
        return code, out.getvalue(), err.getvalue()

    def lesson(self, text, role="reviewer", agent="gpt"):
        self.seat(role, agent)
        self.sender.tasks("create", title="unit", criterion="proof", owner=f"role:{role}")
        task = self.store.db.execute("SELECT max(id) FROM tasks").fetchone()[0]
        worker = Session(self.store, agent_name=agent)
        worker._project = self.project
        worker.tasks("start", id=task)
        worker.tasks("report", id=task, evidence="done")
        self.sender.tasks("verify", id=task, evidence="checked", lesson=text)

    def test_an_agent_shell_sees_the_preview_but_cannot_apply(self):
        self.lesson("Run the suite first.")
        code, out, err = self.run_cli("promote", "reviewer")
        self.assertEqual(code, 2)
        self.assertIn("would be appended to a new guide note", out)
        self.assertIn("Run the suite first.", out)
        self.assertIn("needs `yes` typed at an interactive terminal", err)
        self.assertEqual(len(team.lessons(self.store.db, self.project.key, "reviewer")), 1)
        self.assertEqual(self.run_cli("promote", "reviewer", tty=True, typed="y")[0], 2)
        self.assertEqual(self.run_cli("promote", "reviewer", tty=True, typed=None)[0], 2)

    def test_yes_at_a_terminal_appends_to_the_guide_and_marks_lessons_promoted(self):
        guide = self.store.add_note(self.project, "note", "reviewer seat guide", "Be strict.", "user")
        self.lesson("Run the suite first.")
        team.set_guide(self.store.db, self.project.key, "reviewer", guide)
        code, out, _ = self.run_cli("promote", "reviewer", tty=True)
        self.assertEqual(code, 0)
        self.assertIn("promoted 1 lesson(s)", out)
        seats = team.roster(self.store.db, self.project.key)
        new_guide = seats["reviewer"]["guide"]["id"]
        self.assertNotEqual(new_guide, guide)
        body = self.store.get_note(self.project, new_guide)["body"]
        self.assertIn("Be strict.", body)
        self.assertIn("## Learned", body)
        self.assertIn("- Run the suite first.", body)
        self.assertEqual(team.lessons(self.store.db, self.project.key, "reviewer"), [])
        # The superseded old note still leads readers to the new one.
        self.assertEqual(self.store.get_note(self.project, guide)["superseded_by"], new_guide)
        code, out, _ = self.run_cli("promote", "reviewer", tty=True)
        self.assertIn("no lessons await promotion", out)

    def test_without_a_guide_note_promote_creates_one(self):
        self.lesson("Check the changelog.")
        code, out, _ = self.run_cli("promote", "reviewer", tty=True)
        self.assertEqual(code, 0)
        seat = team.roster(self.store.db, self.project.key)["reviewer"]
        body = self.store.get_note(self.project, seat["guide"]["id"])["body"]
        self.assertIn("- Check the changelog.", body)

    def test_promote_needs_a_project_seat(self):
        self.assertEqual(self.run_cli("promote", "ghost")[0], 1)
        code, _, err = self.run_cli("promote", "x", "--global")
        self.assertEqual(code, 1)
        self.assertIn("per-project", err)

    def test_the_roster_listing_counts_waiting_lessons(self):
        self.lesson("Run the suite first.")
        _, out, _ = self.run_cli()
        self.assertIn("1 lesson(s) await promotion: memdex team promote reviewer", out)


class CliTests(TeamBase):
    def run_cli(self, *argv):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--db", watch.MEMDEX_DB, "team", *argv, "--path", self.project.root])
        return code, out.getvalue(), err.getvalue()

    def test_set_list_and_remove(self):
        code, out, _ = self.run_cli("set", "reviewer", "deepseek", "--model", "deepseek-v4.1-flash", "--does", "code review")
        self.assertEqual(code, 0)
        self.assertIn("reviewer = deepseek on deepseek-v4.1-flash", out)
        self.assertIn("memdex does not start deepseek itself", out)
        code, out, _ = self.run_cli("set", "pm", "claude", "--model", "opus-5.5", "--global")
        self.assertIn("(every project)", out)
        self.assertNotIn("does not start", out)
        code, out, _ = self.run_cli()
        self.assertRegex(out, r"pm\s+claude\s+opus-5\.5\s+\[machine\] started by memdex")
        self.assertRegex(out, r"reviewer\s+deepseek\s+deepseek-v4\.1-flash\s+\[project\] started by its own app.* — code review")
        self.assertEqual(self.run_cli("set", "pm", "claude", "--model", "bad model")[0], 1)
        guide = self.store.add_note(self.project, "note", "Reviewer rules", "body", "teammate")
        code, out, _ = self.run_cli("set", "reviewer", "deepseek", "--guide", str(guide))
        self.assertIn(f"reviewer = deepseek, guide note #{guide}", out)
        self.assertIn(f"guide: note #{guide} Reviewer rules", self.run_cli()[1])
        code, _, err = self.run_cli("set", "reviewer", "deepseek", "--guide", "999")
        self.assertEqual(code, 1)
        self.assertIn("no note #999", err)
        self.assertEqual(self.run_cli("remove", "reviewer")[0], 0)
        self.assertEqual(self.run_cli("remove", "reviewer")[0], 1)


if __name__ == "__main__":
    unittest.main()
