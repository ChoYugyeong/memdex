"""Real RPC, durable steps, isolated providers; no model calls or user databases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import contextlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from memdex import collaboration, studio_auto, studio_collaboration as team
from memdex.project import resolve
from memdex.store import Store
from memdex.studio_messages import send
from memdex.studio_rpc import Studio
from memdex.tools import Session, tool_profile


class CollaborationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = resolve(self.root)
        self.path = self.root / 'store.db'
        self.store = Store(str(self.path))
        self.addCleanup(self.store.close)
        self.view = Studio(self.path, 100)
        self.view.settings = self.root / 'last-project.txt'
        self.token = self.view.select(self.project, True)['token']
        launcher = patch.object(studio_auto.review, 'launch')
        self.launch = launcher.start()
        self.addCleanup(launcher.stop)

    def send(self, mode='supervisor', **extra):
        return send(self.path, self.project, dict(models=['model:claude','model:qwen'], text='Improve the conversation flow.',
                                                key='one', collaboration=dict(mode=mode,lead='model:claude'), **extra))['id']

    def read(self, mid):
        return self.view.dispatch('read', dict(token=self.token, endpoint=f'thread/{mid}'))['messages']

    def control(self, mid, action, attempt=1):
        return self.view.dispatch('write', dict(token=self.token,action=f'collaboration/{action}',body=dict(id=mid,attempt=attempt)))

    def test_supervisor_runs_once_and_every_step_has_persisted_phase(self):
        mid = self.send()
        self.assertEqual(self.send(), mid)
        self.launch.assert_called_once()
        calls = []
        def model(actor, payload, config, system):
            calls.append((actor,json.loads(payload)))
            return 'completed', f'result {len(calls)}'
        with patch.object(studio_auto,'run_model',side_effect=model):
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(lambda _: team.worker(self.path,mid,1),range(2)))
        self.assertEqual([a for a,_ in calls],['model:claude','model:qwen','model:claude'])
        self.assertEqual([len(p['priorStageResults']) for _,p in calls],[0,1,2])
        rows=self.read(mid)
        self.assertEqual(rows[0]['collaboration']['state'],'completed')
        self.assertEqual([r['collaborationStep']['stage'] for r in rows[1:]],['plan','work','synthesis'])
        self.assertTrue(all(r['reply']==mid for r in rows[1:]))
        self.assertNotIn('modelStatuses',rows[0])

    def test_roundtable_keeps_first_and_review_rounds_independent(self):
        mid=self.send('roundtable')
        payloads=[]
        def model(actor,payload,*args):
            payloads.append(json.loads(payload))
            return 'completed',f'opinion-{len(payloads)}'
        with patch.object(studio_auto,'run_model',side_effect=model):team.worker(self.path,mid,1)
        self.assertEqual(len(payloads),5)
        self.assertEqual([len(p['priorStageResults']) for p in payloads],[0,0,2,2,4])
        self.assertEqual(payloads[2]['priorStageResults'],payloads[3]['priorStageResults'])
        self.assertEqual([r['collaborationStep']['stage'] for r in self.read(mid)[1:]],['opinion','opinion','discussion','discussion','synthesis'])

    def test_review_mode_has_one_draft_review_revision(self):
        mid=self.send('review')
        with patch.object(studio_auto,'run_model',return_value=('completed','answer')) as model:
            team.worker(self.path,mid,1)
        self.assertEqual(model.call_count,3)
        self.assertEqual([r['collaborationStep']['stage'] for r in self.read(mid)[1:]],['draft','review','revision'])

    def test_retry_preserves_completed_steps_and_only_resumes_unfinished(self):
        mid=self.send()
        with patch.object(studio_auto,'run_model',side_effect=[('completed','plan evidence'),('failed','offline')]):
            team.worker(self.path,mid,1)
        before=self.read(mid)
        self.assertEqual(before[0]['collaboration']['state'],'failed')
        self.control(mid,'retry')
        with patch.object(studio_auto,'run_model',return_value=('completed','recovered')) as model:
            team.worker(self.path,mid,2)
        after=self.read(mid)
        self.assertEqual(model.call_count,2)
        self.assertEqual(after[1]['id'],before[1]['id'])
        self.assertEqual(after[0]['collaboration']['state'],'completed')

    def test_cancel_discards_late_reply_and_remaining_calls(self):
        mid=self.send()
        started, release=threading.Event(),threading.Event()
        def model(*args):
            started.set(); release.wait(5)
            return 'completed','must not be saved'
        with patch.object(studio_auto,'run_model',side_effect=model) as mocked:
            with ThreadPoolExecutor(1) as pool:
                future=pool.submit(team.worker,self.path,mid,1)
                self.assertTrue(started.wait(5))
                try:self.control(mid,'cancel')
                finally:release.set()
                future.result()
        self.assertEqual(len(self.read(mid)),1)
        self.assertEqual(self.read(mid)[0]['collaboration']['state'],'cancelled')
        self.assertEqual(mocked.call_count,1)

    def test_stale_run_can_resume_and_old_attempt_cannot_publish(self):
        mid=self.send()
        with self.store.db:
            self.store.db.execute("UPDATE studio_collaboration_runs SET state='running',updated=? WHERE request=?",(time.time()-team.auto.STALE_AFTER-1,mid))
        self.assertEqual(self.read(mid)[0]['collaboration']['state'],'interrupted')
        self.control(mid,'retry')
        with patch.object(studio_auto,'run_model',return_value=('completed','current')) as mocked:
            team.worker(self.path,mid,1)
            mocked.assert_not_called()
            team.worker(self.path,mid,2)
        self.assertEqual(self.read(mid)[0]['collaboration']['attempt'],2)

    def test_scope_token_and_mode_receipt_are_checked(self):
        mid=self.send()
        with self.assertRaises(ValueError):self.send('roundtable')
        other=self.root/'other';other.mkdir()
        with self.assertRaises(ValueError):team.control(self.path,resolve(other),dict(id=mid,attempt=1),'cancel')
        with self.assertRaises(ValueError):self.view.dispatch('write',dict(token='wrong',action='collaboration/cancel',body=dict(id=mid,attempt=1)))
        with self.assertRaises(ValueError):self.control(mid,'retry')

    def test_followup_waits_for_active_workflow(self):
        mid=self.send()
        with self.assertRaisesRegex(ValueError,'진행 중인'):
            send(self.path,self.project,dict(models=['model:claude','model:qwen'],text='next',key='two',reply=mid))
        self.control(mid,'cancel')
        next_id=send(self.path,self.project,dict(models=['model:claude','model:qwen'],text='next',key='two',reply=mid))['id']
        self.assertGreater(next_id,mid)

    def test_invalid_modes_participants_and_automatic_file_are_atomic(self):
        for config in [dict(mode='unknown'),dict(mode='supervisor',lead='model:codex'),dict(mode='supervisor',extra=True)]:
            with self.assertRaises(ValueError):
                send(self.path,self.project,dict(models=['model:claude','model:qwen'],text='hello',key='bad',collaboration=config))
        for models in [['model:claude'],['model:claude','model:codex','model:qwen','model:gemini']]:
            with self.assertRaises(ValueError):
                send(self.path,self.project,dict(models=models,text='hello',key='bad',collaboration=dict(mode='review')))
        with self.assertRaises(ValueError):self.send(file=':project')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM messages').fetchone()[0],0)

    def test_explicit_file_snapshot_and_context_not_unrelated_chat(self):
        (self.root/'brief.txt').write_text('the attached file',encoding='utf-8')
        send(self.path,self.project,dict(to='model:qwen',text='other secret chat',key='unrelated'))
        mid=self.send(file='brief.txt')
        payloads=[]
        def model(actor,payload,*args):payloads.append(payload);return 'completed','okay'
        with patch.object(studio_auto,'run_model',side_effect=model):team.worker(self.path,mid,1)
        self.assertTrue(all('the attached file' in p and 'other secret chat' not in p for p in payloads))

    def test_launch_failure_and_truncated_result_are_retryable(self):
        with patch.object(studio_auto.review,'launch',side_effect=OSError('denied')):mid=self.send()
        self.assertEqual(self.read(mid)[0]['collaboration']['state'],'failed')
        self.control(mid,'retry')
        with patch.object(studio_auto,'run_model',return_value=('truncated','partial')):team.worker(self.path,mid,2)
        self.assertEqual(len(self.read(mid)),1)
        self.assertEqual(self.read(mid)[0]['collaboration']['state'],'failed')

    def test_native_mode_uses_project_routes_and_does_not_send(self):
        task=self.store.create_task(self.project,'codex','Compare options','Record evidence and dissent')
        a='route:'+'1'*32;b='route:'+'2'*32
        self.store.register_route(self.project,a,'codex','author',task_id=task)
        self.store.register_route(self.project,b,'claude','peer',task_id=task)
        session=Session(self.store,'codex',cwd=str(self.root),home=str(self.root))
        result=session.collaborate('set',task,'roundtable',[a,b],a)
        self.assertIn('no messages sent',result)
        self.assertIn('roundtable',session.collaborate('status',task))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM messages').fetchone()[0],0)
        with self.assertRaises(ValueError):session.collaborate('set',task,'review',[a,'wrong'],a)
        self.assertIn('collaborate',tool_profile('')[0])

    def test_cli_mode_catalog_and_status_use_same_protocol(self):
        from memdex.cli import main
        out=io.StringIO()
        with contextlib.redirect_stdout(out):
            result=main(['collaborate','modes','--path',str(self.root),'--db',str(self.path)])
        self.assertEqual(result,0)
        self.assertIn('roundtable',out.getvalue())
        self.assertIn('supervisor',out.getvalue())

    def test_three_peer_meeting_has_exactly_seven_steps(self):
        config=collaboration.validate(dict(mode='roundtable',lead='model:qwen'),['model:claude','model:codex','model:qwen'])
        mid=send(self.path,self.project,dict(models=['model:claude','model:codex','model:qwen'],text='Choose a design',key='three',collaboration=config))['id']
        with patch.object(studio_auto,'run_model',return_value=('completed','evidence')) as mocked:team.worker(self.path,mid,1)
        rows=self.read(mid)
        self.assertEqual(mocked.call_count,7)
        self.assertEqual([r['from'] for r in rows[1:4]],['model:claude','model:codex','model:qwen'])
        self.assertEqual([r['from'] for r in rows[4:7]],['model:claude','model:codex','model:qwen'])
        self.assertEqual(rows[7]['from'],'model:qwen')

    def test_korean_team_context_is_bounded_and_latest_question_preserved(self):
        mid=send(self.path,self.project,dict(models=['model:claude','model:codex','model:qwen'],text='현재 질문은 반드시 보존해 주세요.',key='bounded',collaboration=dict(mode='roundtable',lead='model:qwen')))['id']
        seen=[]
        def model(actor,payload,config,system):
            seen.append(json.loads(payload))
            self.assertLessEqual(len((system+payload).encode()),studio_auto.providers.OLLAMA_INPUT_BYTES)
            return 'completed','한국어 긴 검토 내용과 근거. '*1000
        with patch.object(studio_auto,'run_model',side_effect=model):team.worker(self.path,mid,1)
        self.assertEqual(self.read(mid)[0]['collaboration']['state'],'completed')
        self.assertEqual(seen[-1]['conversation'][-1]['content'],'현재 질문은 반드시 보존해 주세요.')
        self.assertEqual(len(seen[-1]['priorStageResults']),6)
        self.assertTrue(all('[excerpt:' in r['content'] for r in seen[-1]['priorStageResults']))

    def test_stale_run_must_be_cancelled_or_resumed_before_followup(self):
        mid=self.send()
        with self.store.db:self.store.db.execute('UPDATE studio_collaboration_runs SET updated=?',(time.time()-team.auto.STALE_AFTER-1,))
        with self.assertRaisesRegex(ValueError,'진행 중인'):
            send(self.path,self.project,dict(models=['model:claude','model:qwen'],text='next',key='next',reply=mid))
        self.control(mid,'cancel')
        self.assertEqual(self.read(mid)[0]['collaboration']['state'],'cancelled')


if __name__=='__main__':unittest.main()
