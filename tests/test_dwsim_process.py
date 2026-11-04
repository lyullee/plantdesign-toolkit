import copy
import hashlib
import json
from pathlib import Path
import time
from unittest.mock import patch

from plantdesign.dwsim import validate_snapshot,validate_job
from plantdesign.dwsim_process import process_preset,validate_topology,enrich_process,CONNECTIONS
from plantdesign.dwsim_workbench import DwsimWorkbench,quantities
from plantdesign.errors import DesignError
from plantdesign.integration import IntegrationService
from plantdesign.units import to_si
from .support import DatabaseCase,ROOT
from .test_api_resources import APICase

FIXTURE=json.loads((ROOT/'tests/fixtures/dwsim_process.json').read_text(encoding='utf-8'))


def patch_process(test):
    target=test.directory/'process.dwxml';target.write_text('contract fixture',encoding='utf-8')
    def job(preset,controls):return {'model_path':str(target),'inputs':[],'outputs':preset['outputs'],'capture_topology':True}
    def engine(action,job):
        data=copy.deepcopy(FIXTURE);data['model']['sha256']=hashlib.sha256(target.read_bytes()).hexdigest();return data
    test.enterContext(patch('plantdesign.dwsim_workbench.make_job',side_effect=job))
    return test.enterContext(patch('plantdesign.dwsim_workbench.worker_call',side_effect=engine))


class ProcessCase(DatabaseCase):
    def setUp(self):
        super().setUp();self.preset=process_preset()
        self.integration=IntegrationService(self.service);self.manager=DwsimWorkbench(self.service,self.integration)
        self.engine=patch_process(self)

    def run_process(self,**kwargs):
        study=self.manager.submit({'case_id':self.case['id'],'preset_id':'integrated_process',**kwargs},start=False)
        self.manager.execute(study['id']);return self.db.get('dwsim_study',study['id'])


class ProcessInputTests(ProcessCase):
    verification_phase='입력 검사'

    def test_missing_units_and_incompatible_process_conditions(self):
        for value in (70000,{'value':70,'unit':'m'},{'value':0,'unit':'kPa'}):
            with self.assertRaises(DesignError):quantities(self.preset,{'flash_pressure':value})
        self.engine.assert_not_called()

    def test_disconnected_flow_and_wrong_heat_exchanger_ports_rejected(self):
        graph=copy.deepcopy(FIXTURE['flowsheet']);graph['edges'].pop()
        with self.assertRaises(DesignError):validate_topology(graph,solved=True)
        graph=copy.deepcopy(FIXTURE['flowsheet'])
        edge=next(e for e in graph['edges'] if e['from']=='PUMP-OUT' and e['to']=='E-101');edge['to_port']=0
        with self.assertRaises(DesignError):validate_topology(graph,solved=True)

    def test_malformed_or_duplicate_graph_cannot_enter_snapshot_db(self):
        for mutate in (lambda d:d['flowsheet']['nodes'][0].update(calculated='true'),
                       lambda d:d['flowsheet']['nodes'][1].update(id=d['flowsheet']['nodes'][0]['id']),
                       lambda d:d['flowsheet']['edges'][0].update(to='missing')):
            data=copy.deepcopy(FIXTURE);mutate(data)
            with self.assertRaises(DesignError):validate_snapshot(data)

    def test_capture_flag_must_be_boolean(self):
        file=self.directory/'job.dwxml';file.write_text('contract')
        with self.assertRaises(DesignError):validate_job({'model_path':str(file),'outputs':[{'key':'x','tag':'FEED','property':'PROP_MS_2'}],'capture_topology':'true'})


class ProcessFormulaTests(ProcessCase):
    verification_phase='계산식 확인'

    def test_global_mass_and_component_balances_have_independent_references(self):
        data=enrich_process(FIXTURE,self.preset);v=data['values']
        m=lambda p:v[p+'_mass']['value']
        self.close(v['mass_balance_residual']['value'],m('feed')-m('gas')-m('liquid')-m('bottoms'))
        expected=m('feed')*v['feed_methanol_mass_fraction']['value']-sum(m(p)*v[p+'_methanol_mass_fraction']['value'] for p in ('gas','liquid','bottoms'))
        self.close(v['methanol_balance_residual']['value'],expected)
        self.assertEqual(len(data['configuration']['process_audit']['checks']),17)
        self.assertTrue(data['configuration']['process_audit']['passed'])

    def test_hot_water_and_mechanical_work_are_in_global_heat_boundary(self):
        data=enrich_process(FIXTURE,self.preset);v=data['values']
        power=lambda p:to_si(v[p+'_mass'],'mass_flow')*to_si(v[p+'_enthalpy'],'specific_energy')
        expected=power('feed')+power('hot_in')+to_si(v['shaft_power'],'power')+v['reboiler_duty']['value']-v['condenser_duty']['value']-power('hot_out')-power('gas')-power('liquid')-power('bottoms')
        self.close(v['energy_balance_residual']['value'],expected,abs_tol=1e-8)
        self.assertGreater(abs(power('hot_in')-power('hot_out')),100000)


