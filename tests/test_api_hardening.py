"""Boundary, concurrency, and process-lifetime verification after removing the UI."""
import copy
import io
import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from plantdesign.api import Application, MAX_REQUEST_BYTES
from plantdesign.errors import DesignError
from plantdesign import sdk
from .support import DatabaseCase, ROOT
from .test_api_resources import APICase


class HTTPBoundaryTests(DatabaseCase):
    verification_phase = '입력 검사'

    def test_invalid_bodies_rejected_before_any_workspace_write(self):
        application=Application(self.service)
        bodies=[(b'{"a":1,"a":2}', 'application/json',400),
                (b'{"a":NaN}', 'application/json',400),
                (b'{"a":1e9999}', 'application/json',400),
                (b'\xff', 'application/json',400),
                (b'{', 'application/json',400),
                (b'{}', 'text/plain',415),
                (b'[]', 'application/json',422)]
        before=self.db.list('project')
        for body,content_type,expected in bodies:
            environ={'REQUEST_METHOD':'POST','PATH_INFO':'/api/workspaces/quick',
                     'CONTENT_TYPE':content_type,'CONTENT_LENGTH':str(len(body)), 'wsgi.input':io.BytesIO(body)}
            status=[]
            result=b''.join(application(environ,lambda value,headers:status.append(value)))
            self.assertEqual(int(status[0].split()[0]),expected,result)
            self.assertIn('error',json.loads(result))
        self.assertEqual(self.db.list('project'),before)

    def test_truncated_valid_json_is_not_accepted_as_a_complete_request(self):
        environ={'CONTENT_TYPE':'application/json','CONTENT_LENGTH':'20','wsgi.input':io.BytesIO(b'{}')}
        with self.assertRaises(DesignError) as error:Application.body(environ)
        self.assertEqual(error.exception.status,400)


