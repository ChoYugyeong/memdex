"""`memdex sync`: two machines, one shared folder, every project at once.

Each test has two databases ("desk" and "lap") that never see each other except through the folder, the
way two computers joined by a file carrier do.
"""

import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from memdex import maintenance, multisync, profile, team
from memdex import project as projects
from memdex.cli import main
from memdex.store import SCHEMA_VERSION, Store


class Machine:
    def __init__(self, tmp, host):
        self.host = host
        self.home = os.path.join(tmp, host)
        os.makedirs(self.home)
        self.here = None
        self.db = os.path.join(self.home, "memdex.db")
        self.store = Store(self.db)

    def folder(self, *parts):
        path = os.path.join(self.home, *parts)
        os.makedirs(path, exist_ok=True)
        return projects.resolve(path)

    def sync(self, shared, **kw):
        kw.setdefault("backup", False)
        kw.setdefault("here", self.here)
        # Both "machines" live on one disk here; a real laptop cannot see the desktop's folders.
        mine = lambda path: isinstance(path, str) and os.path.isdir(path) and os.path.normcase(
            os.path.realpath(path)).startswith(os.path.normcase(os.path.realpath(self.home)))
        with mock.patch.object(multisync, "_reachable", mine):
            return multisync.run(self.store, shared, host=self.host, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.shared = os.path.join(self.tmp, "shared")
        self.desk, self.lap = Machine(self.tmp, "desk"), Machine(self.tmp, "lap")
        for machine in (self.desk, self.lap):
            self.addCleanup(machine.store.close)
        # The same folder name under the same parent name is the same project when it is not a repository.
        self.dp, self.lp = self.desk.folder("work", "alpha"), self.lap.folder("work", "alpha")
        self.desk.here, self.lap.here = self.dp, self.lp

    def both(self):
        """One round trip: desk writes, lap reads and writes, desk reads."""
        self.desk.sync(self.shared)
        report = self.lap.sync(self.shared)
        return report, self.desk.sync(self.shared)

    def note(self, machine, project, title, body="body", kind="note"):
        return machine.store.add_note(project, kind, title, body, "claude", [])

    def uids(self, machine, table, project):
        return {r[0] for r in machine.store.db.execute(f"SELECT uid FROM {table} WHERE project=?", (project.key,))}


class Notes(Base):
    def test_notes_and_handoffs_of_every_project_travel_both_ways_with_their_numbers(self):
        beta_d, beta_l = self.desk.folder("work", "beta"), self.lap.folder("work", "beta")
        self.note(self.lap, self.lp, "lap has this project too")
        self.note(self.lap, beta_l, "and this one")
        self.lap.sync(self.shared)
        self.desk.sync(self.shared)
        first = self.note(self.desk, self.dp, "decided on sqlite", kind="decision")
        handoff = self.note(self.desk, beta_d, "stopped at the parser", kind="handoff")
        self.note(self.lap, self.lp, "laptop found a pitfall", kind="pitfall")
        report, back = self.both()
        self.assertEqual(report["imported"]["notes"], 2)
        self.assertEqual(back["imported"]["notes"], 1)
        row = self.lap.store.db.execute("SELECT id, kind, project FROM notes WHERE title='decided on sqlite'").fetchone()
        self.assertEqual((row["id"], row["kind"], row["project"]), (first, "decision", self.lp.key))
        row = self.lap.store.db.execute("SELECT id, kind, project FROM notes WHERE title='stopped at the parser'").fetchone()
        self.assertEqual((row["id"], row["kind"], row["project"]), (handoff, "handoff", beta_l.key))
        self.assertEqual(self.uids(self.desk, "notes", self.dp), self.uids(self.lap, "notes", self.lp))
        self.assertTrue(self.lap.store.search(self.lp, "sqlite"))

    def test_a_second_run_changes_no_file_and_no_row(self):
        self.note(self.desk, self.dp, "one")
        self.both()
        again = self.desk.sync(self.shared)
        self.assertEqual(again["exported"]["written"], 0)
        self.assertEqual(again["imported"]["notes"] + again["imported"]["updated"], 0)
        self.assertEqual(self.lap.sync(self.shared)["exported"]["written"], 0)

    def test_each_machine_numbers_in_its_own_slot_so_rows_written_apart_do_not_collide(self):
        self.note(self.desk, self.dp, "before sync")
        self.note(self.lap, self.lp, "before sync on the laptop")
        self.both()
        slots = {self.desk.store.sync_slot(), self.lap.store.sync_slot()}
        self.assertEqual(len(slots), 2)
        made = {m.host: [self.note(m, p, f"apart {n}") for n in range(3)]
                for m, p in ((self.desk, self.dp), (self.lap, self.lp))}
        for machine in (self.desk, self.lap):
            self.assertEqual({n % 16 for n in made[machine.host]}, {machine.store.sync_slot()})
        report, back = self.both()
        self.assertEqual(report["imported"]["renumbered"] + back["imported"]["renumbered"], [])
        numbers = lambda m, p: {r[0]: r[1] for r in m.store.db.execute(
            "SELECT uid, id FROM notes WHERE project=? AND title LIKE 'apart%'", (p.key,))}
        self.assertEqual(numbers(self.desk, self.dp), numbers(self.lap, self.lp))

    def test_a_number_already_taken_here_is_reported_not_overwritten(self):
        mine = self.note(self.lap, self.lp, "laptop's own first note")
        theirs = self.note(self.desk, self.dp, "desktop's first note")
        self.assertEqual(mine, theirs)
        report, _ = self.both()
        moved = report["imported"]["renumbered"]
        self.assertEqual([(r["kind"], r["was"]) for r in moved], [("note", theirs)])
        self.assertEqual(self.lap.store.get_note(self.lp, mine)["title"], "laptop's own first note")
        self.assertEqual(self.lap.store.get_note(self.lp, moved[0]["now"])["title"], "desktop's first note")

    def test_a_record_that_holds_a_credential_stays_on_its_machine(self):
        self.note(self.desk, self.dp, "deploy key", "use ghp_" + "a" * 36)
        self.note(self.desk, self.dp, "harmless")
        report = self.desk.sync(self.shared)
        self.assertEqual([w["title"] for w in report["exported"]["withheld"]], ["deploy key"])
        self.assertEqual(self.lap.sync(self.shared)["imported"]["notes"], 1)
        self.assertNotIn("ghp_", "".join(p.read_text(encoding="utf-8") for p in Path(self.shared).rglob("*.json")))

    def test_a_half_copied_file_is_passed_over_until_it_is_whole(self):
        self.note(self.desk, self.dp, "whole later")
        self.desk.sync(self.shared)
        path = next(Path(self.shared).rglob("notes/*.json"))
        whole = path.read_text(encoding="utf-8")
        path.write_text(whole[: len(whole) // 2], encoding="utf-8")
        self.assertEqual(self.lap.sync(self.shared, full=False)["imported"]["notes"], 0)
        path.write_text(whole, encoding="utf-8")
        self.assertEqual(self.lap.sync(self.shared, full=False)["imported"]["notes"], 1)

    def test_a_machine_with_a_newer_format_is_left_alone(self):
        self.note(self.desk, self.dp, "from the future")
        self.desk.sync(self.shared)
        path = next(Path(self.shared, "machines").glob("*.json"))
        info = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(dict(info, format=multisync.FORMAT + 1)), encoding="utf-8")
        report = self.lap.sync(self.shared)
        self.assertEqual((report["imported"]["newer"], report["imported"]["notes"]), (["desk"], 0))


class Upgrade(Base):
    def test_a_database_from_before_sync_gains_uids_when_opened(self):
        if sqlite3.sqlite_version_info < (3, 35):
            self.skipTest("this SQLite cannot drop a column to rebuild the old schema")
        task = self.desk.store.create_task(self.dp, "claude", "Older than sync", "It keeps its number")
        self.desk.store.post(self.dp, "claude", "older message", to="gpt")
        db = self.desk.store.db
        for index in ("tasks_uid", "task_events_uid", "messages_uid"):
            db.execute(f"DROP INDEX IF EXISTS {index}")
        for table in ("tasks", "task_events", "messages"):
            db.execute(f"ALTER TABLE {table} DROP COLUMN uid")
        db.execute("ALTER TABLE messages DROP COLUMN origin")
        db.execute("PRAGMA user_version=18")
        db.commit()
        self.desk.store.close()
        self.desk.store = Store(self.desk.db)
        db = self.desk.store.db
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        for table in ("tasks", "task_events", "messages"):
            self.assertEqual(db.execute(f"SELECT count(*) FROM {table} WHERE uid IS NULL").fetchone()[0], 0)
        self.both()
        self.assertEqual([r["id"] for r in self.lap.store.task_rows(self.lp)], [task])

    def test_an_arriving_note_is_stored_with_a_real_vector_or_none(self):
        from memdex import embed
        self.note(self.desk, self.dp, "vector check")
        self.desk.sync(self.shared)
        with mock.patch.object(Store, "_embed_model", lambda self: "fake"), \
                mock.patch.object(embed, "embed", lambda text: b"\x00" * 8):
            self.lap.sync(self.shared)
        kinds = {type(r[0]) for r in self.lap.store.db.execute("SELECT vec FROM vectors")}
        self.assertLessEqual(kinds, {bytes})


class Identity(Base):
    def test_a_copied_database_becomes_its_own_machine(self):
        self.note(self.desk, self.dp, "written before the copy")
        self.desk.sync(self.shared)
        self.lap.store.close()
        self.desk.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copyfile(self.desk.db, self.lap.db)
        self.lap.store = Store(self.lap.db)
        report = self.lap.sync(self.shared)
        self.assertTrue(report["machine"]["copied"])
        self.assertNotEqual(report["machine"]["id"], multisync.get(self.desk.store.db, "machine_id"))
        self.assertNotEqual(report["machine"]["slot"], self.desk.store.sync_slot())
        self.assertEqual(report["imported"]["notes"], 0)  # the same rows, recognised by uid
        self.assertFalse(self.lap.sync(self.shared)["machine"]["copied"])

    def test_copies_of_one_database_give_an_old_task_the_same_uid(self):
        task = self.desk.store.create_task(self.dp, "claude", "Old goal", "It is met")
        for table in ("tasks", "task_events"):
            self.desk.store.db.execute(f"UPDATE {table} SET uid=NULL")
        self.desk.store.db.commit()
        self.desk.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.lap.store.close()
        shutil.copyfile(self.desk.db, self.lap.db)
        self.lap.store = Store(self.lap.db)
        self.desk.store.ensure_sync_uids()
        row = lambda m, t: [r[0] for r in m.store.db.execute(f"SELECT uid FROM {t} ORDER BY id")]
        for table in ("tasks", "task_events"):
            self.assertEqual(row(self.desk, table), row(self.lap, table))
            self.assertTrue(all(row(self.desk, table)))
        self.assertTrue(task)

    def test_two_machines_that_picked_one_slot_apart_settle_it(self):
        for machine in (self.desk, self.lap):
            multisync.identity(machine.store, machine.host)
            multisync.put(machine.store.db, "slot", "3")
            machine.sync(self.shared, do_import=False)
        self.both()
        self.assertEqual(len({self.desk.store.sync_slot(), self.lap.store.sync_slot()}), 2)
        self.assertIn(3, {self.desk.store.sync_slot(), self.lap.store.sync_slot()})


class Tasks(Base):
    def test_a_task_travels_with_its_number_history_and_parent(self):
        goal = self.desk.store.create_task(self.dp, "claude", "Ship sync", "Both machines agree")
        step = self.desk.store.create_task(self.dp, "claude", "Write tests", "Suite passes", parent_id=goal,
                                           owner="gpt")
        self.both()
        rows = {r["id"]: r for r in self.lap.store.task_rows(self.lp)}
        self.assertEqual(set(rows), {goal, step})
        self.assertEqual((rows[step]["parent_id"], rows[step]["owner"]), (goal, "gpt"))
        self.assertEqual([e["action"] for e in self.lap.store.task_events(self.lp, step)],
                         [e["action"] for e in self.desk.store.task_events(self.dp, step)])

    def test_a_dropped_task_is_dropped_on_the_other_machine_with_who_and_why(self):
        goal = self.desk.store.create_task(self.dp, "claude", "Wire the old API", "Calls succeed")
        step = self.desk.store.create_task(self.dp, "claude", "Get a key", "Key works", parent_id=goal)
        self.both()
        self.lap.store.task_action(self.lp, "gpt", goal, "drop", detail="the vendor closed the API")
        _, back = self.both()
        self.assertEqual(back["imported"]["updated"], 2)
        rows = {r["id"]: r for r in self.desk.store.task_rows(self.dp)}
        self.assertEqual((rows[goal]["status"], rows[goal]["dropper"], rows[goal]["drop_reason"]),
                         ("dropped", "gpt", "the vendor closed the API"))
        self.assertEqual(rows[step]["status"], "dropped")
        self.assertEqual([e["action"] for e in self.desk.store.task_events(self.dp, step)][-1], "auto_dropped")
        # and reopening it here travels back the same way
        time.sleep(0.02)
        self.desk.store.task_action(self.dp, "claude", goal, "reopen", detail="a new vendor offers the same API")
        self.both()
        row = {r["id"]: r for r in self.lap.store.task_rows(self.lp)}[goal]
        self.assertEqual((row["status"], row["drop_reason"], row["dropper"]), ("todo", "", ""))

    def test_work_done_on_the_other_machine_comes_back(self):
        task = self.desk.store.create_task(self.dp, "claude", "Fix parser", "Tests pass")
        self.both()
        self.lap.store.task_action(self.lp, "gpt", task, "start")
        self.lap.store.task_action(self.lp, "gpt", task, "report", detail="suite green")
        _, back = self.both()
        self.assertEqual(back["imported"]["updated"], 1)
        row = self.desk.store.task_rows(self.dp)[0]
        self.assertEqual((row["status"], row["reporter"], row["report_evidence"]), ("reported", "gpt", "suite green"))
        self.assertEqual(self.uids(self.desk, "task_events", self.dp), self.uids(self.lap, "task_events", self.lp))

    def test_a_task_changed_on_both_machines_keeps_the_later_state_and_says_so(self):
        task = self.desk.store.create_task(self.dp, "claude", "Contested", "Someone finishes it")
        self.both()
        self.desk.store.task_action(self.dp, "claude", task, "start")
        time.sleep(0.02)
        self.lap.store.task_action(self.lp, "gpt", task, "block", detail="waiting for a key")
        self.desk.sync(self.shared)
        seen = self.lap.sync(self.shared)
        self.assertEqual([(c["title"], c["kept"]) for c in seen["imported"]["conflicts"]], [("Contested", "local")])
        back = self.desk.sync(self.shared)
        self.assertEqual(back["imported"]["conflicts"], [])  # said once, on the machine that saw it first
        self.assertEqual(self.desk.store.task_rows(self.dp)[0]["status"], "blocked")
        actions = [e["action"] for e in self.desk.store.task_events(self.dp, task)]
        self.assertIn("sync_conflict", actions)
        self.lap.sync(self.shared)
        self.assertEqual(self.uids(self.desk, "task_events", self.dp), self.uids(self.lap, "task_events", self.lp))
        self.assertEqual(self.lap.sync(self.shared)["imported"]["conflicts"], [])

    def test_a_task_in_a_state_this_version_does_not_know_is_not_applied(self):
        self.desk.store.create_task(self.dp, "claude", "From a newer memdex", "n/a")
        self.desk.sync(self.shared)
        path = next(Path(self.shared).rglob("tasks/*.json"))
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(dict(data, status="archived")), encoding="utf-8")
        self.assertEqual(self.lap.sync(self.shared)["imported"]["tasks"], 0)
        self.assertEqual(self.lap.store.task_rows(self.lp), [])


class Regressions(Base):
    def test_a_replaced_note_stops_being_current_on_the_other_machine_in_the_quick_pass(self):
        # Replacing a note does not edit the old one, so the quick pass (what every brief runs) never sent
        # it again and the other machine went on treating both the old and the new note as current.
        old = self.note(self.desk, self.dp, "deploy with script A", kind="decision")
        self.desk.store.db.execute("UPDATE notes SET created_at=created_at-600, updated_at=updated_at-600")
        self.desk.store.db.commit()
        self.both()
        self.desk.store.add_note(self.dp, "decision", "deploy with script B", "body", "claude", [], supersedes=old)
        self.desk.sync(self.shared, full=False)
        self.lap.sync(self.shared, full=False)
        rows = {r["title"]: r["superseded_by"] for r in self.lap.store.db.execute("SELECT * FROM notes")}
        self.assertIsNotNone(rows["deploy with script A"])
        self.assertIsNone(rows["deploy with script B"])
        found = [h["title"] for h in self.lap.store.search(self.lp, "deploy script", kinds=["decision"])]
        self.assertEqual(found, ["deploy with script B"])

    def test_a_task_that_arrives_before_its_parent_is_put_under_it_when_the_parent_comes(self):
        goal = self.desk.store.create_task(self.dp, "claude", "goal", "all steps checked")
        self.desk.store.create_task(self.dp, "claude", "step", "done", parent_id=goal)
        self.desk.sync(self.shared)
        uid = self.desk.store.db.execute("SELECT uid FROM tasks WHERE id=?", (goal,)).fetchone()[0]
        [written] = Path(self.shared).rglob(uid + ".json")
        late = Path(self.tmp, "not-copied-yet.json")
        os.replace(written, late)  # the carrier has brought the child and not yet the parent
        self.lap.sync(self.shared)
        os.replace(late, written)
        self.lap.sync(self.shared)
        rows = {r["title"]: r for r in self.lap.store.db.execute("SELECT * FROM tasks")}
        self.assertEqual(rows["step"]["parent_id"], rows["goal"]["id"])


class Projects(Base):
    def test_a_project_with_no_folder_here_waits_and_moves_when_it_is_mapped(self):
        only = self.desk.folder("work", "desk-only")
        self.note(self.desk, only, "no folder for this on the laptop")
        task = self.desk.store.create_task(only, "claude", "Waiting task", "It arrives")
        self.desk.sync(self.shared)
        report = self.lap.sync(self.shared)
        (pid, name), = report["imported"]["parked"].items()
        self.assertEqual(name, "desk-only")
        self.assertEqual(self.lap.store.db.execute("SELECT count(*) FROM notes WHERE project=?",
                                                   ("sync:" + pid,)).fetchone()[0], 1)
        self.assertEqual(multisync.status(self.lap.store)["parked"][0]["records"], 2)
        self.assertFalse(maintenance.prune(self.lap.store, all_projects=True, dry_run=False)["notes"])
        here = self.lap.folder("elsewhere", "renamed")
        done = multisync.set_map(self.lap.store, pid, here.root)
        self.assertEqual(done["key"], here.key)
        self.assertEqual([r["id"] for r in self.lap.store.task_rows(here)], [task])
        self.assertTrue(self.lap.store.search(here, "laptop"))
        self.note(self.lap, here, "written in the mapped folder")
        self.lap.sync(self.shared)
        self.assertEqual(self.desk.sync(self.shared)["imported"]["notes"], 1)
        self.assertEqual(self.desk.store.db.execute("SELECT count(*) FROM notes WHERE project=?",
                                                    (only.key,)).fetchone()[0], 2)

    def test_the_same_repository_at_two_paths_is_one_project(self):
        if not shutil.which("git"):
            self.skipTest("git is not installed")
        origin = os.path.join(self.desk.home, "g-drive", "engine")
        os.makedirs(origin)
        run = lambda *a, cwd: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
        run("init", "-q", cwd=origin)
        Path(origin, "a.txt").write_text("a\n", encoding="utf-8")
        run("add", "a.txt", cwd=origin)
        run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "first", cwd=origin)
        clone = os.path.join(self.lap.home, "c-drive", "engine-clone")
        os.makedirs(os.path.dirname(clone))
        run("clone", "-q", origin, clone, cwd=self.lap.home)
        dp, lp = projects.resolve(origin), projects.resolve(clone)
        self.note(self.desk, dp, "written on the G drive")
        self.desk.sync(self.shared)
        report = self.lap.sync(self.shared, here=lp)
        self.assertEqual((report["imported"]["notes"], report["imported"]["parked"]), (1, {}))
        self.assertEqual(self.lap.store.db.execute("SELECT project FROM notes").fetchone()[0], lp.key)

    def test_records_that_arrived_before_the_folder_move_in_when_it_is_first_used(self):
        if not shutil.which("git"):
            self.skipTest("git is not installed")
        origin = os.path.join(self.desk.home, "repo")
        os.makedirs(origin)
        run = lambda *a, cwd: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
        run("init", "-q", cwd=origin)
        Path(origin, "a.txt").write_text("a\n", encoding="utf-8")
        run("add", "a.txt", cwd=origin)
        run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "first", cwd=origin)
        self.note(self.desk, projects.resolve(origin), "arrives early")
        self.desk.sync(self.shared)
        self.assertEqual(len(self.lap.sync(self.shared)["imported"]["parked"]), 1)
        clone = os.path.join(self.lap.home, "later")
        run("clone", "-q", origin, clone, cwd=self.lap.home)
        lp = projects.resolve(clone)
        self.note(self.lap, lp, "the folder exists now")
        report = self.lap.sync(self.shared)
        self.assertEqual(len(report["adopted"]), 1)
        self.assertEqual(self.lap.store.db.execute("SELECT count(*) FROM notes WHERE project=?", (lp.key,)).fetchone()[0], 2)
        self.assertEqual(multisync.status(self.lap.store)["parked"], [])

    def test_of_two_clones_on_one_machine_the_busier_one_is_the_project(self):
        if not shutil.which("git"):
            self.skipTest("git is not installed")
        run = lambda *a, cwd: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
        main = os.path.join(self.desk.home, "z-main")
        os.makedirs(main)
        run("init", "-q", cwd=main)
        Path(main, "a.txt").write_text("a\n", encoding="utf-8")
        run("add", "a.txt", cwd=main)
        run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "first", cwd=main)
        scratch = os.path.join(self.desk.home, "a-scratch")
        run("clone", "-q", main, scratch, cwd=self.desk.home)
        laptop = os.path.join(self.lap.home, "checkout")
        run("clone", "-q", main, laptop, cwd=self.lap.home)
        mp, sp, lp = projects.resolve(main), projects.resolve(scratch), projects.resolve(laptop)
        self.note(self.desk, sp, "one note in a scratch clone")
        for n in range(3):
            self.note(self.desk, mp, f"main work {n}")
        self.desk.sync(self.shared)
        self.lap.sync(self.shared, here=lp)
        count = lambda key: self.lap.store.db.execute("SELECT count(*) FROM notes WHERE project=?", (key,)).fetchone()[0]
        self.assertEqual(count(lp.key), 3)
        ids = multisync.project_ids(self.desk.store, refresh=True)
        self.note(self.desk, sp, "the scratch clone grows")
        for n in range(5):
            self.note(self.desk, sp, f"more {n}")
        self.assertEqual(multisync.project_ids(self.desk.store, refresh=True), ids)  # names do not flip

    def test_machine_notes_stay_on_their_machine(self):
        from memdex.store import MACHINE
        self.desk.store.add_note(MACHINE, "tool", "winget on this PC", "needs --accept-source-agreements", "claude", [])
        self.note(self.desk, self.dp, "a project note")
        report, _ = self.both()
        self.assertEqual(report["imported"]["notes"], 1)
        self.assertEqual(self.lap.store.db.execute("SELECT count(*) FROM notes WHERE project='*'").fetchone()[0], 0)


