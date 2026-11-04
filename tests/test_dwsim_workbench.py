import copy
import hashlib
import json
from pathlib import Path
import time
from unittest.mock import patch

from plantdesign.database import encode
from plantdesign.dwsim_workbench import DwsimWorkbench,compare,enrich,presets,quantities
from plantdesign.errors import DesignError,Conflict
from plantdesign.integration import IntegrationService
from .support import DatabaseCase,ROOT
from .test_api_resources import APICase

FIXTURES=json.loads((ROOT/'tests/fixtures/dwsim_presets.json').read_text(encoding='utf-8'))


def patch_engine(test):
    def job(preset,controls):
        target=test.directory/(preset['id']+'.dwxml');target.write_text(preset['id'],encoding='utf-8')
        return {'model_path':str(target),'inputs':[],'outputs':preset['outputs']}
    def calculate(action,job):
        kind=Path(job['model_path']).stem;data=copy.deepcopy(FIXTURES[kind])
        data['model']['sha256']=hashlib.sha256(kind.encode()).hexdigest()
        return data
    test.enterContext(patch('plantdesign.dwsim_workbench.make_job',side_effect=job))
    return test.enterContext(patch('plantdesign.dwsim_workbench.worker_call',side_effect=calculate))


class WorkbenchCase(DatabaseCase):
    def setUp(self):
        super().setUp();self.integration=IntegrationService(self.service);self.manager=DwsimWorkbench(self.service,self.integration)
        self.engine=patch_engine(self)

    def study(self,kind='pump',**kwargs):
        result=self.manager.submit({'case_id':self.case['id'],'preset_id':kind,**kwargs},start=False)
        self.manager.execute(result['id']);return self.db.get('dwsim_study',result['id'])


class WorkbenchInputTests(WorkbenchCase):
    verification_phase='입력 검사'

    def test_missing_units_wrong_dimensions_and_unknown_controls_rejected(self):
        for controls in ({'feed_mass':10},{'feed_mass':{'value':10,'unit':'m'}},{'unknown':{'value':1,'unit':'1'}},
                         {'feed_mass':{'value':0,'unit':'kg/s'}}):
            with self.assertRaises(DesignError):self.manager.submit({'case_id':self.case['id'],'preset_id':'pump','controls':controls},start=False)
        self.assertEqual(self.db.list('dwsim_study'),[]);self.engine.assert_not_called()

    def test_scenario_limits_names_and_unknown_preset(self):
        for options in ({'scenarios':[{'name':'a','controls':{}}]*7},{'scenarios':[{'name':'기준','controls':{}}]},
                        {'scenarios':[{'name':'a','controls':{},'unexpected':True}]},{'preset_id':'unknown'}):
            with self.assertRaises(DesignError):self.manager.submit({'case_id':self.case['id'],'preset_id':'pump',**options},start=False)

    def test_invalid_scenario_is_recorded_and_valid_branches_continue(self):
        study=self.study(scenarios=[{'name':'bad','controls':{'feed_mass':{'value':0,'unit':'kg/s'}}},
                                    {'name':'valid','controls':{}}])
        self.assertEqual(study['status'],'partial')
        self.assertEqual([x['status'] for x in study['results']['items']],['succeeded','invalid','succeeded'])
        self.assertEqual(self.engine.call_count,2)


class WorkbenchFormulaTests(WorkbenchCase):
    verification_phase='계산식 확인'

    def test_pressure_and_temperature_units_normalize(self):
        preset=presets()[0]
        normalized=quantities(preset,{'pressure_rise':{'value':3,'unit':'bar'},'efficiency':{'value':.75,'unit':'1'}})
        self.close(normalized['pressure_rise']['value'],300000)
        self.close(normalized['efficiency']['value'],75)
        exchanger=next(p for p in presets() if p['id']=='exchanger')
        self.close(quantities(exchanger,{'water_temperature':{'value':30,'unit':'degC'}})['water_temperature']['value'],303.15)

    def test_comparison_converts_units_and_handles_zero_baseline(self):
        rows=compare([{'status':'succeeded','metrics':{'p':{'value':1,'unit':'kW'},'zero':{'value':0,'unit':'W'},'energy_balance_residual':{'value':1,'unit':'W'}}},
                      {'name':'b','status':'succeeded','metrics':{'p':{'value':1500,'unit':'W'},'zero':{'value':100,'unit':'W'},'energy_balance_residual':{'value':2,'unit':'W'}}}])
        self.close(rows[0]['difference'],500);self.close(rows[0]['percent'],50)
        self.assertIsNone(rows[1]['percent'])
        self.close(rows[2]['difference'],1);self.assertIsNone(rows[2]['percent'])

    def test_distillation_duty_signs_and_fraction_are_explicit(self):
        p=next(p for p in presets() if p['id']=='distillation');snap=enrich(FIXTURES['distillation'],p)
        self.close(snap['values']['reboiler_duty']['value'],abs(FIXTURES['distillation']['values']['reboiler_raw']['value'])*1000)
        self.assertTrue(0<snap['values']['methanol_purity']['value']<1)