class ProcessExtremeTests(ProcessCase):
    verification_phase='극단적인 값 확인'

    def test_nonfinite_coordinates_and_overflow_heat_rejected(self):
        data=copy.deepcopy(FIXTURE);data['flowsheet']['nodes'][0]['x']=float('nan')
        with self.assertRaises(DesignError):validate_snapshot(data)
        data=copy.deepcopy(FIXTURE);data['values']['shaft_power']={'value':1e308,'unit':'MW'}
        with self.assertRaises(DesignError):enrich_process(data,self.preset)

    def test_native_solved_flag_cannot_hide_mass_or_heat_imbalance(self):
        for key,delta in [('liquid_mass',.1),('hot_out_enthalpy',100)]:
            data=copy.deepcopy(FIXTURE);data['values'][key]['value']+=delta
            with self.assertRaises(DesignError) as caught:enrich_process(data,self.preset)
            self.assertEqual(caught.exception.code,'process_balance_failed')


class ProcessIntegrationTests(ProcessCase):
    verification_phase='모듈 연결 확인'

    def test_all_units_and_streams_are_same_native_graph(self):
        graph=validate_topology(FIXTURE['flowsheet'],solved=True)
        self.assertEqual({(e['from'],e['to']) for e in graph['edges']},set(CONNECTIONS))
        ids={n['id']:n['object_id'] for n in graph['nodes']}
        self.assertEqual(len(set(ids.values())),18)
        study=self.run_process();self.assertEqual(study['status'],'succeeded')
        item=study['results']['items'][0];ref=self.service.get_resource('reference-data',item['reference_id'])
        self.assertEqual(ref['data']['flowsheet'],graph)
        plan=self.manager.plan(study['id'],0)
        self.assertEqual(self.integration.run(plan['id'],{})['status'],'succeeded')
        self.assertEqual(self.integration.run(plan['id'],{})['summary']['reused_count'],1)

    def test_uncalculated_intermediate_unit_blocks_handoff(self):
        previous=self.engine.side_effect
        def engine(action,job):
            data=previous(action,job);next(n for n in data['flowsheet']['nodes'] if n['id']=='E-101')['calculated']=False;return data
        self.engine.side_effect=engine
        study=self.run_process();self.assertEqual(study['status'],'failed');self.assertEqual(self.db.list('reference_data'),[])

    def test_failed_scenario_and_valid_process_results_remain_distinct(self):
        study=self.run_process(scenarios=[{'name':'bad','controls':{'heat_area':{'value':0,'unit':'m2'}}},{'name':'good','controls':{}}])
        self.assertEqual([i['status'] for i in study['results']['items']],['succeeded','invalid','succeeded'])
        self.assertTrue(study['results']['comparison'])


class ProcessRegressionTests(ProcessCase):
    verification_phase='기존 기능 재확인'

    def test_process_reference_keeps_topology_and_version_after_input_edits(self):
        study=self.run_process();self.preset['controls'][0]['default']['value']=2
        saved=self.db.get('dwsim_study',study['id'])
        self.assertEqual(saved['definition'],study['definition'])
        self.assertEqual(saved['results']['items'][0]['snapshot']['flowsheet'],FIXTURE['flowsheet'])

    def test_report_contains_ports_stream_states_and_balance_audit(self):
        study=self.run_process();report=self.manager.report(study['id'])
        for text in ('18개 객체','17개 연결','전체 스트림 상태','성분·전체·장치별 수지','HOT-OUT','V-102'):
            self.assertIn(text,report)


class ProcessEndToEndTests(APICase):
    verification_phase='전체 계산 실행'

    def test_http_complete_process_and_flow_ui_asset(self):
        patch_process(self)
        self.assertEqual(self.request('/ui/process.js')[0],404)
        preset=next(p for p in self.json('/api/dwsim/presets')['items'] if p['id']=='integrated_process')
        self.assertEqual(preset['topology']['mode'],'saved_model')
        study=self.json('/api/dwsim/studies',{'case_id':self.case['id'],'preset_id':'integrated_process','scenarios':[{'name':'variant','controls':{}}]},202)
        for _ in range(300):
            result=self.json('/api/dwsim/studies/'+study['id'])
            if result['status'] not in ('queued','running'):break
            time.sleep(.01)
        self.assertEqual(result['status'],'succeeded',result)
        self.assertEqual(len(result['results']['items'][1]['snapshot']['flowsheet']['edges']),17)
        self.assertEqual(self.request('/api/dwsim/studies/'+study['id']+'/report')[0],200)