class Messages(Base):
    def test_messages_stay_home_unless_switched_on_and_then_arrive_as_a_record_not_as_mail(self):
        first = self.desk.store.post(self.dp, "claude", "can you review the parser?", to="gpt")
        self.both()
        self.assertEqual(self.lap.store.db.execute("SELECT count(*) FROM messages").fetchone()[0], 0)
        for machine in (self.desk, self.lap):
            multisync.put(machine.store.db, "messages", "1")
        reply = self.desk.store.post(self.dp, "gpt", "looks right", to="claude", reply_to=first)
        report, back = self.both()
        self.assertEqual(report["imported"]["messages"], 2)
        rows = {r["id"]: r for r in self.lap.store.db.execute("SELECT * FROM messages")}
        self.assertEqual(set(rows), {first, reply})
        self.assertEqual(rows[reply]["reply_to"], first)
        self.assertEqual(rows[first]["origin"], multisync.get(self.desk.store.db, "machine_id"))
        for agent in ("gpt", "claude"):
            self.assertEqual(self.lap.store.unread_count(self.lp, agent), 0)
        self.assertEqual(self.desk.store.unread_count(self.dp, "gpt"), 1)
        self.assertEqual(back["imported"]["messages"], 0)  # its own messages do not come back as new
        mine = self.lap.store.post(self.lp, "claude", "written on the laptop", to="gpt")
        self.assertGreater(mine, reply)
        self.assertEqual(self.lap.store.unread_count(self.lp, "gpt"), 1)


