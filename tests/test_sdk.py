import copy
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from plantdesign import sdk
from plantdesign.errors import DesignError, NotFound
from .support import VerificationCase, ROOT
from .test_api_resources import APICase


class SDKInputTests(VerificationCase):
    verification_phase = '입력 검사'

    def test_missing_method_module_and_invalid_input_raise(self):
        with self.assertRaises(NotFound): sdk.describe('absent')
        with self.assertRaises(NotFound): sdk.methods('absent')
        with self.assertRaises(DesignError): sdk.calculate('pump.size', {})


class SDKFormulaTests(VerificationCase):
    verification_phase = '계산식 확인'

    def test_public_calculate_hand_computed_unit_conversion(self):
        result = sdk.calculate('units.convert', dict(value=1000, source_unit='kPa', target_unit='Pa'))
        self.close(result['values']['converted_value'], 1000000)


class SDKRegressionTests(VerificationCase):
    verification_phase = '기존 기능 재확인'

    def test_discoverable_input_output_contracts_match_executed_examples(self):
        for method in sdk.methods():
            spec=sdk.describe(method['slug']);result=sdk.calculate(method['slug'],sdk.example(method['slug']))
            self.assertEqual({f['name'] for f in spec['input_contract']},set(method['required_inputs']+method['optional_inputs']))
            self.assertEqual({f['name'] for f in spec['output_contract']},set(result['values']))
        contract=sdk.describe('pump.size');contract['output_contract'].clear()
        self.assertTrue(sdk.describe('pump.size')['output_contract'])

    def test_catalog_contracts_and_examples_are_independent(self):
        from plantdesign.registry import METHODS
        contracts = sdk.catalog()
        self.assertEqual(contracts['method_count'], len(METHODS))
        for method in contracts['methods']:
            inputs = sdk.example(method['slug']); original = copy.deepcopy(inputs)
            self.assertTrue(sdk.calculate(method['slug'], inputs)['values'])
            self.assertEqual(inputs, original)
            self.assertTrue(set(method['required_inputs']).issubset(inputs))
        modified=sdk.example('pump.size');modified.clear()
        self.assertTrue(sdk.example('pump.size'))
        self.assertTrue(all('E02' in m['module_ids'] for m in sdk.methods('E02')))

    def test_cli_discovery_does_not_create_database(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/'must-not-exist.sqlite3'
            result=subprocess.run([sys.executable,'-m','plantdesign','--db',str(path),'describe','pump.size'],cwd=ROOT,capture_output=True,encoding='utf-8')
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)['slug'],'pump.size')
            self.assertFalse(path.exists())


class SDKIntegrationTests(VerificationCase):
    verification_phase = '모듈 연결 확인'

    def test_explicit_persistence_and_plan_reuse(self):
        from plantdesign.integration import IntegrationService
        with TemporaryDirectory() as directory:
            service=sdk.open_service(Path(directory)/'design.sqlite3')
            run=service.calculate('pump.size',sdk.example('pump.size'))
            self.assertEqual(service.get_resource('runs',run['id'])['status'],'succeeded')
            integration=IntegrationService(service)
            blueprint=json.loads((ROOT/'examples/integrated_project.json').read_text(encoding='utf-8'))
            imported=integration.import_blueprint(blueprint)
            first=integration.run(imported['plan_id'],{})
            repeated=integration.run(imported['plan_id'],{})
            self.assertEqual(first['status'],'succeeded')
            self.assertEqual(repeated['summary']['reused_count'],len(first['workflow']['runs']))


class SDKEndToEndTests(APICase):
    verification_phase = '전체 계산 실행'

    def test_all_method_samples_run_over_http_and_are_queryable(self):
        for method in self.json('/api/catalog')['methods']:
            contract=self.json('/api/methods/'+method['slug'])
            self.assertTrue(contract['input_contract'])
            self.assertTrue(contract['output_contract'])
            inputs=self.json('/api/samples/'+method['slug'])
            run=self.json('/api/calculations',dict(method=method['slug'],inputs=inputs),201)
            self.assertEqual(self.json('/api/runs/'+run['id'])['status'],'succeeded')