class HTTPBoundaryExtremeTests(DatabaseCase):
    verification_phase = '극단적인 값 확인'

    def test_body_size_bounds_and_deep_json(self):
        class NoRead:
            def read(self,*args): raise AssertionError('oversized body must not be read')
        for length,status in [('0',400),('-1',400),(str(MAX_REQUEST_BYTES+1),413),('abc',400)]:
            with self.assertRaises(DesignError) as error:
                Application.body({'CONTENT_TYPE':'application/json','CONTENT_LENGTH':length,'wsgi.input':NoRead()})
            self.assertEqual(error.exception.status,status)
        body=b'['*5000+b'0'+b']'*5000
        with self.assertRaises(DesignError) as error:
            Application.body({'CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(body)),'wsgi.input':io.BytesIO(body)})
        self.assertEqual(error.exception.status,400)
        self.assertEqual(Application.body({'CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(MAX_REQUEST_BYTES),
                                          'wsgi.input':io.BytesIO(b'{}'+b' '*(MAX_REQUEST_BYTES-2))}),{})


class HTTPConcurrentTests(APICase):
    verification_phase = '모듈 연결 확인'

    def test_parallel_success_and_failure_keep_inputs_cases_and_results_separate(self):
        second=self.service.create_resource('cases',dict(project_id=self.project['id'],name='second'))
        cases=[self.case['id'],second['id']]
        template=sdk.example('pump.size')
        def call(index):
            inputs=copy.deepcopy(template);inputs['volume_flow']=(index+1)*.001
            invalid=index%5==0
            if invalid:inputs['pump_efficiency']=0
            run=self.json('/api/calculations',dict(method='pump.size',inputs=inputs,case_id=cases[index%2]),422 if invalid else 201)
            self.assertEqual(run['case_id'],cases[index%2]);self.assertEqual(run['inputs'],inputs)
            self.assertEqual(run['status'],'failed' if invalid else 'succeeded')
            if not invalid:
                expected=sdk.calculate('pump.size',inputs)['values']['electric_power']
                self.close(run['result']['values']['electric_power'],expected)
            return run['id']
        with ThreadPoolExecutor(max_workers=8) as pool:ids=list(pool.map(call,range(24)))
        self.assertEqual(len(set(ids)),24)
        for case in cases:
            self.assertEqual(len(self.json('/api/runs?case_id='+case)['items']),12)
        with self.db.connection() as con:
            self.assertEqual(con.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(con.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.evidence.append(dict(concurrent_requests=24,workers=8,unique_runs=24,integrity='ok'))

    def test_racing_revision_updates_have_one_winner(self):
        gate=threading.Barrier(2)
        def update(name):
            gate.wait(5)
            request=Request(self.base+'/api/projects/'+self.project['id'],
                            json.dumps(dict(name=name,revision=self.project['revision'])).encode(),
                            headers={'Content-Type':'application/json'},method='PATCH')
            try:response=urlopen(request,timeout=30)
            except HTTPError as error:response=error
            with response:return response.status,json.load(response)
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(update,('first','second')))
        self.assertEqual(sorted(status for status,_ in results),[200,409])
        winner=next(data for status,data in results if status==200)
        saved=self.json('/api/projects/'+self.project['id'])
        self.assertEqual(saved['name'],winner['name']);self.assertEqual(saved['revision'],2)


class ProcessPersistenceTests(DatabaseCase):
    verification_phase = '전체 계산 실행'

    def test_fresh_process_preserves_inputs_results_and_reuses_plan(self):
        from plantdesign.integration import IntegrationService
        integration=IntegrationService(self.service)
        imported=integration.import_blueprint(json.loads((ROOT/'examples/integrated_project.json').read_text(encoding='utf-8')))
        first=integration.run(imported['plan_id'],{})
        script='''
import json,sys
from plantdesign import sdk
from plantdesign.integration import IntegrationService
service=sdk.open_service(sys.argv[1])
saved=service.get_resource('plan-runs',sys.argv[2])
repeated=IntegrationService(service).run(sys.argv[3],{})
print(json.dumps(dict(saved=saved,repeated=repeated)))
'''
        completed=subprocess.run([sys.executable,'-c',script,str(self.db.path),first['id'],imported['plan_id']],
                                 cwd=ROOT,capture_output=True,encoding='utf-8',timeout=40)
        self.assertEqual(completed.returncode,0,completed.stderr)
        result=json.loads(completed.stdout)
        self.assertEqual(result['saved'],first)
        self.assertEqual(result['repeated']['status'],'succeeded')
        self.assertEqual(result['repeated']['summary']['reused_count'],14)
        self.evidence.append(dict(new_process=True,old_run_preserved=True,reused_steps=14))


class EconomicEnvironmentalInvariantTests(DatabaseCase):
    verification_phase = '계산식 확인'

    def test_carbon_price_changes_cost_and_npv_but_not_physical_emissions(self):
        data=sdk.example('assessment.process');basis=data['basis']
        basis['tax_rate']=0;basis['discount_rate']=0
        basis['carbon_price_per_tonne']={'value':0,'unit':basis['currency']+'/tCO2e'}
        original=sdk.calculate('assessment.process',data)['values']
        basis['carbon_price_per_tonne']['value']=100
        changed=sdk.calculate('assessment.process',data)['values']
        delta=original['annual_CO2e']/1000*100
        self.close(changed['annual_CO2e'],original['annual_CO2e'])
        self.close(changed['annual_operating_cost']-original['annual_operating_cost'],delta)
        self.close(changed['npv']-original['npv'],-delta*basis['project_years'])

    def test_annual_inventory_scales_with_hours_and_is_invariant_to_units(self):
        from plantdesign.units import to_si
        data=sdk.example('assessment.process');data['basis']['additional_emission_activities']=[]
        data['basis']['annual_operating_hours']=4000
        first=sdk.calculate('assessment.process',data)['values']
        data['basis']['annual_operating_hours']=8000
        doubled=sdk.calculate('assessment.process',data)['values']
        for key in ('annual_CO2e','annual_product_mass','annual_waste_mass','annual_water_withdrawal','annual_revenue'):
            self.close(doubled[key],first[key]*2,label=key)
        for key in ('reboiler_duty','condenser_duty','hot_water_duty','electric_power'):
            data['process_metrics'][key]={'value':to_si(data['process_metrics'][key],'power')/1000,'unit':'kW'}
        converted=sdk.calculate('assessment.process',data)['values']
        for key in ('annual_CO2e','annual_operating_cost','npv','annual_water_withdrawal'):
            self.close(converted[key],doubled[key],label='units/'+key)
