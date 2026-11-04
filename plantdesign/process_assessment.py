"""Persist each DWSIM scenario's assessment through the existing versioned DAG/DB."""
import json
import html
from pathlib import Path

from .errors import DesignError
from .inputs import Inputs
from .database import digest


METRICS=('initial_capital','annual_operating_cost','annual_revenue','annual_operating_margin','npv','irr','payback_years',
         'annual_CO2e','CO2e_per_kg_product','annual_water_withdrawal','annual_water_consumption','annual_waste_mass','annual_air_mass','annual_product_mass')
OUTPUT_METRICS=('initial_capital','annual_operating_cost','annual_revenue','npv','annual_CO2e')
LABELS=('초기 투자비','연간 운영비','연간 매출','연간 운영이익 (세전·감가상각 전)','NPV','IRR','단순 회수기간',
        '연간 온실가스','제품 질량당 온실가스','연간 취수량','연간 물 소비량','연간 폐수·고형폐기물 질량','연간 공정 대기 배출 질량','연간 제품 질량')


def report(service,run_id):
    from .reports import table
    run=service.get_resource('plan-runs',run_id);calculations=sorted(run['workflow']['runs'],key=lambda row:row['step_id'])
    if not calculations or any(row['method_slug']!='assessment.process' for row in calculations):raise DesignError('공정 경제성·환경성 평가 실행을 선택하세요.')
    esc=lambda value:html.escape(str(value))
    names=[row['result']['values']['process_source'].partition(' / ')[2].rsplit(' / model SHA256',1)[0] if row.get('result') else row['step_id'] for row in calculations]
    out='<!doctype html><html lang="ko"><meta charset="utf-8"><title>경제성·환경성 비교 보고서</title><style>body{font:15px/1.7 sans-serif;max-width:1200px;margin:30px auto;padding:0 22px}table{border-collapse:collapse;width:100%;margin:16px 0}td,th{padding:8px;border:1px solid #bbb;vertical-align:top}pre{white-space:pre-wrap;overflow-wrap:anywhere}h2{margin-top:32px}@media print{button{display:none}}</style><button onclick="window.print()">인쇄 / PDF 저장</button><h1>공정 경제성·환경성 비교</h1><p>평가 실행 '+esc(run_id)+' · '+esc(run['status'])+'</p><p>가정 단가·견적·계수에 따른 예비 평가입니다. 실제 시장가·현장 성능·배출 허가 및 투자 승인을 의미하지 않습니다.</p><table><tr><th>지표</th>'+''.join('<th>'+esc(n)+'</th>' for n in names)+'<th>단위</th></tr>'
    successful=[row for row in calculations if row.get('result')]
    for key,label in zip(METRICS,LABELS):
        unit='%' if key=='irr' else successful[0]['result']['units'].get(key,'') if successful else ''
        cells=[]
        for row in calculations:
            value=row['result']['values'][key] if row.get('result') else None
            if key=='irr' and value is not None:value*=100
            cells.append('—' if value is None else f'{value:,.8g}' if isinstance(value,(int,float)) else value)
        out+='<tr><td>'+esc(label)+'</td>'+''.join('<td>'+esc(value)+'</td>' for value in cells)+'<td>'+esc(unit)+'</td></tr>'
    out+='</table>'
    for name,row in zip(names,calculations):
        out+='<h2>'+esc(name)+'</h2>'
        if not row.get('result'):out+='<pre>'+esc(row.get('error'))+'</pre>';continue
        result=row['result'];v=result['values'];out+='<p>'+esc(v['process_source'])+'</p>'
        out+='<h3>연간 비용 항목</h3>'+table(v['annual_cost_breakdown'])+'<h3>설비 견적별 구매비</h3><pre>'+esc(json.dumps(v['equipment_costs'],ensure_ascii=False,indent=2))+'</pre>'
        out+='<h3>현금흐름</h3><pre>'+esc(json.dumps(v['cash_flow_schedule'],ensure_ascii=False,indent=2))+'</pre><h3>환경 인벤토리</h3>'+table(v['environmental_inventory'])
        out+='<h3>가정·경고·판정</h3>'+table({key:result[key] for key in ('assumptions','warnings','checks')})
    if successful:out+='<h2>실행 당시 평가 기준 · 단가·견적·배출계수 출처</h2>'+table(successful[0]['result']['normalized_inputs']['basis'])
    return out+'<p><a href="/api/workflows/'+esc(run['workflow_id'])+'/report">전체 계산 입력·단위·자료 리비전·원본 근거</a></p></html>'


