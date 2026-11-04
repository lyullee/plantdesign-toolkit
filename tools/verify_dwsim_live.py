"""Optional real-engine acceptance; never substitutes a mock for DWSIM."""
import argparse
import hashlib
import html
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from plantdesign.api import Application
from plantdesign.database import Database
from plantdesign.dwsim import create_heat_plan, live_template, mapped_inputs, save_snapshot, worker_call
from plantdesign.service import DesignService
from plantdesign.units import to_si


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--label',default='dwsim_live');args=parser.parse_args()
    if not args.label.replace('_','').replace('-','').isalnum():parser.error('invalid label')
    folder=ROOT/'output'/'verification'/args.label;folder.mkdir(parents=True,exist_ok=False)
    db=Database(folder/'live.sqlite3');db.initialize();service=DesignService(db);app=Application(service)
    project=service.create_resource('projects',{'name':'DWSIM live verification'})
    case=service.create_resource('cases',{'name':'Official heat exchanger sample','project_id':project['id']})
    template=live_template();job=template['job'];mapping=template['mapping']
    for key,tag,prop in [('hot_mass','gasoline','PROP_MS_2'),('hot_h_in','gasoline','PROP_MS_7'),
                         ('hot_h_out','gas-out','PROP_MS_7'),('cold_h_in','water','PROP_MS_7'),('cold_h_out','water-out','PROP_MS_7')]:
        job['outputs'].append({'key':key,'tag':tag,'property':prop})
    probe=worker_call('probe',timeout=30);runs=[]
    for name,overrides in [('baseline',[]),('water_flow_plus_20',None)]:
        if overrides is None:
            overrides=[{'tag':'water','property':'PROP_MS_2','value':runs[0]['snapshot']['values']['mass_flow']['value']*1.2,'unit':'kg/s'}]
        job={**job,'inputs':overrides};snapshot=worker_call('run',job)
        ref=save_snapshot(service,snapshot,case['id'])
        inputs=mapped_inputs(service,ref['id'],case_id=case['id'],**mapping)
        calculation=service.calculate(mapping['method'],inputs,case['id'])
        assert calculation['status']=='succeeded',calculation
        values=snapshot['values']
        q=lambda key,dim:to_si(values[key],dim,key)
        manual=q('mass_flow','mass_flow')*q('heat_capacity','heat_capacity')*(q('outlet_temperature','temperature')-q('inlet_temperature','temperature'))
        actual=calculation['result']['values']['total_heat_duty']
        assert abs(actual-manual)<=abs(manual)*1e-10
        hot=q('hot_mass','mass_flow')*(q('hot_h_in','specific_energy')-q('hot_h_out','specific_energy'))
        cold=q('mass_flow','mass_flow')*(q('cold_h_out','specific_energy')-q('cold_h_in','specific_energy'))
        residual=hot-cold
        assert abs(residual)<=max(abs(hot),abs(cold))*1e-5,(hot,cold,residual)
        imported=create_heat_plan(app,case['id'],ref['id'],**mapping)
        first=app.integration.run(imported['plan_id'],{});second=app.integration.run(imported['plan_id'],{})
        assert first['status']=='succeeded' and second['summary']['reused_count']==2
        (folder/(name+'_report.html')).write_text(app.integration.render_report(first['id']),encoding='utf-8')
        runs.append({'name':name,'snapshot':snapshot,'calculation':calculation,'plan_run':first,'repeat':second,
                     'physical':{'hot_enthalpy_duty_W':hot,'cold_enthalpy_duty_W':cold,'heat_balance_residual_W':residual,
                                 'constant_cp_duty_W':actual,'cp_approximation_relative_error':(actual-cold)/cold}})
    assert runs[1]['snapshot']['values']['outlet_temperature']!=runs[0]['snapshot']['values']['outlet_temperature']
    result={'engine':probe,'status':'passed','runs':runs,'assumptions':[
        'Official bundled heat exchanger sample; not a user plant or measured equipment.',
        'Existing thermal.duty uses inlet liquid Cp as a constant approximation; enthalpy balance is checked separately.',
        'Steam effective enthalpy change 2100 kJ/kg and 8000 annual hours are assumptions.'],
        'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [ROOT/'plantdesign/dwsim.py',ROOT/'plantdesign/dwsim_worker.py',Path(__file__)]}}
    (folder/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    esc=lambda x:html.escape(str(x))
    body='<html lang="ko"><meta charset="utf-8"><title>DWSIM 실제 엔진 검증</title><style>body{font:16px/1.6 sans-serif;max-width:1000px;margin:30px auto}pre{white-space:pre-wrap}</style><h1>DWSIM 실제 엔진 검증 · 통과</h1><p>'+esc(probe)+'</p><p>공식 열교환기 예제: 기준 조건 및 물 유량 20% 증가. 공정 수렴, 전달 단위, 현열 손계산, 독립 엔탈피 열수지, 통합 실행·재사용 확인.</p>'
    for row in runs:
        body+='<h2>'+esc(row['name'])+'</h2><pre>'+esc(json.dumps(row['physical'],ensure_ascii=False,indent=2))+'</pre><p><a href="'+row['name']+'_report.html">통합 계산서</a></p>'
    body+='<h2>가정·범위</h2><pre>'+esc(result['assumptions'])+'</pre><a href="results.json">실제 엔진 입력·결과·DB 이력</a></html>'
    (folder/'report.html').write_text(body,encoding='utf-8')
    print(json.dumps({'status':'passed','engine':probe,'scenarios':len(runs),'folder':str(folder)},ensure_ascii=True))


if __name__=='__main__':main()