class WorkbenchExtremeTests(WorkbenchCase):
    verification_phase='극단적인 값 확인'

    def test_overflow_values_and_queue_capacity(self):
        with self.assertRaises(DesignError):quantities(presets()[0],{'pressure_rise':{'value':1e308,'unit':'MPa'}})
        for _ in range(4):self.manager.submit({'case_id':self.case['id'],'preset_id':'pump'},start=False)
        with self.assertRaises(Conflict):self.manager.submit({'case_id':self.case['id'],'preset_id':'pump'},start=False)

    def test_native_failure_keeps_other_results_and_no_false_comparison(self):
        previous=self.engine.side_effect;calls=[]
        def calculate(action,job):
            calls.append(1)
            if len(calls)==1:raise DesignError('native timeout',code='dwsim_timeout')
            return previous(action,job)
        self.engine.side_effect=calculate
        study=self.study(scenarios=[{'name':'after','controls':{}}])
        self.assertEqual(study['status'],'partial');self.assertEqual(study['results']['comparison'],[])
        self.assertEqual(study['results']['items'][0]['error']['code'],'dwsim_timeout')
        self.assertEqual(study['results']['items'][1]['status'],'succeeded')

    def test_comparison_overflow_does_not_crash_job(self):
        data=[{'status':'succeeded','metrics':{'p':{'value':1e308,'unit':'kW'}}},
              {'status':'succeeded','name':'other','metrics':{'p':{'value':1,'unit':'W'}}}]
        self.assertEqual(compare(data)[0]['reason'],'numeric_range_error')


class WorkbenchIntegrationTests(WorkbenchCase):
    verification_phase='모듈 연결 확인'

    def test_four_equipment_handoffs_create_reusable_plans(self):
        for preset in presets():
            study=self.study(preset['id']);self.assertEqual(study['status'],'succeeded',study)
            plan=self.manager.plan(study['id'],0)
            first=self.integration.run(plan['id'],{});second=self.integration.run(plan['id'],{})
            self.assertEqual(first['status'],'succeeded');self.assertEqual(second['summary']['reused_count'],1)
            self.assertIn(study['results']['items'][0]['reference_id'],json.dumps(first))

    def test_changed_native_model_is_rejected_before_saving_reference(self):
        previous=self.engine.side_effect
        def calculate(action,job):
            value=previous(action,job);value['model']['sha256']='0'*64;return value
        self.engine.side_effect=calculate
        study=self.study();self.assertEqual(study['status'],'failed');self.assertEqual(self.db.list('reference_data'),[])

    def test_engine_version_changes_cannot_mix_comparisons(self):
        previous=self.engine.side_effect;count=[]
        def calculate(action,job):
            value=previous(action,job);count.append(1);value['engine']['version']=str(len(count));return value
        self.engine.side_effect=calculate
        study=self.study(scenarios=[{'name':'changed','controls':{}}])
        self.assertEqual(study['status'],'partial');self.assertEqual(study['results']['comparison'],[])


class WorkbenchRegressionTests(WorkbenchCase):
    verification_phase='기존 기능 재확인'

    def test_restart_marks_incomplete_job_and_preserves_completed_results(self):
        done=self.study();pending=self.manager.submit({'case_id':self.case['id'],'preset_id':'pump'},start=False)
        DwsimWorkbench(self.service,self.integration)
        self.assertEqual(self.db.get('dwsim_study',pending['id'])['status'],'interrupted')
        self.assertEqual(self.db.get('dwsim_study',done['id'])['results'],done['results'])

    def test_report_escapes_scenario_and_preserves_case_snapshot(self):
        study=self.study(scenarios=[{'name':'<script>alert(1)</script>','controls':{}}])
        old=self.case['name'];self.service.update_resource('cases',self.case['id'],{'revision':self.case['revision'],'name':'new case'})
        report=self.manager.report(study['id'])
        self.assertIn('&lt;script&gt;',report);self.assertNotIn('<script>alert',report);self.assertIn(old,report)


class WorkbenchEndToEndTests(APICase):
    verification_phase='전체 계산 실행'

    def test_async_http_run_poll_report_history_and_plan(self):
        patch_engine(self)
        catalog=self.json('/api/dwsim/presets');self.assertEqual(len(catalog['items']),5)
        study=self.json('/api/dwsim/studies',{'case_id':self.case['id'],'preset_id':'pump',
                        'scenarios':[{'name':'plus','controls':{}}]},202)
        for _ in range(300):
            result=self.json('/api/dwsim/studies/'+study['id'])
            if result['status'] not in ('queued','running'):break
            time.sleep(.01)
        self.assertEqual(result['status'],'succeeded',result)
        self.assertEqual(self.request('/api/dwsim/studies/'+study['id']+'/report')[0],200)
        history=self.json('/api/dwsim/studies?case_id='+self.case['id']+'&limit=20&offset=0')
        self.assertEqual(len(history['items']),1);self.assertNotIn('results',history['items'][0])
        other=self.service.create_resource('cases',{'project_id':self.project['id'],'name':'other'})
        self.assertEqual(self.json('/api/dwsim/studies?case_id='+other['id'])['items'],[])
        plan=self.json('/api/dwsim/studies/'+study['id']+'/plan',{'index':1},201)
        self.assertEqual(self.json('/api/plans/'+plan['id']+'/run',{},201)['status'],'succeeded')
