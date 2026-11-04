"""Durable DWSIM equipment runs and independently solved scenario studies."""
import copy
import hashlib
import html
import json
import math
from pathlib import Path
import threading
import time
from urllib.parse import parse_qs

from .database import encode, now
from .dwsim import installation, mapped_inputs, save_snapshot, validate_job, worker_call
from .errors import Conflict, DesignError
from .inputs import Inputs
from .units import UNITS, SI_UNITS, convert, finite_number, to_si

PACKAGE = Path(__file__).parent
ENGINE_LOCK = threading.Lock()


def presets():
    return json.loads((PACKAGE/'dwsim_presets.json').read_text(encoding='utf-8'))


def quantities(preset, overrides):
    if not isinstance(overrides, dict):
        raise DesignError('운전 조건은 JSON 객체여야 합니다.')
    if set(overrides)-{c['key'] for c in preset['controls']}:
        raise DesignError('장치에 없는 운전 조건입니다.')
    result={}
    for control in preset['controls']:
        raw=overrides.get(control['key'],control['default'])
        if not isinstance(raw,dict) or set(raw)!={'value','unit'} or not isinstance(raw['unit'],str):
            raise DesignError(control['label']+': 값과 단위를 함께 지정하세요.')
        target=control['default']['unit']
        value=convert(finite_number(raw['value']),raw['unit'],target)
        if not control['minimum']<=value<=control['maximum']:
            raise DesignError(f"{control['label']}: {control['minimum']}~{control['maximum']} {target} 범위가 필요합니다.")
        result[control['key']]={'value':value,'unit':target}
    return result


def make_job(preset, controls):
    root=PACKAGE if preset['model_origin']=='package' else Path(installation()['directory'] or '')
    return validate_job({'model_path':str(root/preset['model']),
        'inputs':[{'tag':c['tag'],'property':c['property'],**controls[c['key']]} for c in preset['controls']],
        'outputs':preset['outputs'],**({'capture_topology':True} if preset.get('capture_topology') else {})})


def enrich(snapshot, preset):
    """Keep raw engine values; add explicitly defined, unit-checked handoff quantities."""
    result=copy.deepcopy(snapshot);v=result['values']
    def q(key,dimension):return to_si(v[key],dimension,key)
    def add(key,value,unit):v[key]={'value':finite_number(value,key),'unit':unit}
    kind=preset['id']
    if kind=='integrated_process':
        from .dwsim_process import enrich_process
        return enrich_process(snapshot,preset)
    if kind=='pump':
        add('mass_balance_residual',q('feed_mass','mass_flow')-q('product_mass','mass_flow'),'kg/s')
        add('pressure_rise',q('product_pressure','pressure')-q('feed_pressure','pressure'),'Pa')
    elif kind=='exchanger':
        hot=q('hot_in_mass','mass_flow')*(q('hot_in_enthalpy','specific_energy')-q('hot_out_enthalpy','specific_energy'))
        cold=q('cold_in_mass','mass_flow')*(q('cold_out_enthalpy','specific_energy')-q('cold_in_enthalpy','specific_energy'))
        add('energy_balance_residual',hot-cold,'W')
    elif kind=='distillation':
        add('reboiler_duty',abs(q('reboiler_raw','power')),'W')
        add('condenser_duty',abs(q('condenser_raw','power')),'W')
        add('mass_balance_residual',math.fsum((q('feed_mass','mass_flow'),-q('distillate_mass','mass_flow'),-q('bottoms_mass','mass_flow'))),'kg/s')
        residual=math.fsum((q('feed_mass','mass_flow')*q('feed_enthalpy','specific_energy'),
            q('reboiler_duty','power'),-q('condenser_duty','power'),
            -q('distillate_mass','mass_flow')*q('distillate_enthalpy','specific_energy'),
            -q('bottoms_mass','mass_flow')*q('bottoms_enthalpy','specific_energy')))
        add('energy_balance_residual',residual,'W')
    elif kind=='separator':
        add('mass_balance_residual',math.fsum((q('feed_mass','mass_flow'),-q('gas_mass','mass_flow'),-q('oil_mass','mass_flow'),-q('water_mass','mass_flow'))),'kg/s')
        feed=q('feed_mass','mass_flow')
        if feed<=0:raise DesignError('분리 공급 유량은 양수여야 합니다.')
        add('gas_mass_fraction',q('gas_mass','mass_flow')/feed,'1')
    result.setdefault('configuration',{})['adapter']={'preset_id':kind,'assumptions':preset['assumptions'],
        'derived_quantities':'mass residual = inlet - outlets; exchanger energy = hot enthalpy duty - cold enthalpy duty; column duty = abs(raw duty), energy = feed + reboiler - condenser - products'}
    result['warnings']=list(result.get('warnings',[]))+preset['assumptions']
    return result