class Extras(Base):
    def test_profile_lines_arrive_once_as_proposals(self):
        profile.add(self.desk.store.db, "Replies in Korean, casual tone", "user", approved=True)
        self.desk.store.db.commit()
        report, _ = self.both()
        self.assertEqual(report["imported"]["profile"], 1)
        line, = profile.rows(self.lap.store.db)
        self.assertEqual((line["text"], line["status"]), ("Replies in Korean, casual tone", "proposed"))
        profile.remove(self.lap.store.db, line["id"])
        self.lap.store.db.commit()
        self.assertEqual(self.lap.sync(self.shared)["imported"]["profile"], 0)
        self.assertEqual(profile.rows(self.lap.store.db), [])

    def test_team_seats_travel_and_the_later_edit_of_a_seat_wins(self):
        task = self.desk.store.create_task(self.dp, "claude", "Seat task", "done")
        self.note(self.lap, self.lp, "so the laptop knows the project")
        self.desk.store.db.executescript(team._SCHEMA)
        team.set_role(self.desk.store.db, self.dp.key, "reviewer", "gpt", "gpt-6.2-astra", "reads diffs")
        self.desk.store.db.execute("INSERT INTO team_task_roles(project, task, role) VALUES(?,?,?)",
                                   (self.dp.key, task, "reviewer"))
        self.desk.store.db.commit()
        self.both()
        seat = self.lap.store.db.execute("SELECT agent, model FROM team_roles WHERE project=? AND role='reviewer'",
                                         (self.lp.key,)).fetchone()
        self.assertEqual(tuple(seat), ("gpt", "gpt-6.2-astra"))
        self.assertEqual(self.lap.store.db.execute("SELECT role FROM team_task_roles WHERE project=? AND task=?",
                                                   (self.lp.key, task)).fetchone()[0], "reviewer")
        time.sleep(0.02)
        team.set_role(self.lap.store.db, self.lp.key, "reviewer", "claude", "", "reads diffs")
        self.lap.store.db.commit()
        self.both()
        self.assertEqual(self.desk.store.db.execute("SELECT agent FROM team_roles WHERE project=? AND role='reviewer'",
                                                    (self.dp.key,)).fetchone()[0], "claude")


