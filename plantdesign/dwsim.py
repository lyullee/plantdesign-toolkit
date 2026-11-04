"""Optional, process-isolated DWSIM automation and immutable result handoff."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from .database import digest
from .errors import DesignError
from .inputs import Inputs
from .jsonio import loads
from .registry import get_method

SCHEMA = 'plantdesign.dwsim/1'
ROOT = Path(__file__).resolve().parent.parent
ALIASES = {'': '1', '-': '1', 'kJ/[kg.K]': 'kJ/(kg*K)', 'J/[kg.K]': 'J/(kg*K)',
           'kJ/(kg.K)': 'kJ/(kg*K)', 'J/(kg.K)': 'J/(kg*K)', 'Pa.s': 'Pa*s',
           'kg/m^3': 'kg/m3', 'm^3/s': 'm3/s', 'm^3/h': 'm3/h',
           'W/[m2.K]': 'W/(m2*K)', 'W/(m2.K)': 'W/(m2*K)'}


def unit_name(unit):
    return ALIASES.get(unit.strip(), unit.strip())


def property_unit(prop, unit):
    # DWSIM Classic 9.0.5 reports no unit for pump efficiency, but its getter/setter use 0..100.
    return '%' if prop == 'PROP_PU_1' and not unit.strip() else unit_name(unit)


def installation():
    candidates = [os.environ.get('DWSIM_BIN', ''), str(ROOT/'external'/'dwsim')]
    for base in ('LOCALAPPDATA', 'ProgramFiles', 'ProgramFiles(x86)'):
        if os.environ.get(base):
            candidates.extend(str(p) for p in Path(os.environ[base]).glob('*DWSIM*') if p.is_dir())
    directory = next((Path(p).resolve() for p in candidates if p and (Path(p)/'DWSIM.Automation.dll').is_file()), None)
    default_python = Path.home()/'miniconda3'/'envs'/'plantdesign-dwsim'/'python.exe'
    python = os.environ.get('PLANTDESIGN_DWSIM_PYTHON') or str(default_python if default_python.is_file() else Path(sys.executable))
    return {'engine_found': directory is not None, 'directory': str(directory) if directory else None,
            'python': python, 'runtime': os.environ.get('PLANTDESIGN_DWSIM_RUNTIME', 'netfx'),
            'engine_verified': False,
            'message': 'DLL 발견. 연결 확인을 눌러 실제 로딩을 검사하세요.' if directory else 'DWSIM 엔진 DLL이 없습니다. pythonnet과 DWSIM 엔진을 함께 설치하세요.'}


def validate_job(data):
    r = Inputs(data)
    path = Path(r.text('model_path')).expanduser().resolve()
    inputs = r.array('inputs', [], nonempty=False)
    outputs = r.array('outputs')
    topology = r.boolean('capture_topology',False)
    r.finish()
    if path.suffix.lower() not in {'.dwxmz', '.dwxml'} or not path.is_file():
        raise DesignError('존재하는 .dwxmz 또는 .dwxml 공정 파일이 필요합니다.')
    if len(inputs) > 100 or len(outputs) > 100:
        raise DesignError('입력·출력 매핑은 각각 최대 100개입니다.')
    keys, pairs = set(), set()
    for rows, write in ((inputs, True), (outputs, False)):
        for row in rows:
            item = Inputs(row)
            tag, prop = item.text('tag'), item.text('property')
            if write:
                item.number('value'); item.text('unit')
                if (tag, prop) in pairs:
                    raise DesignError('동일한 DWSIM 속성의 중복 입력은 허용하지 않습니다.')
                pairs.add((tag, prop))
            else:
                key = item.text('key')
                if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', key) or key in keys:
                    raise DesignError('출력 key는 중복 없는 영문·숫자·밑줄이어야 합니다.')
                keys.add(key)
                if item.has('compound'):
                    item.text('compound')
                    if prop not in ('PROP_MS_102', 'PROP_MS_103'):
                        raise DesignError('성분별 조성은 PROP_MS_102(몰분율) 또는 PROP_MS_103(질량분율)에 지정하세요.')
            item.finish()
    return {'model_path': str(path), 'inputs': inputs, 'outputs': outputs, **({'capture_topology':True} if topology else {})}


def worker_call(action, job=None, timeout=90):
    config = installation()
    if not config['engine_found']:
        raise DesignError(config['message'], code='dwsim_not_installed', status=503)
    # JSON files keep .NET logging separate from the machine-readable result.
    with tempfile.TemporaryDirectory(prefix='plantdesign-dwsim-') as folder:
        request, response = Path(folder)/'request.json', Path(folder)/'response.json'
        from .database import encode
        request.write_text(encode({'action': action, 'config': config, 'job': job}), encoding='utf-8')
        try:
            child = subprocess.run([config['python'], '-m', 'plantdesign.dwsim_worker', str(request), str(response)],
                                   cwd=ROOT, capture_output=True, timeout=timeout,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except subprocess.TimeoutExpired:
            raise DesignError('DWSIM 계산 제한시간을 초과했습니다. 작업 프로세스를 종료했습니다.', code='dwsim_timeout', status=504) from None
        except OSError as exc:
            raise DesignError('DWSIM Python 실행 실패: '+str(exc), code='dwsim_unavailable', status=503) from None
        if not response.is_file():
            raise DesignError('DWSIM 프로세스가 결과를 반환하지 못했습니다.', code='dwsim_worker_failed',
                              details={'exit_code': child.returncode, 'stderr': child.stderr.decode('utf-8', errors='replace')[-2000:]}, status=503)
        result = loads(response.read_text(encoding='utf-8'))
        if child.returncode or 'error' in result:
            raise DesignError(result.get('error', 'DWSIM 실행 실패'), code='dwsim_failed', status=422)
        return result


def validate_snapshot(data):
    r = Inputs(data)
    r.choice('schema', (SCHEMA,)); r.choice('status', ('succeeded',))
    engine = r.mapping('engine'); model = r.mapping('model'); values = r.mapping('values')
    r.text('created_at'); r.array('warnings', [], nonempty=False)
    if r.has('configuration'):
        r.mapping('configuration')
    if r.has('flowsheet'):
        graph=r.mapping('flowsheet')
        from .dwsim_process import validate_graph_shape
        validate_graph_shape(graph)
    r.finish()
    e = Inputs(engine)
    e.choice('name', ('DWSIM',)); e.text('version'); e.choice('mode', ('automation', 'illustrative')); e.finish()
    m = Inputs(model)
    m.text('name'); sha = m.text('sha256'); m.finish()
    if not re.fullmatch('[a-f0-9]{64}', sha) or not 1 <= len(values) <= 100:
        raise DesignError('모델 SHA-256 또는 출력 개수를 확인하세요.')
    for key, quantity in values.items():
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', key):
            raise DesignError('출력 key 형식을 확인하세요.')
        q = Inputs(quantity)
        q.number('value'); q.text('unit'); q.finish()
    return data


def save_snapshot(service, data, case_id):
    snapshot = validate_snapshot(data)
    service.get_resource('cases', case_id)
    sha = digest(snapshot)
    return service.create_resource('reference-data', {
        'kind': 'process_simulation', 'name': 'DWSIM · '+snapshot['model']['name'], 'data': snapshot,
        'provenance': {'source': 'DWSIM automation' if snapshot['engine']['mode']=='automation' else 'Illustrative handoff fixture; NOT a DWSIM solver result',
                       'case_id': case_id, 'snapshot_sha256': sha, 'engine': snapshot['engine'], 'model': snapshot['model']}})


def mapped_inputs(service, reference_id, method, inputs, bindings, case_id):
    service.get_resource('cases', case_id)
    ref = service.get_resource('reference-data', reference_id)
    if ref['provenance'].get('case_id') != case_id or ref['provenance'].get('snapshot_sha256') != digest(ref['data']):
        raise DesignError('DWSIM 자료의 케이스 또는 내용 해시가 일치하지 않습니다.')
    snapshot = validate_snapshot(ref['data'])
    spec = get_method(method)
    if not bindings or set(bindings) - set(spec.required_inputs+spec.optional_inputs):
        raise DesignError('계산 방법에 맞는 입력 매핑이 필요합니다.')
    if set(inputs) & set(bindings):
        raise DesignError('직접 입력과 DWSIM 매핑이 겹칩니다.')
    result = dict(inputs)
    for key, source in bindings.items():
        if not isinstance(source, str) or source not in snapshot['values']:
            raise DesignError('DWSIM 출력 키를 찾을 수 없습니다: '+str(source))
        # Reference semantics preserve snapshot/version provenance in existing runs and plans.
        result[key] = {'$reference': reference_id, 'pointer': '/values/'+source}
    return result


def live_template():
    config = installation()
    model = Path(config['directory'] or ROOT/'external'/'dwsim')/'samples'/'Heat Exchanger Sizing and Design.dwxml'
    if not model.is_file():
        raise DesignError('설치된 DWSIM의 열교환기 예제 파일을 찾지 못했습니다.', status=404)
    outputs = [{'key': key, 'tag': tag, 'property': prop} for key, tag, prop in (
        ('mass_flow', 'water', 'PROP_MS_2'), ('heat_capacity', 'water', 'PROP_MS_39'),
        ('inlet_temperature', 'water', 'PROP_MS_0'), ('outlet_temperature', 'water-out', 'PROP_MS_0'))]
    return {'job': {'model_path': str(model), 'inputs': [], 'outputs': outputs},
            'mapping': {'method': 'thermal.duty', 'inputs': {}, 'bindings': {row['key']: row['key'] for row in outputs}},
            'note': '배포 예제의 물 측 평균 비열을 입구 비열로 근사합니다. 현열 계산이며 DWSIM 엔탈피 열부하와 차이가 날 수 있습니다.'}


def create_heat_plan(application, case_id, ref, method, inputs, bindings):
    if method != 'thermal.duty':
        raise DesignError('자동 통합 계획은 thermal.duty 매핑을 대상으로 합니다. 다른 방법은 설계 JSON으로 연결하세요.')
    connected = mapped_inputs(application.service, ref, method, inputs, bindings, case_id)
    return application.integration.import_blueprint({'case_id': case_id, 'plan': {
        'name': 'DWSIM 열부하 · 스팀 설계',
        'description': 'DWSIM 스냅샷의 물 유량·입구 비열·온도 전달. 일정 비열 근사. 스팀 유효 엔탈피차 2100 kJ/kg·연간 8000h 가정.',
        'parameters': {'steam_specific_energy': {'value': 2100, 'unit': 'kJ/kg'}, 'annual_hours': 8000},
        'steps': [{'id': 'duty', 'method': method, 'inputs': connected},
                  {'id': 'utilities', 'method': 'utilities.demand', 'inputs': {
                      'annual_operating_hours': {'$param': 'annual_hours'},
                      'heating_duty': {'$ref': 'duty#/values/heating_duty'},
                      'steam_specific_energy': {'$param': 'steam_specific_energy'}}}],
        'outputs': {'heat_duty': {'$ref': 'duty#/values/total_heat_duty'},
                    'steam_mass_flow': {'$ref': 'utilities#/values/steam_mass_flow'}}}})


def route(application, verb, parts, environ):
    if parts[:2] != ['api', 'dwsim']:
        return None
    service = application.service
    if len(parts)>=3 and parts[2] in ('presets','studies'):
        return application.dwsim.route(application,verb,parts,environ)
    if verb == 'GET' and parts == ['api','dwsim','status']:
        return 200, installation(), 'application/json'
    if verb == 'POST' and parts == ['api','dwsim','probe']:
        Inputs(application.body(environ)).finish()
        return 200, worker_call('probe', timeout=30), 'application/json'
    if verb == 'GET' and parts == ['api','dwsim','example']:
        import json
        return 200, json.loads((Path(__file__).parent/'dwsim_example.json').read_text(encoding='utf-8')), 'application/json'
    if verb == 'GET' and parts == ['api','dwsim','template']:
        return 200, live_template(), 'application/json'
    if verb == 'POST' and parts in (['api','dwsim','run'], ['api','dwsim','import']):
        r = Inputs(application.body(environ))
        case_id = r.text('case_id')
        service.get_resource('cases', case_id)
        data = r.mapping('job' if parts[-1]=='run' else 'snapshot'); r.finish()
        snapshot = worker_call('run', validate_job(data)) if parts[-1]=='run' else data
        ref = save_snapshot(service, snapshot, case_id)
        return 201, {'reference': ref, 'snapshot': snapshot}, 'application/json'
    if verb == 'POST' and parts in (['api','dwsim','calculate'], ['api','dwsim','plan']):
        r = Inputs(application.body(environ))
        case_id, ref, method = r.text('case_id'), r.text('reference_id'), r.text('method')
        inputs, bindings = r.mapping('inputs', {}), r.mapping('bindings'); r.finish()
        if parts[-1]=='plan':
            return 201, create_heat_plan(application, case_id, ref, method, inputs, bindings), 'application/json'
        inputs = mapped_inputs(service, ref, method, inputs, bindings, case_id)
        run = service.calculate(method, inputs, case_id)
        return (201 if run['status']=='succeeded' else 422), run, 'application/json'
    raise DesignError('DWSIM 경로 또는 요청 방식을 확인하세요.', status=404)
