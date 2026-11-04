import copy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from plantdesign.dwsim import (mapped_inputs, save_snapshot, validate_job, validate_snapshot, worker_call)
from plantdesign.dwsim_worker import simulate
from plantdesign.errors import DesignError
from plantdesign.integration import IntegrationService
from .support import DatabaseCase, ROOT
from .test_api_resources import APICase


def example():
    return json.loads((ROOT/'plantdesign/dwsim_example.json').read_text(encoding='utf-8'))


class DwsimInputTests(DatabaseCase):
    verification_phase = '입력 검사'

    def test_failed_and_nonfinite_snapshots_rejected_without_writes(self):
        for mutate in (lambda d:d.update(status='failed'), lambda d:d['values']['mass_flow'].update(value=float('nan')),
                       lambda d:d['values']['mass_flow'].pop('unit'), lambda d:d.update(unexpected=True)):
            data=example()['snapshot'];mutate(data)
            with self.assertRaises(DesignError):save_snapshot(self.service,data,self.case['id'])
        self.assertEqual(self.db.list('reference_data'),[])

    def test_duplicate_job_outputs_and_unknown_input_rejected(self):
        model=self.directory/'model.dwxml';model.write_text('fixture')
        job=example()['job'];job['model_path']=str(model)
        job['outputs'].append(copy.deepcopy(job['outputs'][0]))
        with self.assertRaises(DesignError):validate_job(job)
        job['outputs'].pop();job['surprise']=True
        with self.assertRaises(DesignError):validate_job(job)

    def test_cross_case_handoff_and_overlapping_inputs_rejected(self):
        ref=save_snapshot(self.service,example()['snapshot'],self.case['id'])
        other=self.service.create_resource('cases',{'project_id':self.project['id'],'name':'other'})
        for case,inputs in ((other['id'],{}),(self.case['id'],{'mass_flow':1})):
            with self.assertRaises(DesignError):
                mapped_inputs(self.service,ref['id'],'thermal.duty',inputs,{'mass_flow':'mass_flow'},case)

    def test_modified_snapshot_hash_rejected(self):
        ref=save_snapshot(self.service,example()['snapshot'],self.case['id'])
        self.service.update_resource('reference-data',ref['id'],{'revision':ref['revision'],'data':{**ref['data'],'status':'failed'}})
        with self.assertRaises(DesignError):mapped_inputs(self.service,ref['id'],'thermal.duty',{}, {'mass_flow':'mass_flow'},self.case['id'])


class DwsimFormulaTests(DatabaseCase):
    verification_phase = '계산식 확인'

    def test_quantity_units_and_provenance_reach_existing_calculator(self):
        data=example();ref=save_snapshot(self.service,data['snapshot'],self.case['id'])
        inputs=mapped_inputs(self.service,ref['id'],case_id=self.case['id'],**data['mapping'])
        run=self.service.calculate('thermal.duty',inputs,self.case['id'])
        self.assertEqual(run['status'],'succeeded')
        self.close(run['result']['values']['total_heat_duty'],420000,label='5 kg/s * 4200 J/(kg K) * 20 K')
        self.assertIn(ref['id'],json.dumps(run))
        self.assertEqual(ref['provenance']['engine']['mode'],'illustrative')


class DwsimExtremeTests(DatabaseCase):
    verification_phase = '극단적인 값 확인'

    def test_timeout_terminates_worker_and_returns_clear_error(self):
        import subprocess
        with patch('plantdesign.dwsim.installation',return_value={'engine_found':True,'python':'python'}), \
             patch('plantdesign.dwsim.subprocess.run',side_effect=subprocess.TimeoutExpired('python',1)):
            with self.assertRaises(DesignError) as caught:worker_call('probe',timeout=1)
        self.assertEqual(caught.exception.code,'dwsim_timeout')

    def test_snapshot_output_limit(self):
        data=example()['snapshot'];data['values']={f'v{i}':{'value':i,'unit':'1'} for i in range(101)}
        with self.assertRaises(DesignError):validate_snapshot(data)


class DwsimIntegrationTests(DatabaseCase):
    verification_phase = '모듈 연결 확인'

    def test_dwsim_reference_can_feed_integrated_plan_and_reuse(self):
        data=example();ref=save_snapshot(self.service,data['snapshot'],self.case['id'])
        inputs=mapped_inputs(self.service,ref['id'],case_id=self.case['id'],**data['mapping'])
        integration=IntegrationService(self.service)
        imported=integration.import_blueprint({'case_id':self.case['id'],'plan':{'name':'DWSIM handoff',
            'steps':[{'id':'duty','method':'thermal.duty','inputs':inputs}],
            'outputs':{'duty':{'$ref':'duty#/values/total_heat_duty'}}}})
        first=integration.run(imported['plan_id'],{});second=integration.run(imported['plan_id'],{})
        self.assertEqual(first['status'],'succeeded')
        self.assertEqual(second['summary']['reused_count'],1)


class DwsimRegressionTests(DatabaseCase):
    verification_phase = '기존 기능 재확인'

    def fake(self, solved=True, errors=(), value=5, accepted=True):
        obj=SimpleNamespace(GraphicObject=SimpleNamespace(Tag='FEED'),Calculated=True,ErrorMessage='',
            GetPropertyUnit=lambda prop,su:'kg/s',GetPropertyValue=lambda prop,su:value,
            SetPropertyValue=lambda prop,val,su:accepted)
        flow=SimpleNamespace(SimulationObjects=SimpleNamespace(Values=[obj]),Solved=solved)
        return SimpleNamespace(LoadFlowsheet=lambda path:flow,CalculateFlowsheet4=lambda flow:errors,GetVersion=lambda:'fake-contract-test')

    def test_worker_contract_not_engine_accuracy(self):
        model=self.directory/'test.dwxml';model.write_text('contract fixture')
        job={'model_path':str(model),'inputs':[{'tag':'FEED','property':'PROP_MS_2','value':5,'unit':'kg/s'}],
             'outputs':[{'key':'mass_flow','tag':'FEED','property':'PROP_MS_2'}]}
        snapshot=simulate(self.fake(),job)
        self.assertEqual(snapshot['values']['mass_flow'],{'value':5,'unit':'kg/s'})
        self.assertEqual(model.read_text(),'contract fixture')
        for engine in (self.fake(solved=False),self.fake(errors=['failed']),self.fake(value=float('inf')),self.fake(accepted=False)):
            with self.assertRaises(DesignError):simulate(engine,job)
        job['inputs'][0]['unit']='kg/h'
        with self.assertRaises(DesignError):simulate(self.fake(),job)


class DwsimEndToEndTests(APICase):
    verification_phase = '전체 계산 실행'

    def test_http_snapshot_to_calculation_and_report(self):
        data=self.json('/api/dwsim/example')
        saved=self.json('/api/dwsim/import',{'case_id':self.case['id'],'snapshot':data['snapshot']},201)
        run=self.json('/api/dwsim/calculate',{'case_id':self.case['id'],'reference_id':saved['reference']['id'],**data['mapping']},201)
        self.close(run['result']['values']['total_heat_duty'],420000)
        self.assertEqual(self.request('/api/runs/'+run['id']+'/report')[0],200)
        self.assertIn('engine_found',self.json('/api/dwsim/status'))
        imported=self.json('/api/dwsim/plan',{'case_id':self.case['id'],'reference_id':saved['reference']['id'],**data['mapping']},201)
        integrated=self.json('/api/plans/'+imported['plan_id']+'/run',{},201)
        self.assertEqual(integrated['summary']['computed_count'],2)
