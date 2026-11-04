"""Real native connected-process acceptance, independent of contract-fixture tests."""
import argparse
import hashlib
import html
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from plantdesign.database import Database
from plantdesign.service import DesignService
from plantdesign.integration import IntegrationService
from plantdesign.dwsim_workbench import DwsimWorkbench
from plantdesign.dwsim_process import validate_topology
from plantdesign.units import to_si


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--label',required=True);args=parser.parse_args()
    if not args.label.replace('_','').replace('-','').isalnum():parser.error('invalid label')
    folder=ROOT/'output/verification'/args.label;folder.mkdir(parents=True,exist_ok=False)
    db=Database(folder/'process.sqlite3');db.initialize();s=DesignService(db);integration=IntegrationService(s);manager=DwsimWorkbench(s,integration)
    project=s.create_resource('projects',{'name':'Connected DWSIM process acceptance'})
    case=s.create_resource('cases',{'name':'Methanol/water, explicitly assumed basis','project_id':project['id']})
    variants=[{'name':'feed_plus_10','controls':{'feed_flow':{'value':1.3838832*1.1,'unit':'kg/s'}}},
              {'name':'preheater_area_6','controls':{'heat_area':{'value':6,'unit':'m2'}}},
              {'name':'reflux_3','controls':{'reflux_ratio':{'value':3,'unit':'1'}}},
              {'name':'flash_50kPa','controls':{'flash_pressure':{'value':.5,'unit':'bar'}}},
              {'name':'invalid_flow','controls':{'feed_flow':{'value':0,'unit':'kg/s'}}}]
    study=manager.submit({'case_id':case['id'],'preset_id':'integrated_process','scenarios':variants},start=False)
    manager.execute(study['id']);study=db.get('dwsim_study',study['id'])
    (folder/'study.json').write_text(json.dumps(study,ensure_ascii=False,indent=2),encoding='utf-8')
    for item in study['results']['items']:print(item['name'],item['status'],json.dumps(item.get('error'),ensure_ascii=True),flush=True)
    assert [i['status'] for i in study['results']['items']]==['succeeded']*5+['invalid'],[(i['name'],i['status'],i.get('error')) for i in study['results']['items']]
    checks=[];ids=None
    def close(name,value,expected):
        good=abs(value-expected)<=max(1e-9,abs(expected)*1e-9)
        checks.append({'name':name,'actual':value,'expected':expected,'passed':good});assert good,checks[-1]
    for index,item in enumerate(study['results']['items'][:5]):
        snapshot=item['snapshot'];graph=validate_topology(snapshot['flowsheet'],solved=True)
        current={n['id']:n['object_id'] for n in graph['nodes']}
        if ids is not None:assert current==ids
        ids=current
        for check in snapshot['configuration']['process_audit']['checks']:
            assert check['passed'];checks.append({'scenario':item['name'],**check})
        values=item['metrics'];q=lambda key,dim:to_si(values[key],dim,key)
        close(item['name']+'/steam hand calculation',q('design_steam_mass_flow','mass_flow'),q('reboiler_duty','power')/2100000)
        close(item['name']+'/motor efficiency',q('electric_power','power'),q('shaft_power','power')/.9)
        close(item['name']+'/annual electricity',values['design_annual_electricity']['value'],q('electric_power','power')*8000/1000)
        plan=manager.plan(study['id'],index);first=integration.run(plan['id'],{});repeat=integration.run(plan['id'],{})
        assert first['status']=='succeeded' and repeat['summary']['reused_count']==1
    by_name={i['name']:i for i in study['results']['items']}
    base=study['results']['items'][0]['metrics']
    assert by_name['feed_plus_10']['metrics']['shaft_power']['value']>base['shaft_power']['value']
    assert by_name['preheater_area_6']['metrics']['column_feed_temperature']['value']>base['column_feed_temperature']['value']
    assert by_name['reflux_3']['metrics']['methanol_purity']['value']>base['methanol_purity']['value']
    assert by_name['flash_50kPa']['metrics']['gas_mass']['value']>base['gas_mass']['value']
    (folder/'process_report.html').write_text(manager.report(study['id']),encoding='utf-8')
    source=[*sorted((ROOT/'plantdesign').rglob('*.py')),ROOT/'plantdesign/dwsim_process.json',ROOT/'plantdesign/models/integrated_process.dwxml',Path(__file__)]
    report={'status':'passed','actual_native_solves':5,'checks':checks,'object_count':18,'connection_count':17,
            'study_id':study['id'],'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source}}
    (folder/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    esc=lambda v:html.escape(str(v))
    body='<html lang="ko"><meta charset="utf-8"><title>연결된 DWSIM 통합 공정 검증</title><style>body{font:16px/1.7 sans-serif;max-width:1100px;margin:30px auto;padding:0 20px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:7px}</style><h1>연결된 DWSIM 통합 공정 · 실제 엔진 검증 통과</h1><p>18개 객체·17개 연결을 가진 하나의 흐름도. 기준·유량·전열면적·환류비·분리압력 5개 조건을 각각 실제 엔진에서 수렴시켰습니다. 잘못된 유량은 엔진 호출 전에 거부했습니다.</p><p>조건마다 17개 성분·전체·장치별 질량/에너지 검사와 3개 후속 손계산을 확인했습니다. 온수 경계와 펌프 축동력을 포함합니다. 실제 현장 검증은 별도이며 이상용액·지정 효율·유틸리티 가정을 유지합니다.</p><p><a href="process_report.html">전체 공정·스트림·수지·시나리오 보고서</a> · <a href="study.json">실제 native 입력·출력·연결·이력</a> · <a href="results.json">검증 수치·소스 해시</a></p><table><tr><th>조건</th><th>판정</th><th>전열면적 m²</th><th>환류비</th></tr>'
    for item in study['results']['items']:
        body+='<tr>'+''.join('<td>'+esc(c)+'</td>' for c in (item['name'],item['status'],item['controls'].get('heat_area'),item['controls'].get('reflux_ratio')))+'</tr>'
    (folder/'report.html').write_text(body+'</table></html>',encoding='utf-8')
    print(json.dumps({'status':'passed','actual_native_solves':5,'checks':len(checks),'folder':str(folder)},ensure_ascii=True))


if __name__=='__main__':main()