def metrics(snapshot, run):
    values=copy.deepcopy(snapshot['values'])
    for key,value in run['result']['values'].items():
        if isinstance(value,(int,float)) and not isinstance(value,bool):
            values['design_'+key]={'value':value,'unit':run['result']['units'].get(key,'1')}
    return values


def compare(items):
    baseline=items[0] if items else {}
    rows=[]
    for item in items[1:]:
        if baseline.get('status')!='succeeded' or item.get('status')!='succeeded':continue
        for key,base in baseline['metrics'].items():
            other=item['metrics'].get(key)
            if not other:continue
            source=UNITS.get(base['unit']);target=UNITS.get(other['unit'])
            if not source or not target or source.dimension!=target.dimension:continue
            dimension=source.dimension
            try:
                left=to_si(base,dimension,key);right=to_si(other,dimension,key)
            except DesignError:
                rows.append({'scenario':item['name'],'metric':key,'baseline':None,'value':None,'difference':None,
                             'percent':None,'unit':SI_UNITS[dimension],'reason':'numeric_range_error'})
                continue
            delta=right-left;percent=delta/abs(left)*100 if left and not key.endswith('_residual') else None
            if not math.isfinite(delta) or (percent is not None and not math.isfinite(percent)):
                delta=percent=None
            rows.append({'scenario':item['name'],'metric':key,'baseline':left,'value':right,'difference':delta,
                         'percent':percent,'unit':SI_UNITS[dimension]})
    return rows


