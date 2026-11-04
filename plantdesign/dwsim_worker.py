"""DWSIM .NET host. Invoked in a fresh optional Python environment per job."""
import hashlib
import json
import os
from pathlib import Path
import sys

from .database import now
from .dwsim import SCHEMA, unit_name, property_unit, validate_snapshot
from .errors import DesignError
from .units import finite_number


def load_engine(config):
    # DWSIM Classic uses .NET Framework; alternative builds may select coreclr.
    from pythonnet import load
    load(config['runtime'])
    import clr
    root = Path(config['directory'])
    handles = []
    for folder in (root, root/'unitops', root/'ppacks', root/'extenders'):
        if folder.is_dir():
            sys.path.insert(0, str(folder))
            if hasattr(os, 'add_dll_directory'):
                handles.append(os.add_dll_directory(str(folder)))
    os.chdir(root)
    clr.AddReference(str(root/'DWSIM.Automation.dll'))
    from DWSIM.Automation import Automation3
    return Automation3(), handles


def simulate(engine, job):
    path = Path(job['model_path'])
    original = path.read_bytes()
    model_hash = hashlib.sha256(original).hexdigest()
    flow = engine.LoadFlowsheet(str(path))
    if flow is None:
        raise DesignError('DWSIM 공정을 불러오지 못했습니다.')
    def find(tag):
        matches = [obj for obj in flow.SimulationObjects.Values if str(obj.GraphicObject.Tag)==tag]
        if len(matches)!=1:
            raise DesignError('공정 태그를 유일하게 찾을 수 없습니다: '+tag)
        return matches[0]
    for row in job['inputs']:
        obj = find(row['tag'])
        actual = str(obj.GetPropertyUnit(row['property'], None) or '')
        if property_unit(row['property'], actual) != unit_name(row['unit']):
            raise DesignError('DWSIM 입력 단위 불일치: '+row['tag']+'/'+row['property']+' 필요 단위 '+actual)
        if not obj.SetPropertyValue(row['property'], float(row['value']), None):
            raise DesignError('DWSIM에서 읽기 전용이거나 지원하지 않는 속성입니다: '+row['property'])
    errors = engine.CalculateFlowsheet4(flow)
    if errors is not None and len(list(errors)):
        raise DesignError('DWSIM 수렴 실패: '+'; '.join(str(error) for error in errors))
    if not flow.Solved:
        raise DesignError('DWSIM이 공정 수렴 완료 상태를 반환하지 않았습니다.')
    values, reported_units = {}, {}
    for row in job['outputs']:
        obj = find(row['tag'])
        if not obj.Calculated or str(obj.ErrorMessage or '').strip():
            raise DesignError('계산되지 않았거나 오류가 있는 객체: '+row['tag'])
        if 'compound' in row:
            compounds = obj.GetAsObject().Phases[0].Compounds
            if not compounds.ContainsKey(row['compound']):
                raise DesignError('물질을 찾을 수 없습니다: '+row['compound'])
            compound = compounds[row['compound']]
            value = compound.MoleFraction if row['property']=='PROP_MS_102' else compound.MassFraction
        else:
            value = obj.GetPropertyValue(row['property'], None)
        if value is None or isinstance(value, (bool, str)):
            raise DesignError('유한한 숫자 출력이 아닙니다: '+row['property'])
        number = finite_number(float(value), row['key'])
        unit = str(obj.GetPropertyUnit(row['property'], None) or '')
        reported_units[row['key']] = unit
        values[row['key']] = {'value': number, 'unit': '1' if 'compound' in row else property_unit(row['property'], unit)}
    if path.read_bytes() != original:
        raise DesignError('실행 중 원본 모델 파일이 변경되었습니다. 결과를 저장하지 않습니다.')
    snapshot = {'schema': SCHEMA, 'status': 'succeeded',
                'engine': {'name': 'DWSIM', 'version': str(engine.GetVersion()), 'mode': 'automation'},
                'model': {'name': path.name, 'sha256': model_hash},
                'created_at': now(), 'values': values, 'warnings': [],
                'configuration': {'inputs': job['inputs'], 'outputs': job['outputs'], 'reported_units': reported_units}}
    if job.get('capture_topology'):
        from .dwsim_process import read_topology
        graph=read_topology(path);graph['mode']='solved'
        actual={str(o.GraphicObject.Tag):o for o in flow.SimulationObjects.Values}
        for node in graph['nodes']:
            obj=actual.get(node['id'])
            node['calculated']=bool(obj is not None and obj.Calculated)
            node['error']=str(obj.ErrorMessage or '') if obj is not None else '객체 없음'
            if obj is None or str(obj.Name)!=node['object_id']:
                raise DesignError('저장 모델과 실제 엔진 객체가 일치하지 않습니다.')
        snapshot['flowsheet']=graph
    return validate_snapshot(snapshot)


def main():
    engine = None
    try:
        request = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
        engine, handles = load_engine(request['config'])
        result = {'engine_verified': True, 'version': str(engine.GetVersion())} if request['action']=='probe' else simulate(engine, request['job'])
        code = 0
    except Exception as exc:
        result, code = {'error': type(exc).__name__+': '+str(exc)}, 1
    finally:
        if engine is not None:
            try:
                engine.ReleaseResources()
            except Exception:
                pass
    Path(sys.argv[2]).write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    return code


if __name__=='__main__':
    raise SystemExit(main())
