"""Organization changes must stay explicit, atomic, scoped and reversible."""
from contextlib import closing
import copy
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from memdex import organizer as org, studio_projects as projects
from memdex.project import Project
from memdex.store import Store
from memdex.studio_rpc import Studio


class OrganizerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = str(Path(self.tmp.name) / 'memory.db')
        self.project = self.make_project('current')
        self.old = self.make_project('old')
        self.rows = [self.row(self.project, codex=3), self.row(self.old)]
        self.store = Store(self.path)
        self.addCleanup(self.store.close)
        org.ensure(self.store.db)

    def make_project(self, name):
        root = str(Path(self.tmp.name) / name)
        return Project(root, os.path.normcase(root), name, False)

    def row(self, project, **extra):
        return dict(key=project.key, name=project.name, seen=time.time()-120*org.DAY,
                    meta=dict(category='active', exists=True, gitRemote=''), **extra)

    def notes(self, **kw):
        return [self.store.add_note(self.project, 'decision', '검색 정책', '동일한 결정', 'tester', **kw)
                for _ in range(2)]

    def plan(self):
        return org.preview(self.path, self.project, self.rows)['plan']

    def select(self, plan, *kinds):
        return dict(plan=plan['id'], selected=[i['id'] for i in plan['items'] if i['kind'] in kinds])

    def applied(self, *kinds):
        plan = self.plan()
        body = self.select(plan, *kinds)
        org.apply(self.path, self.project, self.rows, body)
        return org.read(self.path, self.project)['history']['id'], body

    def test_preview_is_non_mutating_and_scopes_notes(self):
        self.notes()
        self.store.add_note(self.old, 'decision', '검색 정책', '동일한 결정', 'tester')
        before = [dict(r) for r in self.store.db.execute('SELECT * FROM notes')]
        plan = self.plan()
        self.assertEqual({i['kind'] for i in plan['items']}, {'archive','duplicates','conversations'})
        self.assertEqual(before, [dict(r) for r in self.store.db.execute('SELECT * FROM notes')])
        self.assertEqual(projects.load_prefs(self.path), projects._empty_prefs())
        self.assertTrue(all('action' not in i and 'evidence' not in i for i in plan['items']))

    def test_apply_selected_and_undo_persist_and_are_idempotent(self):
        ids = self.notes()
        change, body = self.applied('archive','duplicates')
        self.assertEqual([r[0] for r in self.store.db.execute('SELECT archived FROM notes ORDER BY id')], [0,1])
        self.assertEqual(projects.load_prefs(self.path)['bucketOverrides'], {self.old.key:'temp'})
        self.assertTrue(org.apply(self.path,self.project,self.rows,body)['already_applied'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM studio_organize_changes').fetchone()[0],1)
        org.undo(self.path,self.project,change)
        org.undo(self.path,self.project,change)
        self.assertEqual([r[0] for r in self.store.db.execute('SELECT archived FROM notes ORDER BY id')], [0,0])
        self.assertEqual(projects.load_prefs(self.path),projects._empty_prefs())
        self.assertEqual(org.read(self.path,self.project)['plan']['state'],'undone')
        self.assertEqual(len(ids),2)

    def test_only_selected_candidates_change(self):
        self.notes()
        self.applied('archive')
        self.assertEqual(self.store.db.execute('SELECT SUM(archived) FROM notes').fetchone()[0],0)

    def test_stale_note_blocks_entire_batch(self):
        ids = self.notes()
        plan = self.plan()
        with self.store.db:
            self.store.db.execute('UPDATE notes SET body=? WHERE id=?',('new decision',ids[1]))
        with self.assertRaises(ValueError):
            org.apply(self.path,self.project,self.rows,self.select(plan,'archive','duplicates'))
        self.assertEqual(projects.load_prefs(self.path),projects._empty_prefs())

    def test_new_open_task_blocks_stale_archive(self):
        plan = self.plan()
        self.store.create_task(self.old,'tester','새 작업','검증')
        with self.assertRaises(ValueError):
            org.apply(self.path,self.project,self.rows,self.select(plan,'archive'))

    def test_new_pref_blocks_apply_and_later_pref_blocks_undo(self):
        plan = self.plan()
        prefs = projects._empty_prefs(); prefs['pinned'] = [self.project.key]
        projects.save_prefs(self.path,prefs)
        with self.assertRaises(ValueError):
            org.apply(self.path,self.project,self.rows,self.select(plan,'archive'))
        change, _ = self.applied('archive')
        prefs['pinned'].append(self.old.key)
        projects.save_prefs(self.path,prefs)
        with self.assertRaises(ValueError):
            org.undo(self.path,self.project,change)

    def test_undo_preserves_later_note_edits(self):
        ids = self.notes(); change, _ = self.applied('duplicates')
        with self.store.db:
            self.store.db.execute('UPDATE notes SET title=? WHERE id=?',('후속 수정',ids[1]))
        with self.assertRaises(ValueError):org.undo(self.path,self.project,change)
        self.assertEqual(self.store.db.execute('SELECT title FROM notes WHERE id=?',(ids[1],)).fetchone()[0],'후속 수정')

    def test_current_pinned_manual_active_and_claimed_are_protected(self):
        names = ['pinned','manual','active','claimed','open','recent','gone']
        ps = {n:self.make_project(n) for n in names}
        self.rows += [self.row(p) for p in ps.values()]
        self.rows[-2]['seen']=time.time()-10*org.DAY
        self.rows[-1]['seen']=time.time()-31*org.DAY
        self.rows[-1]['meta']['exists']=False
        prefs=projects._empty_prefs();prefs['pinned']=[ps['pinned'].key]
        prefs['groups']={'mine':{'name':'직접','members':[ps['manual'].key],'color':''}}
        projects.save_prefs(self.path,prefs)
        self.store.create_task(ps['open'],'tester','열린 작업','검증')
        with self.store.db:
            self.store.db.execute('INSERT INTO sessions(project,agent,started_at,last_seen_at) VALUES (?,?,?,?)',
                                 (ps['active'].key,'tester',time.time(),time.time()))
        self.store.claim(ps['claimed'],'tester',['file.py'],'working')
        items=[i for i in self.plan()['items'] if i['kind']=='archive']
        self.assertEqual({i['members'][0]['key'] for i in items},{self.old.key,ps['gone'].key})

    def test_group_requires_exact_remote_and_respects_ungrouped(self):
        a,b=self.make_project('copy-a'),self.make_project('copy-b')
        pair=[self.row(a),self.row(b)]
        for r in pair:
            r['cluster']={'id':'same','name':'같은 프로젝트','reason':'git-remote','manual':False}
            r['meta']['gitRemote']='https://example.org/team/repo'
        self.rows+=pair
        change,_=self.applied('group')
        groups=projects.load_prefs(self.path)['groups']
        self.assertEqual(next(iter(groups.values()))['members'],sorted([a.key,b.key]))
        # Exercise the real catalog renderer after applying (not only stored prefs).
        annotated={r['key']:r['cluster'] for r in projects.annotate_groups(self.rows,db=self.path)}
        self.assertTrue(annotated[a.key]['manual'])
        self.assertEqual(annotated[a.key]['id'],annotated[b.key]['id'])
        self.assertEqual(annotated[a.key]['name'],'같은 프로젝트')
        org.undo(self.path,self.project,change)
        prefs=projects._empty_prefs();prefs['ungrouped']=[a.key];projects.save_prefs(self.path,prefs)
        self.assertFalse(any(i['kind']=='group' for i in self.plan()['items']))

    def test_pinned_and_important_notes_are_never_archived(self):
        ids=self.notes()
        pinned=self.store.add_note(self.project,'decision','검색 정책','동일한 결정','tester',pinned=True)
        important=self.store.add_note(self.project,'decision','검색 정책','동일한 결정','tester',importance=3)
        self.applied('duplicates')
        self.assertEqual([r[0] for r in self.store.db.execute('SELECT id FROM notes WHERE archived=0')],[pinned,important])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM notes WHERE archived=1').fetchone()[0],len(ids))

    def test_distinct_validity_and_references_are_not_duplicates(self):
        self.store.add_note(self.project,'decision','정책','내용','tester',valid_until=time.time()+1000)
        self.store.add_note(self.project,'decision','정책','내용','tester')
        self.assertFalse(any(i['kind']=='duplicates' for i in self.plan()['items']))

    def test_stale_task_is_advisory_and_cannot_be_applied(self):
        tid=self.store.create_task(self.project,'tester','검토 필요','검증')
        with self.store.db:self.store.db.execute('UPDATE tasks SET updated_at=? WHERE id=?',(time.time()-20*org.DAY,tid))
        plan=self.plan(); task=next(i for i in plan['items'] if i['kind']=='task')
        self.assertFalse(task['applicable'])
        with self.assertRaises(ValueError):org.apply(self.path,self.project,self.rows,self.select(plan,'task'))
        self.assertEqual(self.store.db.execute('SELECT status FROM tasks WHERE id=?',(tid,)).fetchone()[0],'todo')

    def test_expiry_scope_and_untrusted_ids(self):
        plan=self.plan(); body=self.select(plan,'archive')
        with self.assertRaises(ValueError):org.apply(self.path,self.old,self.rows,body)
        for selected in [[],["x' OR 1=1 --"],body['selected']*2,[{}]]:
            with self.subTest(selected=selected),self.assertRaises(ValueError):
                org.apply(self.path,self.project,self.rows,dict(plan=plan['id'],selected=selected))
        with patch.object(org.time,'time',return_value=time.time()+org.PLAN_AGE+1):
            with self.assertRaises(ValueError):org.apply(self.path,self.project,self.rows,body)

    def test_ai_is_bounded_redacted_and_never_applies(self):
        self.notes()
        self.rows[1]['name']='api_key=super-secret-value'
        plan=self.plan()
        with patch.object(org.threading,'Thread') as thread:
            self.assertTrue(org.advise(self.path,self.project,dict(plan=plan['id'],model='qwen2.5:latest'))['started'])
            self.assertFalse(org.advise(self.path,self.project,dict(plan=plan['id'],model='qwen2.5:latest'))['started'])
        args=thread.call_args.kwargs['args'];payload=args[-2];allowed=args[-1]
        self.assertLessEqual(len(payload.encode()),7500)
        self.assertLessEqual(len(json.loads(payload)),12)
        self.assertNotIn('super-secret-value',payload)
        self.assertNotIn(self.old.key,payload)
        output={'suggestions':[{'id':next(iter(allowed)),'priority':'high','reason':'먼저 검토'}]}
        with patch.object(org,'run_ollama',return_value=('completed',json.dumps(output))):org._ai_worker(*args)
        state=org.read(self.path,self.project)['plan']
        self.assertEqual(state['ai_state'],'completed')
        self.assertEqual(state['state'],'ready')
        self.assertEqual(self.store.db.execute('SELECT SUM(archived) FROM notes').fetchone()[0],0)

    def test_ai_rejects_invented_actions(self):
        plan=self.plan()
        with patch.object(org.threading,'Thread') as thread:
            org.advise(self.path,self.project,dict(plan=plan['id'],model='local'))
        output={'suggestions':[{'id':'invented','priority':'high','reason':'delete all'}]}
        with patch.object(org,'run_ollama',return_value=('completed',json.dumps(output))):
            org._ai_worker(*thread.call_args.kwargs['args'])
        self.assertEqual(org.read(self.path,self.project)['plan']['ai_state'],'failed')

    def test_rpc_requires_current_token_and_works_without_checkout(self):
        studio=Studio(self.path,25);studio.project=self.project;studio.live=False;studio.token='test-token'
        studio.groups=lambda:self.rows
        with patch.object(studio.chats,'refresh'):
            with self.assertRaises(ValueError):studio.dispatch('write',dict(token='wrong',action='organize/preview',body={}))
            result=studio.dispatch('write',dict(token=studio.token,action='organize/preview',body={}))
        self.assertEqual(len(result['plan']['items']),2)


if __name__=='__main__':unittest.main()
