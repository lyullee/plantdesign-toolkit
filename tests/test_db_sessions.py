import threading
from unittest.mock import patch

from plantdesign.integration import IntegrationService
from plantdesign.errors import Conflict
from .support import DatabaseCase
from .test_design_system import basic_plan


class SessionRegressionTests(DatabaseCase):
    verification_phase='기존 기능 재확인'

    def test_session_keeps_completed_transactions_after_later_rollback(self):
        with self.db.session():
            with self.db.transaction():
                self.service.update_resource('projects',self.project['id'],{'revision':1,'name':'committed'})
            with self.assertRaises(RuntimeError):
                with self.db.transaction():
                    self.service.update_resource('projects',self.project['id'],{'revision':2,'name':'rolled back'})
                    raise RuntimeError('interrupted step')
            self.assertEqual(self.db.get('project',self.project['id'])['name'],'committed')
        self.assertIsNone(self.db._session_connection.get())
        self.assertIsNone(self.db._active_connection.get())
        self.assertEqual(self.db.get('project',self.project['id'])['revision'],2)
        self.assertEqual(len(self.db.list('audit_event',{'entity_id':self.project['id']})),2)

    def test_nested_session_does_not_commit_outer_transaction(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                with self.db.session():
                    self.service.update_resource('projects',self.project['id'],{'revision':1,'name':'rollback'})
                raise RuntimeError('rollback outer transaction')
        self.assertEqual(self.db.get('project',self.project['id'])['revision'],1)

    def test_thread_sessions_use_separate_connections_and_clean_up(self):
        connections=[]; errors=[]
        gate=threading.Barrier(2)
        def worker():
            try:
                with self.db.session():
                    connections.append(self.db._session_connection.get())
                    gate.wait(5)
                    self.db.get('project',self.project['id'])
            except Exception as exc:
                errors.append(str(exc))
        with self.db.session():
            main=self.db._session_connection.get()
            threads=[threading.Thread(target=worker) for _ in range(2)]
            for thread in threads: thread.start()
            for thread in threads: thread.join(10)
            self.assertTrue(all(not thread.is_alive() for thread in threads))
            self.assertEqual(errors,[])
            self.assertTrue(all(connection is not main for connection in connections))
            self.assertIsNot(connections[0],connections[1])

    def test_integrity_error_rolls_back_and_session_remains_usable(self):
        with self.db.session():
            with self.assertRaises(Conflict):
                with self.db.transaction():
                    self.db.insert('project',{'id':self.project['id'],'name':'duplicate','description':'','metadata_json':'{}','created_at':'x','updated_at':'x'})
            self.assertEqual(self.db.get('project',self.project['id'])['revision'],1)


class SessionIntegrationTests(DatabaseCase):
    verification_phase='모듈 연결 확인'

    def test_cached_terminal_insert_preserves_hash_and_lineage(self):
        s=IntegrationService(self.service)
        plan=s.create_plan(basic_plan(self.case['id']))
        first=s.run(plan['id'])
        with patch('plantdesign.service.calculate',side_effect=AssertionError('cache invoked calculator')):
            second=s.run(plan['id'])
        old={r['step_id']:r for r in first['workflow']['runs']}
        for row in second['workflow']['runs']:
            self.assertEqual(row['status'],'succeeded')
            self.assertIsNotNone(row['finished_at'])
            self.assertEqual(row['provenance']['result_hash'],old[row['step_id']]['provenance']['result_hash'])
            self.assertEqual(row['provenance']['reused_from_run_id'],old[row['step_id']]['id'])
            self.assertNotEqual(row['id'],old[row['step_id']]['id'])

    def test_interrupted_step_retains_committed_prior_steps(self):
        s=IntegrationService(self.service)
        plan=s.create_plan(basic_plan(self.case['id']))
        original=self.service.calculate
        calls=[]
        def interrupted(*args,**kwargs):
            calls.append(1)
            if len(calls)==2: raise RuntimeError('interrupt second step')
            return original(*args,**kwargs)
        with patch.object(self.service,'calculate',side_effect=interrupted), self.assertRaises(RuntimeError):
            s.run(plan['id'])
        failed=self.db.list('plan_run',{'plan_id':plan['id']})[0]
        self.assertEqual(failed['status'],'failed')
        completed=self.db.list('calculation_run',{'workflow_id':failed['workflow_id']})
        self.assertEqual(len(completed),1)
        self.assertEqual(completed[0]['status'],'succeeded')
        resumed=s.run(plan['id'])
        self.assertEqual(resumed['status'],'succeeded')
        self.assertEqual(resumed['summary']['reused_count'],1)
