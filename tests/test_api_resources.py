import hashlib
import io
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile
from concurrent.futures import ThreadPoolExecutor

from plantdesign.registry import METHODS, calculate
from .support import DatabaseCase, ROOT
from .test_e2e import running_server


class APICase(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.server=self.enterContext(running_server(self.service))
        self.base=f'http://127.0.0.1:{self.server.server_port}'

    def request(self,path,data=None):
        request=Request(self.base+path,json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json'})
        try:
            response=urlopen(request,timeout=60)
        except HTTPError as error:
            response=error
        with response:
            raw=response.read()
            return response.status,response.headers,raw

    def json(self,path,data=None,status=200):
        actual,_,raw=self.request(path,data)
        self.assertEqual(actual,status,raw[:1500])
        return json.loads(raw)

    def imported(self):
        return self.json('/api/design/import',self.json('/api/examples/integrated'),201)


class APIInputTests(APICase):
    verification_phase='입력 검사'

    def test_quick_case_rejects_unknown_fields_without_creating_data(self):
        before=len(self.db.list('project'))
        self.json('/api/workspaces/quick',{'case_id':'foreign'},status=422)
        self.assertEqual(len(self.db.list('project')),before)

    def test_invalid_case_name_does_not_leave_orphan_project(self):
        before=len(self.db.list('project'))
        self.json('/api/workspaces',{'name':'new','case_name':' '},status=422)
        self.assertEqual(len(self.db.list('project')),before)

    def test_unknown_assets_and_traversal_are_not_served(self):
        for path in ('/ui/schema.sql','/ui/../schema.sql','/ui/%2e%2e/schema.sql','/api/samples/unknown','/api/examples/unknown'):
            self.assertEqual(self.request(path)[0],404,path)

    def test_package_get_does_not_create_package(self):
        imported=self.imported()
        run=self.json('/api/plans/'+imported['plan_id']+'/run',{},201)
        self.assertEqual(self.request('/api/plan-runs/'+run['id']+'/package-download')[0],404)
        self.assertEqual(self.db.list('design_package'),[])

    def test_tampered_package_is_rejected_before_download(self):
        imported=self.imported();run=self.json('/api/plans/'+imported['plan_id']+'/run',{},201)
        package=self.json('/api/plan-runs/'+run['id']+'/package',{'output_root':str(self.directory/'packages')},201)
        Path(package['files']['overview']).write_text('tampered',encoding='utf-8')
        for suffix in ('/package-download','/package-files/index.html'):
            self.assertEqual(self.request('/api/plan-runs/'+run['id']+suffix)[0],409)

    def test_bad_module_input_returns_displayable_failed_record(self):
        sample=self.json('/api/samples/pump.size')
        sample['pump_efficiency']=0
        run=self.json('/api/calculations',{'method':'pump.size','inputs':sample},422)
        self.assertEqual(run['status'],'failed')
        self.assertTrue(run['error'])
        self.assertEqual(self.request('/api/runs/'+run['id']+'/report')[0],200)


class APIRegressionTests(APICase):
    verification_phase='기존 기능 재확인'

    def test_json_discovery_replaces_frontend_and_old_routes_are_removed(self):
        status,headers,raw=self.request('/')
        self.assertEqual(status,200);self.assertIn('application/json',headers['Content-Type'])
        self.assertEqual(json.loads(raw)['interface'],'api')
        self.assertIn('no-store',headers['Cache-Control'])
        self.assertEqual(self.json('/health')['service'],'plantdesign')
        for path in ('/ui','/ui/index.html','/ui/app.js','/ui/app.css','/api/ui/quick-case','/api/ui/project','/api/ui/samples/pump.size','/api/ui/examples/integrated'):
            self.assertEqual(self.request(path)[0],404,path)
        catalog=self.json('/api/catalog')
        self.assertEqual(catalog['method_count'],len(METHODS))
        self.assertEqual(len(catalog['modules']),44)
        self.assertEqual({m['slug'] for m in catalog['methods']},set(METHODS))
        self.assertEqual(self.json('/api/source-coverage')['methods'],len(METHODS))

    def test_all_bundled_samples_are_valid_independent_inputs(self):
        samples=json.loads((ROOT/'plantdesign/api_examples.json').read_text(encoding='utf-8'))['methods']
        self.assertEqual(set(samples),set(METHODS))
        for method,sample in samples.items():
            with self.subTest(method=method):
                self.assertEqual(self.json('/api/samples/'+method),sample)
                self.assertTrue(calculate(method,sample)['values'])

    def test_report_escapes_input_and_offers_print(self):
        sample=self.json('/api/samples/cost.equipment');sample['basis_note']='<script>bad()</script>'
        run=self.json('/api/calculations',{'method':'cost.equipment','inputs':sample},201)
        page=self.request('/api/runs/'+run['id']+'/report')[2].decode('utf-8')
        self.assertNotIn('<script>bad()',page)
        self.assertIn('&lt;script&gt;',page)
        self.assertIn('window.print()',page)


class APIIntegrationTests(APICase):
    verification_phase='모듈 연결 확인'

    def test_quick_case_is_reused_and_calculation_is_queryable(self):
        first=self.json('/api/workspaces/quick',{},201)
        again=self.json('/api/workspaces/quick',{})
        self.assertEqual(first['case']['id'],again['case']['id'])
        sample=self.json('/api/samples/pump.size')
        run=self.json('/api/calculations',{'method':'pump.size','inputs':sample,'case_id':first['case']['id']},201)
        rows=self.json('/api/runs?case_id='+first['case']['id'])['items']
        self.assertEqual([row['id'] for row in rows],[run['id']])

    def test_concurrent_requests_share_one_quick_case(self):
        def call(_):
            status,_,raw=self.request('/api/workspaces/quick',{})
            self.assertIn(status,(200,201))
            return json.loads(raw)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(call,range(4)))
        self.assertEqual(len({row['project']['id'] for row in results}),1)
        self.assertEqual(len({row['case']['id'] for row in results}),1)

    def test_project_and_case_creation_are_connected(self):
        result=self.json('/api/workspaces',{'name':'UI project','case_name':'UI case'},201)
        self.assertEqual(result['case']['project_id'],result['project']['id'])

    def test_api_plan_preview_reuse_and_history_scoping(self):
        imported=self.imported();path='/api/plans/'+imported['plan_id']
        self.assertEqual(len(self.json(path+'/preview',{})['execution_order']),14)
        self.json(path+'/run',{},201)
        reused=self.json(path+'/run',{},201)
        self.assertEqual(reused['summary']['reused_count'],14)
        changed=self.json(path+'/run',{'parameters':{'head_margin':.2}},201)
        self.assertEqual(changed['summary']['computed_count'],11)
        history=self.json('/api/plan-runs?case_id='+imported['case_id'])['items']
        self.assertEqual(len(history),3)
        self.assertTrue(all(row['case_id']==imported['case_id'] for row in history))
        self.assertEqual(self.json('/api/plan-runs?case_id='+self.case['id'])['items'],[])

    def test_scenarios_comparison_and_partial_errors_are_retained(self):
        imported=self.imported();path='/api/plans/'+imported['plan_id']
        batch=self.json(path+'/scenarios',{'scenarios':[{'name':'valid','parameters':{'head_margin':.2}},{'name':'invalid','parameters':{'flow':0}}]},422)
        self.assertEqual(batch['status'],'partial')
        self.assertEqual([row['status'] for row in batch['results']['scenarios']],['succeeded','invalid'])
        comparison=batch['results']['comparison']
        pump=next(row for row in comparison['metrics'] if row['metric']=='pump_power')
        self.assertGreater(pump['values'][1]['delta'],0)


class APIEndToEndTests(APICase):
    verification_phase='전체 계산 실행'

    def test_report_package_zip_and_relative_links(self):
        imported=self.imported();run=self.json('/api/plans/'+imported['plan_id']+'/run',{},201)
        path='/api/plan-runs/'+run['id']
        package=self.json(path+'/package',{'output_root':str(self.directory/'packages')},201)
        status,headers,raw=self.request(path+'/package-download')
        self.assertEqual(status,200)
        self.assertIn('application/zip',headers['Content-Type'])
        self.assertIn('attachment',headers['Content-Disposition'])
        with ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(set(archive.namelist()),{'index.html','calculations.html','definition.json','inputs.json','results.json','manifest.json'})
            manifest=json.loads(archive.read('manifest.json'))
            for name,digest in manifest['sha256'].items():
                self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(),digest)
        for name in ('index.html','calculations.html','manifest.json','results.json'):
            self.assertEqual(self.request(path+'/package-files/'+name)[0],200)
        self.assertEqual(self.request(path+'/package-files/schema.sql')[0],405)
        self.assertEqual(self.json(path+'/package',{},201)['id'],package['id'])