class Automatic(Base):
    def test_auto_runs_only_with_a_folder_keeps_its_interval_and_never_raises(self):
        self.assertEqual(multisync.auto(self.lap.store, self.lp), "")
        self.note(self.lap, self.lp, "known project")
        self.both()
        for machine in (self.desk, self.lap):
            multisync.put(machine.store.db, "directory", self.shared)
            multisync.put(machine.store.db, "hostname", __import__("socket").gethostname().lower())
            multisync.put(machine.store.db, "name", machine.host)
        self.note(self.desk, self.dp, "written while the laptop slept")
        self.assertEqual(multisync.auto(self.desk.store, self.dp, every=0), "")  # sends, nothing arrives
        line = multisync.auto(self.lap.store, self.lp, every=0)
        self.assertIn("1 note(s) arrived from desk", line)
        self.note(self.desk, self.dp, "a second one")
        multisync.auto(self.desk.store, self.dp, every=0)
        self.assertEqual(multisync.auto(self.lap.store, self.lp, every=3600), "")  # too soon
        self.assertIn("1 note(s)", multisync.auto(self.lap.store, self.lp, every=0))
        multisync.put(self.lap.store.db, "directory", os.path.join(self.tmp, "unplugged"))
        self.assertEqual(multisync.auto(self.lap.store, self.lp, every=0), "")
        multisync.put(self.lap.store.db, "directory", self.shared)
        multisync.put(self.lap.store.db, "auto", "0")
        self.note(self.desk, self.dp, "a third one")
        multisync.auto(self.desk.store, self.dp, every=0)
        self.assertEqual(multisync.auto(self.lap.store, self.lp, every=0), "")

    def test_the_quick_pass_sends_only_what_changed_and_skips_folders_that_did_not(self):
        for n in range(3):
            self.note(self.desk, self.dp, f"old {n}")
        self.both()
        self.desk.store.db.execute("UPDATE notes SET created_at=created_at-60, updated_at=updated_at-60")
        self.desk.store.db.commit()
        self.note(self.desk, self.dp, "new")
        sent = self.desk.sync(self.shared, full=False)["exported"]
        self.assertEqual((sent["notes"], sent["written"] >= 1), (1, True))
        self.assertEqual(self.lap.sync(self.shared, full=False)["imported"]["notes"], 1)
        seen = multisync.get(self.lap.store.db, "seen")
        self.assertEqual(self.lap.sync(self.shared, full=False)["imported"]["notes"], 0)
        self.assertEqual(multisync.get(self.lap.store.db, "seen"), seen)

    def test_the_first_records_from_another_machine_are_preceded_by_a_backup(self):
        self.note(self.desk, self.dp, "one")
        self.desk.sync(self.shared)
        report = multisync.run(self.lap.store, self.shared, host="lap")
        self.addCleanup(shutil.rmtree, os.path.dirname(report["backup"]), True)
        self.assertTrue(os.path.isfile(report["backup"]))
        self.assertNotIn("backup", multisync.run(self.lap.store, self.shared, host="lap"))


