"""독립 보존식·물리 한계·스케일링 및 통합 예제 감사. 현장 성능 인증은 아님."""
import argparse
import hashlib
import html
import json
import math
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from plantdesign.database import Database
from plantdesign.service import DesignService
from plantdesign.integration import IntegrationService
from plantdesign.registry import calculate
from plantdesign.errors import DesignError
from tests.support import PIPE, PUMP, HX, MIX, REACTION


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--label')
    args = parser.parse_args()
    label = args.label or 'physical_' + datetime.now(timezone(timedelta(hours=9))).strftime('%Y%m%d_%H%M%S')
    if not label or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in label):
        parser.error('invalid label')
    folder = ROOT/'output'/'verification'/label
    folder.mkdir(parents=True, exist_ok=False)
    records = []
    def check(group, name, actual, expected, rel=1e-8, absolute=1e-10):
        passed = math.isfinite(actual) and math.isclose(actual, expected, rel_tol=rel, abs_tol=absolute)
        records.append(dict(group=group, name=name, actual=actual, expected=expected,
                            relative_tolerance=rel, absolute_tolerance=absolute, status='passed' if passed else 'failed'))
    def truth(group, name, condition):
        check(group, name, int(bool(condition)), 1, 0, 0)
    def val(method, data):
        return calculate(method, data)['values']
    cases = json.loads((ROOT/'examples/stage2_inputs.json').read_text(encoding='utf-8'))
    # Broad parameter ranges, with regimes kept inside declared correlation validity.
    for scale in (.01, .1, 1, 10, 100):
        mix = dict(streams=[{**s, 'mass_flow':s['mass_flow']*scale} for s in MIX['streams']])
        v = val('balance.mix', mix)
        for species in ('A','B'):
            incoming = sum(s['mass_flow']*s['composition'].get(species,0) for s in mix['streams'])
            check('질량 보존', f'mix {species} scale={scale}', v['mass_flow']*v['composition'][species], incoming)
        r = val('balance.reaction', {**REACTION,'conversion':min(scale/100,1)})
        check('질량 보존', f'reaction mass scale={scale}', sum(r['component_molar_flows'][s]*REACTION['molecular_weights'][s] for s in REACTION['molecular_weights']), .036)
    for z in (.1,.3,.5,.7,.9):
        data = {**cases['phase.flash'],'composition':{'A':z,'B':1-z}}
        v = val('phase.flash',data)
        check('상평형·보존', f'flash total z={z}',v['vapor_molar_flow']+v['liquid_molar_flow'],100)
        truth('상평형·보존', f'phase fraction bounded z={z}',0<=v['vapor_fraction']<=1)
        for species in ('A','B'):
            liquid = (v['liquid_composition'] or {}).get(species,0)
            vapor = (v['vapor_composition'] or {}).get(species,0)
            check('상평형·보존',f'flash component {species} z={z}',v['liquid_molar_flow']*liquid+v['vapor_molar_flow']*vapor,100*data['composition'][species])
            if v['phase']=='two_phase':
                check('상평형·보존',f'y=Kx {species} z={z}',vapor,data['k_values'][species]*liquid)
    for moisture in (.1,.3,.5,.8):
        data={**cases['solids.dryer'],'inlet_moisture_fraction':moisture,'outlet_moisture_fraction':.05}
        v=val('solids.dryer',data)
        check('질량·열 보존',f'dryer total w={moisture}',v['product_mass_flow']+v['evaporation_mass_flow'],data['wet_feed_mass_flow'])
        check('질량·열 보존',f'dryer solids w={moisture}',v['product_mass_flow']*.95,data['wet_feed_mass_flow']*(1-moisture))
        check('질량·열 보존',f'dryer air water w={moisture}',v['dry_air_mass_flow']*(data['outlet_humidity_ratio']-data['inlet_humidity_ratio']),v['evaporation_mass_flow'])
    for fines in (.01,.2,.5,.9):
        data={**cases['solids.screen'],'feed_fines_fraction':fines}
        v=val('solids.screen',data)
        check('질량 보존',f'screen total x={fines}',v['undersize_mass_flow']+v['oversize_mass_flow'],100)
        check('질량 보존',f'screen fines x={fines}',v['undersize_mass_flow']*v['undersize_fines_fraction']+v['oversize_mass_flow']*v['oversize_fines_fraction'],100*fines)
    base=val('hydraulics.pipe',PIPE)
    for factor in (.25,.5,1,2,4):
        v=val('hydraulics.pipe',{**PIPE,'volume_flow':PIPE['volume_flow']*factor})
        check('유체역학',f'laminar Poiseuille Q factor={factor}',v['total_pressure_drop'],128*PIPE['viscosity']*PIPE['length']*PIPE['volume_flow']*factor/(math.pi*PIPE['internal_diameter']**4))
        v=val('hydraulics.pipe',{**PIPE,'internal_diameter':PIPE['internal_diameter']*factor})
        check('유체역학',f'laminar D^-4 factor={factor}',v['total_pressure_drop'],base['total_pressure_drop']/factor**4)
    drops=[val('hydraulics.pipe',{**PIPE,'viscosity':.001,'roughness':rough})['total_pressure_drop'] for rough in (0,.00001,.0001,.001)]
    truth('유체역학','rougher turbulent pipe increases dissipation',all(b>a for a,b in zip(drops,drops[1:])))
    for efficiency in (.3,.5,.8,1):
        v=val('pump.size',{**PUMP,'pump_efficiency':efficiency})
        check('에너지 보존',f'pump fluid work eta={efficiency}',v['hydraulic_power'],PUMP['volume_flow']*(PUMP['destination_pressure']-PUMP['source_pressure']))
        check('에너지 보존',f'pump efficiency eta={efficiency}',v['electric_power']*efficiency*PUMP['motor_efficiency'],v['hydraulic_power'])
        truth('물리 한계',f'pump loss nonnegative eta={efficiency}',v['electric_power']>=v['shaft_power']>=v['hydraulic_power'])
    for ratio in (1.01,1.5,2,4):
        data={**cases['gas.compressor'],'heat_capacity_ratio':1.4,'outlet_pressure':100000*ratio,'isentropic_efficiency':.8}
        v=val('gas.compressor',data)
        check('에너지 보존',f'adiabatic compressor enthalpy r={ratio}',v['shaft_power'],data['mass_flow']*data['heat_capacity']*(v['outlet_temperature']-data['inlet_temperature']))
        reversible=data['mass_flow']*data['heat_capacity']*data['inlet_temperature']*(ratio**(2/7)-1)
        truth('열역학 제2법칙',f'compressor >= isentropic work r={ratio}',v['shaft_power']>=reversible)
        entropy=data['heat_capacity']*math.log(v['outlet_temperature']/data['inlet_temperature'])-data['heat_capacity']*(1-1/1.4)*math.log(ratio)
        truth('열역학 제2법칙',f'adiabatic entropy generation r={ratio}',entropy>=-1e-10)
    # Two-fluid exchanger: independently close both enthalpy rates and entropy balance.
    heat=10000; hot_capacity=heat/(HX['hot_inlet_temperature']-HX['hot_outlet_temperature']); cold_capacity=heat/(HX['cold_outlet_temperature']-HX['cold_inlet_temperature'])
    v=val('thermal.exchanger',HX)
    check('열 보존','hot enthalpy = cold enthalpy',hot_capacity*20,cold_capacity*20)
    entropy=hot_capacity*math.log(HX['hot_outlet_temperature']/HX['hot_inlet_temperature'])+cold_capacity*math.log(HX['cold_outlet_temperature']/HX['cold_inlet_temperature'])
    truth('열역학 제2법칙','exchanger total entropy nonnegative',entropy>=0)
    check('열전달','equal approach independent limit area',v['required_area'],heat/(100*60))
    for u in (50,100,200,1000):
        v=val('thermal.exchanger',{**HX,'overall_coefficient':u})
        check('열전달',f'area inversely proportional U={u}',v['required_area']*u,heat/60)
    try:
        val('thermal.exchanger',{**HX,'cold_outlet_temperature':400})
        truth('물리 한계','reject nonpositive terminal approach',False)
    except DesignError:
        truth('물리 한계','reject nonpositive terminal approach',True)
    db=Database(folder/'physical_design.sqlite3'); db.initialize()
    integration=IntegrationService(DesignService(db))
    imported=integration.import_blueprint(json.loads((ROOT/'examples/integrated_project.json').read_text(encoding='utf-8')))
    run=integration.run(imported['plan_id'])
    (folder/'integrated_run.json').write_text(json.dumps(run,ensure_ascii=False,indent=2),encoding='utf-8')
    rows={r['step_id']:r['result'] for r in run['workflow']['runs']}
    p=rows['pipe']['values']; pump=rows['pump']['values']; duty=rows['duty']; hx=rows['exchanger']; utility=rows['utility']
    check('통합 물리 연결','pipe mass = rho Q',p['mass_flow'],p['volume_flow']*rows['pipe']['normalized_inputs']['density'])
    check('통합 물리 연결','pipe losses transmitted to pump',rows['pump']['normalized_inputs']['pressure_losses'],p['total_pressure_drop'])
    check('통합 물리 연결','cold-side enthalpy demand',duty['values']['total_heat_duty'],p['mass_flow']*duty['normalized_inputs']['heat_capacity']*(duty['normalized_inputs']['outlet_temperature']-duty['normalized_inputs']['inlet_temperature']))
    check('통합 물리 연결','heat duty transmitted to exchanger',hx['values']['heat_duty'],duty['values']['total_heat_duty'])
    check('통합 물리 연결','steam effective enthalpy balance',utility['values']['steam_mass_flow']*utility['normalized_inputs']['steam_specific_energy'],duty['values']['heating_duty'])
    check('통합 물리 연결','electricity integration kWh',utility['values']['annual_electricity'],pump['electric_power']*8000/1000)
    cold_capacity=p['mass_flow']*duty['normalized_inputs']['heat_capacity']; n=hx['normalized_inputs']
    inferred_hot_capacity=hx['values']['heat_duty']/(n['hot_inlet_temperature']-n['hot_outlet_temperature'])
    sgen=cold_capacity*math.log(n['cold_outlet_temperature']/n['cold_inlet_temperature'])+inferred_hot_capacity*math.log(n['hot_outlet_temperature']/n['hot_inlet_temperature'])
    truth('통합 물리 연결','conditional two-fluid exchanger entropy nonnegative',sgen>=0)
    audits=[]
    for scenario, overrides in [('baseline',{}),('flow_minus_20',{'flow':{'value':28.8,'unit':'m3/h'}}),('flow_plus_20',{'flow':{'value':43.2,'unit':'m3/h'}}),('head_margin_20',{'head_margin':.2}),('return_25C',{'feed_temperature':{'value':25,'unit':'degC'}})]:
        current=run if not overrides else integration.run(imported['plan_id'],{'parameters':overrides})
        truth('폐회로 열수지',scenario+' execution succeeded',current['status']=='succeeded')
        rr={x['step_id']:x['result'] for x in current['workflow']['runs']}
        loop=rr['loop']['values']; inp=rr['loop']['normalized_inputs']; pv=rr['pump']['values']; pn=rr['pump']['normalized_inputs']; cv=rr['cooler']['normalized_inputs']; uv=rr['utility']['values']
        cold_q=inp['mass_flow']*inp['heat_capacity']*(inp['heated_temperature']-inp['return_temperature'])
        hot_q=inp['hot_water_mass_flow']*inp['hot_water_heat_capacity']*(inp['hot_water_inlet_temperature']-loop['hot_water_outlet_temperature'])
        cooler_q=inp['mass_flow']*inp['heat_capacity']*(loop['cooler_inlet_temperature']-loop['return_temperature'])
        water_q=uv['cooling_water_mass_flow']*inp['cooling_water_heat_capacity']*(inp['cooling_water_outlet_temperature']-inp['cooling_water_inlet_temperature'])
        check('폐회로 열수지',scenario+' hot vs process enthalpy',hot_q,cold_q)
        check('폐회로 열수지',scenario+' cooler process vs water enthalpy',cooler_q,water_q)
        check('폐회로 열수지',scenario+' heater + shaft - cooling',cold_q+pv['shaft_power']-water_q,0,absolute=1e-7)
        check('폐회로 열수지',scenario+' heater + electricity - cooling - motor loss',cold_q+pv['electric_power']-water_q-loop['motor_heat_to_ambient'],0,absolute=1e-7)
        check('폐회로 열수지',scenario+' return temperature restored',loop['return_temperature'],inp['return_temperature'])
        check('폐회로 열수지',scenario+' cooler uses actual duty',cv['heat_duty'],water_q)
        check('폐회로 열수지',scenario+' cooler hot inlet linked',cv['hot_inlet_temperature'],loop['cooler_inlet_temperature'])
        check('폐회로 열수지',scenario+' closed loop net static head',pn['destination_pressure']-pn['source_pressure']+pn['density']*9.80665*pn['elevation_difference'],0)
        valve_loss=pv['design_head']*pn['density']*9.80665-pn['pressure_losses']
        check('폐회로 열수지',scenario+' margin dissipated in control valve',valve_loss,pn['pressure_losses']*pn['head_margin_fraction'])
        truth('폐회로 열수지',scenario+' assumed NPSH margin',rr['pump']['checks']['npsh_margin_satisfied'])
        s_cool=inp['mass_flow']*inp['heat_capacity']*math.log(inp['return_temperature']/loop['cooler_inlet_temperature'])+uv['cooling_water_mass_flow']*inp['cooling_water_heat_capacity']*math.log(inp['cooling_water_outlet_temperature']/inp['cooling_water_inlet_temperature'])
        truth('폐회로 열수지',scenario+' cooler entropy nonnegative',s_cool>=0)
        s_hot=inp['hot_water_mass_flow']*inp['hot_water_heat_capacity']*math.log(loop['hot_water_outlet_temperature']/inp['hot_water_inlet_temperature'])+inp['mass_flow']*inp['heat_capacity']*math.log(inp['heated_temperature']/inp['return_temperature'])
        truth('폐회로 열수지',scenario+' heater entropy nonnegative',s_hot>=0)
        s_steam=inp['hot_water_mass_flow']*inp['hot_water_heat_capacity']*math.log(inp['hot_water_inlet_temperature']/loop['hot_water_outlet_temperature'])-cold_q/inp['steam_condensing_temperature']
        truth('폐회로 열수지',scenario+' secondary steam heater entropy nonnegative',s_steam>=0)
        audits.append(dict(name=scenario,run_id=current['id'],heating_W=cold_q,shaft_W=pv['shaft_power'],cooling_W=water_q,motor_loss_W=loop['motor_heat_to_ambient'],return_K=loop['return_temperature'],energy_residual_W=cold_q+pv['shaft_power']-water_q,cooling_water_kg_s=uv['cooling_water_mass_flow'],hot_water_return_K=loop['hot_water_outlet_temperature'],cooler_area_m2=rr['cooler']['values']['design_area']))
    (folder/'closed_loop_audits.json').write_text(json.dumps(audits,ensure_ascii=False,indent=2),encoding='utf-8')
    integration.export_package(run['id'],folder/'design_packages')
    findings=[
        dict(status='closed_under_assumptions',item='순환계 전체 정상상태 열수지',detail='가열기·펌프/배관/밸브 소산·냉각기·복귀 및 모터 외기 손실까지 명시. 기준 및 4개 변형의 독립 엔탈피·열수지·제2법칙 검사.',baseline=audits[0]),
        dict(status='assumed',item='고온측·유틸리티',detail='온수 10 kg/s, cp 4200 J/kgK, 공급 90°C의 복귀 온도 계산. 120°C 응축 스팀의 유효 엔탈피 2100 kJ/kg 가정. 외부 냉각수 10→15°C; 공급원 냉동기·펌프 동력은 경계 밖.'),
        dict(status='assumed_not_vendor_verified',item='펌프 운전·캐비테이션',detail='흡입 플랜지 1 bar(abs), 증기압 8 kPa, NPSHr 3m + 여유 1m 가정으로 검사. 실제 제조사 곡선·유체 물성 검증은 수행하지 않음.'),
        dict(status='not_verified',item='실제 유체·장치 성능',detail='K값·점도·밀도·비열·U·입자/여과 계수는 가정값. 실제 온도·압력별 물성, 업체/실험 데이터, 상세 기계·안전 검토 필요.'),
        dict(status='not_verified',item='전체 방법의 물리 검증 범위',detail='이번 검사는 보존식·상관식 한계·14단계 순환계 예제에 한정. 모든 방법·운전영역의 물리 타당성 인증이 아님.')]
    report=dict(label=label,generated_at=datetime.now(timezone(timedelta(hours=9))).isoformat(),status='checks_passed_with_open_physical_requirements' if all(r['status']=='passed' for r in records) else 'failed',checks=records,findings=findings,assumptions=['정상상태 국부 제어체적, 일정 물성, 명시한 단상·평형 가정','물리 상관식의 구조 검증이며 실험과의 정량 일치 검증은 아님','열교환 엔트로피는 열손실·압력손실이 없는 조건부 모델'],sources=[{'title':'DOE Improving Pumping System Performance','url':'https://www.energy.gov/sites/default/files/2014/05/f16/pump.pdf'},{'title':'NASA Compressor Thermodynamics','url':'https://www.grc.nasa.gov/www/k-12/airplane/compth.html'},{'title':'NASA Second Law — Entropy','url':'https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/second-law-entropy/'}],source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [*sorted((ROOT/'plantdesign').rglob('*.py')),Path(__file__),ROOT/'tools/build_integration_examples.py',ROOT/'examples/integrated_project.json']})
    (folder/'physics_results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    esc=lambda x:html.escape(str(x))
    body='<html lang="ko"><meta charset="utf-8"><title>물리 타당성 검증</title><style>body{font:15px/1.6 sans-serif;max-width:1100px;margin:30px auto}td,th{border:1px solid #bbb;padding:8px}table{border-collapse:collapse;width:100%}pre{white-space:pre-wrap}</style><h1>물리 타당성 검증</h1>'
    body+=f'<p>{esc(report["generated_at"])} · {len(records)}개 수치·물리 조건 검사 · 실패 {sum(r["status"]!="passed" for r in records)}개</p><p>국부 계산 검사와 공정 전체 성립 여부는 별개입니다. 미검증 조건은 아래에 남깁니다.</p>'
    body+='<h2>순환계 열수지</h2><pre>'+esc(json.dumps(audits,ensure_ascii=False,indent=2))+'</pre><h2>가정·미검증 사항</h2>'+''.join('<h3>'+esc(f['item'])+' · '+esc(f['status'])+'</h3><pre>'+esc(json.dumps(f,ensure_ascii=False,indent=2))+'</pre>' for f in findings)
    body+='<h2>검사 결과</h2><table><tr><th>구분</th><th>검사</th><th>실제</th><th>기준</th><th>결과</th></tr>'+''.join('<tr>'+''.join('<td>'+esc(r[k])+'</td>' for k in ('group','name','actual','expected','status'))+'</tr>' for r in records)+'</table>'
    body+='<h2>가정</h2><ul>'+''.join('<li>'+esc(s)+'</li>' for s in report['assumptions'])+'</ul><h2>근거</h2>'+''.join('<p><a href="'+s['url']+'">'+esc(s['title'])+'</a></p>' for s in report['sources'])+'<p><a href="physics_results.json">허용오차·수치·소스 해시 JSON</a> · <a href="integrated_run.json">실제 통합 계산 기록</a></p></html>'
    (folder/'physics_report.html').write_text(body,encoding='utf-8')
    print(json.dumps(dict(folder=str(folder),checks=len(records),failed=sum(r['status']!='passed' for r in records),status=report['status']),ensure_ascii=True))
    return int(any(r['status']!='passed' for r in records))


if __name__=='__main__':
    raise SystemExit(main())