class DwsimWorkbench:
    def __init__(self, service, integration):
        self.service,self.db,self.integration=service,service.db,integration
        # A newly started server cannot resume a terminated native solver process.
        with self.db.connection() as con:
            con.execute("UPDATE dwsim_study SET status='interrupted',finished_at=?,error_json=? WHERE status IN ('queued','running')",
                        (now(),encode({'message':'서버가 다시 시작되어 계산이 중단되었습니다. 저장된 완료 결과는 유지합니다.'})))

    def submit(self, data, *, start=True):
        r=Inputs(data);case_id=r.text('case_id');preset_id=r.text('preset_id')
        baseline=r.mapping('controls',{});scenarios=r.array('scenarios',[],nonempty=False);r.finish()
        case=self.service.get_resource('cases',case_id)
        if preset_id=='integrated_process':
            from .dwsim_process import process_preset
            preset=process_preset()
        else:
            preset=next((p for p in presets() if p['id']==preset_id),None)
        if preset is None:raise DesignError('지원하지 않는 DWSIM 장치입니다.')
        controls=quantities(preset,baseline);job=make_job(preset,controls)
        if len(scenarios)>6:raise DesignError('시나리오는 최대 6개입니다.')
        names={'기준'};variants=[]
        for scenario in scenarios:
            s=Inputs(scenario);name=s.text('name');overrides=s.mapping('controls');s.finish()
            if name in names:raise DesignError('시나리오 이름은 중복될 수 없습니다.')
            names.add(name)
            try:
                normalized=quantities(preset,{**controls,**overrides})
                variants.append({'name':name,'controls':normalized,'status':'queued'})
            except DesignError as exc:
                variants.append({'name':name,'controls':overrides,'status':'invalid','error':exc.as_dict()})
        definition={'preset':preset,'case':case,'model_sha256':hashlib.sha256(Path(job['model_path']).read_bytes()).hexdigest(),
                    'model_path':job['model_path'],'items':[{'name':'기준','controls':controls,'status':'queued'},*variants]}
        with self.db.transaction() as con:
            count=con.execute("SELECT count(*) FROM dwsim_study WHERE status IN ('queued','running')").fetchone()[0]
            if count>=4:raise Conflict('대기·실행 중인 DWSIM 작업은 최대 4개입니다.')
            study=self.db.insert('dwsim_study',{'case_id':case_id,'name':preset['name']+' DWSIM 실행',
                'status':'queued','definition_json':encode(definition),'results_json':encode({'items':definition['items'],'comparison':[]}),
                'error_json':None,'created_at':now(),'finished_at':None})
        if start:threading.Thread(target=self.execute,args=(study['id'],),daemon=True,name='DWSIM-study').start()
        return study

    def save(self, study_id, status, items, *, error=None, finished=False):
        results={'items':items,'comparison':compare(items)}
        with self.db.connection() as con:
            con.execute('UPDATE dwsim_study SET status=?,results_json=?,error_json=?,finished_at=? WHERE id=?',
                (status,encode(results),encode(error) if error else None,now() if finished else None,study_id))

    def execute(self, study_id):
        study=self.db.get('dwsim_study',study_id);definition=study['definition'];preset=definition['preset']
        items=copy.deepcopy(definition['items']);engine_version=None
        try:
            with ENGINE_LOCK:
                for item in items:
                    if item['status']=='invalid':continue
                    item['status']='running';self.save(study_id,'running',items);started=time.perf_counter()
                    try:
                        job=make_job(preset,item['controls'])
                        if Path(job['model_path']).resolve()!=Path(definition['model_path']).resolve():
                            raise DesignError('실행 대기 중 DWSIM 모델 경로가 변경되었습니다.')
                        snapshot=worker_call('run',job)
                        if snapshot['model']['sha256']!=definition['model_sha256']:
                            raise DesignError('DWSIM 기준 모델 파일이 변경되어 비교할 수 없습니다.')
                        if engine_version and snapshot['engine']['version']!=engine_version:
                            raise DesignError('기준과 시나리오의 DWSIM 엔진 버전이 다릅니다.')
                        engine_version=snapshot['engine']['version'];snapshot=enrich(snapshot,preset)
                        # The reference and its downstream run are committed together; native solve holds no DB transaction.
                        with self.db.transaction():
                            ref=save_snapshot(self.service,snapshot,study['case_id'])
                            mapping=preset['mapping']
                            inputs=mapped_inputs(self.service,ref['id'],case_id=study['case_id'],**mapping)
                            run=self.service.calculate(mapping['method'],inputs,study['case_id'])
                        item.update(reference_id=ref['id'],calculation_id=run['id'],snapshot=snapshot,calculation=run)
                        if run['status']!='succeeded':raise DesignError('후속 설계 계산 실패',details=run.get('error'))
                        item.update(status='succeeded',metrics=metrics(snapshot,run))
                    except Exception as exc:
                        item.update(status='failed',error=exc.as_dict() if isinstance(exc,DesignError) else {'code':'dwsim_error','message':str(exc)})
                    item['seconds']=time.perf_counter()-started;self.save(study_id,'running',items)
                good=sum(i['status']=='succeeded' for i in items)
                self.save(study_id,'succeeded' if good==len(items) else 'partial' if good else 'failed',items,finished=True)
        except Exception as exc:
            self.save(study_id,'failed',items,error={'message':str(exc)},finished=True)

    def plan(self, study_id, index):
        study=self.db.get('dwsim_study',study_id);items=study['results']['items']
        if index>=len(items) or items[index]['status']!='succeeded':raise DesignError('완료된 결과를 선택하세요.')
        item=items[index];preset=study['definition']['preset'];mapping=preset['mapping']
        inputs=mapped_inputs(self.service,item['reference_id'],case_id=study['case_id'],**mapping)
        parameters=copy.deepcopy(mapping['inputs'])
        for key in parameters:inputs[key]={'$param':key}
        outputs={key:{'$ref':'design#/values/'+key} for key in item['calculation']['result']['units']}
        return self.integration.create_plan({'case_id':study['case_id'],'name':preset['name']+' · '+item['name']+' DWSIM 연계',
            'description':'DWSIM 실행 '+study_id+' / '+item['name']+' · '+' '.join(preset['assumptions']),
            'parameters':parameters,'steps':[{'id':'design','method':mapping['method'],'inputs':inputs}],'outputs':outputs})

    def report(self, study_id):
        study=self.db.get('dwsim_study',study_id);esc=lambda v:html.escape(str(v))
        out='<!doctype html><html lang="ko"><meta charset="utf-8"><title>DWSIM 장치·시나리오 보고서</title><style>body{font:15px/1.6 sans-serif;max-width:1100px;margin:30px auto;padding:0 20px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:7px}pre{white-space:pre-wrap;overflow-wrap:anywhere}@media print{button{display:none}}</style><button onclick="window.print()">인쇄 / PDF 저장</button><h1>'+esc(study['name'])+'</h1><p>'+esc(study['id'])+' · '+esc(study['status'])+' · '+esc(study['created_at'])+'</p><p>케이스: '+esc(study['definition']['case']['name'])+'</p>'
        out+='<h2>가정·범위</h2><ul>'+''.join('<li>'+esc(s)+'</li>' for s in study['definition']['preset']['assumptions'])+'</ul>'
        for item in study['results']['items']:
            out+='<h2>'+esc(item['name'])+' · '+esc(item['status'])+'</h2><pre>'+esc(json.dumps(item['controls'],ensure_ascii=False,indent=2))+'</pre>'
            if item.get('error'):out+='<pre>'+esc(item['error'])+'</pre>'
            if item.get('metrics'):
                if study['definition']['preset']['id']=='integrated_process':
                    from .dwsim_process import report_section
                    out+=report_section(item,study['definition']['preset'])
                else:
                    out+='<table><tr><th>결과</th><th>값</th><th>단위</th></tr>'+''.join('<tr><td>'+esc(k)+'</td><td>'+esc(q['value'])+'</td><td>'+esc(q['unit'])+'</td></tr>' for k,q in item['metrics'].items())+'</table>'
                out+='<p>참조 '+esc(item['reference_id'])+' / 설계 실행 '+esc(item['calculation_id'])+'</p>'
        out+='<h2>기준 대비 비교 (SI)</h2><table><tr>'+''.join('<th>'+esc(s)+'</th>' for s in ('시나리오','항목','기준','값','차이','변화율 %','단위'))+'</tr>'
        out+=''.join('<tr>'+''.join('<td>'+esc('—' if row[k] is None or (k=='percent' and row['metric'].endswith('_residual')) else row[k])+'</td>' for k in ('scenario','metric','baseline','value','difference','percent','unit'))+'</tr>' for row in study['results']['comparison'])+'</table><p>계산 완료는 실제 장치 성능 검증이나 설계 승인이 아닙니다.</p></html>'
        return out

    def route(self, application, verb, parts, environ):
        if verb=='GET' and parts==['api','dwsim','presets']:
            from .dwsim_process import process_preset
            return 200,{'items':[*presets(),process_preset()]},'application/json'
        if parts[2]!='studies':raise DesignError('DWSIM 경로를 찾을 수 없습니다.',status=404)
        if verb=='POST' and parts==['api','dwsim','studies']:
            return 202,self.submit(application.body(environ)),'application/json'
        if verb=='GET' and parts==['api','dwsim','studies']:
            query=parse_qs(environ.get('QUERY_STRING',''),keep_blank_values=True)
            if any(len(v)!=1 for v in query.values()):raise DesignError('조회 인자는 중복될 수 없습니다.')
            r=Inputs({k:v[0] for k,v in query.items()});case_id=r.text('case_id')
            limit=int(r.raw('limit',20));offset=int(r.raw('offset',0));r.finish()
            if limit>20:raise DesignError('한 페이지는 최대 20개입니다.')
            self.service.get_resource('cases',case_id)
            rows=self.db.list('dwsim_study',{'case_id':case_id},limit,offset)
            return 200,{'items':[{k:v for k,v in row.items() if k not in ('definition','results')} for row in rows],
                        'limit':limit,'offset':offset},'application/json'
        if len(parts)==4 and verb=='GET':return 200,self.db.get('dwsim_study',parts[3]),'application/json'
        if len(parts)==5 and parts[4]=='report' and verb=='GET':return 200,self.report(parts[3]),'text/html'
        if len(parts)==5 and parts[4]=='plan' and verb=='POST':
            r=Inputs(application.body(environ));index=r.integer('index');r.finish()
            return 201,self.plan(parts[3],index),'application/json'
        raise DesignError('DWSIM 실행 경로를 확인하세요.',status=404)