class Command(Base):
    def run_cli(self, machine, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--db", machine.db, "sync", "--path", self.lp.root if machine is self.lap else self.dp.root, *args])
        return code, out.getvalue()

    def test_the_command_remembers_its_folder_previews_and_reports(self):
        self.note(self.desk, self.dp, "seen from the command line")
        for machine in (self.desk, self.lap):
            machine.store.close()
        code, out = self.run_cli(self.lap, "--status")
        self.assertEqual(code, 0)
        self.assertIn("not set up", out)
        code, out = self.run_cli(self.desk, self.shared, "--no-backup", "--name", "desk")
        self.assertEqual(code, 0)
        self.assertIn("out: 1 note(s)", out)
        multisync_dir = Path(self.shared)
        self.assertTrue(any(multisync_dir.rglob("notes/*.json")))
        code, out = self.run_cli(self.lap, self.shared, "--dry-run")
        self.assertIn("1 note(s)", out)
        self.assertIn("Nothing was changed", out)
        code, out = self.run_cli(self.lap, self.shared, "--no-backup", "--name", "lap")
        self.assertIn("in: 1 note(s)", out)
        code, out = self.run_cli(self.lap, "--status")
        self.assertIn("this machine: lap", out)
        self.assertIn("desk:", out)
        code, out = self.run_cli(self.lap, "--no-backup")  # the folder is remembered
        self.assertEqual(code, 0)
        self.assertIn("in: 0 note(s)", out)
        self.desk.store, self.lap.store = Store(self.desk.db), Store(self.lap.db)


class Guide(unittest.TestCase):
    """The walkthrough and the skill name things that exist."""

    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_skill_parses_and_its_script_and_guide_are_there(self):
        from memdex import skills
        name, desc = skills.parse(os.path.join(self.ROOT, "skills", "memdex-link", "SKILL.md"))
        self.assertEqual(name, "memdex-link")
        self.assertIn("memdex sync", desc)
        for rel in ("skills/memdex-link/scripts/link-syncthing.ps1", "docs/multi-machine.md"):
            self.assertTrue(os.path.isfile(os.path.join(self.ROOT, *rel.split("/"))), rel)

    def test_guide_uses_only_flags_the_command_has(self):
        import re
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            main(["sync", "--help"])
        known = set(re.findall(r"--[a-z-]+", out.getvalue()))
        text = open(os.path.join(self.ROOT, "docs", "multi-machine.md"), encoding="utf-8").read()
        used = set(re.findall(r"memdex sync[^\n`]*", text))
        flags = {f for line in used for f in re.findall(r"--[a-z-]+", line)}
        self.assertTrue(flags)
        self.assertLessEqual(flags, known)


if __name__ == "__main__":
    unittest.main()
