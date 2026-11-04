"""Actual DWSIM engine checks for all four equipment presets, separate from contract mocks."""
import argparse
import hashlib
import html
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from plantdesign.database import Database
from plantdesign.service import DesignService
from plantdesign.integration import IntegrationService
from plantdesign.dwsim_workbench import DwsimWorkbench,presets
from plantdesign.units import to_si


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--label',required=True);args=parser.parse_args()
    if not args.label.replace('_','').replace('-','').isalnum():parser.error('invalid label')
    folder=ROOT/'output/verification'/args.label;folder.mkdir(parents=True,exist_ok=False)
    db=Database(folder/'live.sqlite3');db.initialize();s=DesignService(db);integration=IntegrationService(s);manager=DwsimWorkbench(s,integration)
    project=s.create_resource('projects',{'name':'DWSIM equipment acceptance'})
    case=s.create_resource('cases',{'name':'Explicit assumed samples','project_id':project['id']})
    studies=[];checks=[]
    def check(name,actual,expected,rel=1e-8,abs_tol=1e-8):
        good=math.isclose(actual,expected,rel_tol=rel,abs_tol=abs_tol)
        checks.append({'name':name,'actual':actual,'expected':expected,'relative_tolerance':rel,'absolute_tolerance':abs_tol,'passed':good})
        if not good:raise AssertionError(checks[-1])
    for preset in presets():
        control=preset['controls'][0];key=control['key'];default=control['default'];unit=default['unit']
        scenarios=[{'name':'flow_plus_10','controls':{key:{'value':default['value']*1.1,'unit':unit}}},
                   {'name':'invalid_negative_flow','controls':{key:{'value':-1,'unit':unit}}}]
        study=manager.submit({'case_id':case['id'],'preset_id':preset['id'],'scenarios':scenarios},start=False)
        manager.execute(study['id']);study=db.get('dwsim_study',study['id'])
        assert study['status']=='partial',study
        assert [i['status'] for i in study['results']['items']]==['succeeded','succeeded','invalid'],study
        for index,item in enumerate(study['results']['items'][:2]):
            values=item['metrics'];q=lambda key,dim:to_si(values[key],dim,key)
            kind=preset['id'];prefix=kind+'/'+item['name']
            if kind=='pump':
                check(prefix+'/shaft power handoff',q('design_shaft_power','power'),q('shaft_power','power'))
                check(prefix+'/mass balance',q('mass_balance_residual','mass_flow'),0)
            elif kind=='exchanger':
                heat=q('heat_duty','power');residual=q('energy_balance_residual','power')
                check(prefix+'/enthalpy balance relative residual',residual/heat,0,abs_tol=1e-5)
                a=q('hot_in_temperature','temperature')-q('cold_out_temperature','temperature')
                b=q('hot_out_temperature','temperature')-q('cold_in_temperature','temperature')
                lmtd=(a-b)/math.log(a/b) if a!=b else a
                area=heat/(q('overall_coefficient','heat_transfer_coefficient')*q('correction_factor','dimensionless')*lmtd)
                check(prefix+'/manual LMTD area',q('design_required_area','area'),area)
                check(prefix+'/native area comparison',q('design_required_area','area'),q('engine_area','area'),rel=.005)
            elif kind=='distillation':
                check(prefix+'/mass balance relative residual',q('mass_balance_residual','mass_flow')/q('feed_mass','mass_flow'),0,abs_tol=1e-5)
                check(prefix+'/energy balance relative residual',q('energy_balance_residual','power')/q('reboiler_duty','power'),0,abs_tol=1e-5)
                check(prefix+'/steam hand calculation',q('design_steam_mass_flow','mass_flow'),q('reboiler_duty','power')/2100000)
                assert 0<q('methanol_purity','dimensionless')<1
            elif kind=='separator':
                check(prefix+'/mass balance relative residual',q('mass_balance_residual','mass_flow')/q('feed_mass','mass_flow'),0,abs_tol=1e-5)
                check(prefix+'/buffer hand calculation',q('design_total_gross_volume','volume'),q('oil_volume_flow','volume_flow')*600/.8)
                assert 0<=q('gas_mass_fraction','dimensionless')<=1
            plan=manager.plan(study['id'],index);first=integration.run(plan['id'],{});again=integration.run(plan['id'],{})
            assert first['status']=='succeeded' and again['summary']['reused_count']==1
        if preset['id']=='distillation':
            items=study['results']['items'];assert items[0]['metrics']['methanol_purity']!=items[1]['metrics']['methanol_purity']
        (folder/(preset['id']+'.html')).write_text(manager.report(study['id']),encoding='utf-8')
        studies.append(study);print(preset['id']+': baseline + flow variant + invalid branch + plans/reuse passed',flush=True)
    source=[*sorted((ROOT/'plantdesign').rglob('*.py')),ROOT/'plantdesign/dwsim_presets.json',*sorted((ROOT/'plantdesign/models').glob('*')),Path(__file__)]
    report={'status':'passed','checks':checks,'studies':studies,'actual_native_solves':8,
            'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source},
            'limits':['Assumed sample models only; not vendor or site acceptance.','Methanol column uses the source sample Raoult ideal solution package, not a validated nonideal model.',
                      'LMTD design area and DWSIM exchanger rating differ by about 0.1% in this sample; comparison tolerance 0.5%.',
                      'Mass/energy residual checks use 1e-5 relative tolerance; numerical convergence is not exact conservation.']}
    (folder/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    esc=lambda v:html.escape(str(v))
    body='<html lang="ko"><meta charset="utf-8"><title>DWSIM 장치 확장 실제 엔진 검증</title><style>body{font:16px/1.6 sans-serif;max-width:1100px;margin:30px auto;padding:0 20px}table{border-collapse:collapse}th,td{border:1px solid #bbb;padding:7px}</style><h1>DWSIM 장치 확장 · 실제 엔진 검증 통과</h1><p>4개 장치 × 기준·유량 10% 증가 = 실제 엔진 8회 실행. 음수 입력 4건은 엔진 호출 전에 거부. 결과별 기존 모듈·통합 계획 실행 및 재사용 확인.</p><ul>'
    body+=''.join('<li><a href="'+p['id']+'.html">'+esc(p['name'])+' 결과·비교·보고서</a></li>' for p in presets())+'</ul><table><tr><th>검사</th><th>실제</th><th>기준</th><th>상대 허용오차</th><th>절대 허용오차</th></tr>'
    body+=''.join('<tr>'+''.join('<td>'+esc(c[k])+'</td>' for k in ('name','actual','expected','relative_tolerance','absolute_tolerance'))+'</tr>' for c in checks)+'</table><h2>가정·한계</h2><ul>'+''.join('<li>'+esc(s)+'</li>' for s in report['limits'])+'</ul><a href="results.json">엔진 입력·결과·가정·출처·소스 해시</a></html>'
    (folder/'report.html').write_text(body,encoding='utf-8')
    print(json.dumps({'status':'passed','checks':len(checks),'actual_native_solves':8,'folder':str(folder)},ensure_ascii=True))


if __name__=='__main__':main()