def create_plan(manager,study_id,basis,risk_options=None):
    from .registry import calculate
    if risk_options is not None and (not isinstance(risk_options,dict) or set(risk_options)!={'distributions','latent_correlation','samples','seed','uncertainty_source'}):
        raise DesignError('불확실성 설정에는 분포·잠재 상관행렬·표본 수·seed·출처만 지정하세요.')
    study=manager.db.get('dwsim_study',study_id)
    if study['definition']['preset']['id']!='integrated_process':raise DesignError('연결된 전체 공정 실행을 선택하세요.')
    if study['status'] in ('queued','running'):raise DesignError('DWSIM 계산이 완료된 뒤 평가하세요.')
    items=study['results']['items'];steps=[];outputs={};names={};omitted=[]
    for index,item in enumerate(items):
        if item['status']!='succeeded':omitted.append(dict(name=item['name'],status=item['status']));continue
        ref=manager.service.get_resource('reference-data',item['reference_id'])
        if ref['provenance'].get('case_id')!=study['case_id'] or ref['provenance'].get('snapshot_sha256')!=digest(ref['data']) or digest(ref['data'])!=digest(item['snapshot']):
            raise DesignError('공정 자료의 케이스·내용 해시·실행 당시 스냅샷이 일치하지 않습니다.')
        snapshot=ref['data'];source='DWSIM study '+study_id+' / '+item['name']+' / model SHA256 '+snapshot['model']['sha256']
        # Validate every scenario before creating a plan. The executed plan binds the immutable reference, not caller-supplied process values.
        method='assessment.risk' if risk_options is not None else 'assessment.process'
        extra={} if risk_options is None else risk_options
        calculate(method,dict(process_metrics=snapshot['values'],basis=basis,process_source=source,**extra))
        step='condition_'+str(index);names[step]=item['name']
        bound={} if risk_options is None else {key:{'$param':'uncertainty_options','pointer':'/'+key} for key in risk_options}
        steps.append(dict(id=step,method=method,inputs=dict(process_metrics={'$reference':ref['id'],'pointer':'/values'},basis={'$param':'assessment_basis'},process_source=source,**bound)))
        # Seven conditions x five selected outputs fit the existing 50-output DAG limit.
        # All other indicators remain in each immutable calculation result and report.
        selected=OUTPUT_METRICS if risk_options is None else ('npv_mean','npv_p05','npv_p95','probability_positive_npv','annual_CO2e_mean')
        for metric in selected:outputs[step+'_'+metric]={'$ref':step+'#/values/'+metric}
    if not steps:raise DesignError('평가할 성공한 전체 공정 결과가 없습니다.')
    parameters={'assessment_basis':basis}
    if risk_options is not None:parameters['uncertainty_options']=risk_options
    title='상관 불확실성 비교' if risk_options is not None else '공정 경제성·환경성 비교'
    plan=manager.integration.create_plan(dict(case_id=study['case_id'],name=title+' · '+study_id[:8],description='동일 평가 기준의 DWSIM 공정 대안 비교. 입력 단가·견적·배출계수는 가정과 출처를 확인하세요.',parameters=parameters,steps=steps,outputs=outputs))
    return dict(plan_id=plan['id'],study_id=study_id,conditions=names,omitted=omitted)


def route(application,verb,parts,environ):
    if verb=='GET' and parts==['api','dwsim','assessment-risk']:
        return 200,json.loads((Path(__file__).parent/'assessment_risk.json').read_text(encoding='utf-8')),'application/json'
    if len(parts)==5 and parts[:3]==['api','dwsim','studies'] and parts[4]=='risk' and verb=='POST':
        r=Inputs(application.body(environ));basis=r.mapping('basis');options=r.mapping('uncertainty_options');r.finish()
        connected=create_plan(application.dwsim,parts[3],basis,options);run=application.integration.run(connected['plan_id'],{})
        return (201 if run['status']=='succeeded' else 422),{**connected,'run':run},'application/json'
    if len(parts)==4 and parts[:2]==['api','assessments'] and parts[3]=='report' and verb=='GET':
        return 200,report(application.service,parts[2]),'text/html'
    if verb=='GET' and parts==['api','dwsim','assessment-basis']:
        return 200,json.loads((Path(__file__).parent/'assessment_basis.json').read_text(encoding='utf-8')),'application/json'
    if len(parts)==5 and parts[:3]==['api','dwsim','studies'] and parts[4]=='assessment' and verb=='POST':
        r=Inputs(application.body(environ));basis=r.mapping('basis');r.finish()
        connected=create_plan(application.dwsim,parts[3],basis)
        run=application.integration.run(connected['plan_id'],{})
        return (201 if run['status']=='succeeded' else 422),{**connected,'run':run},'application/json'
    return None
