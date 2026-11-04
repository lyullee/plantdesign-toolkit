"""Assess and independently check all real native scenarios in an acceptance DB."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from plantdesign.database import Database
from plantdesign.service import DesignService
from plantdesign.integration import IntegrationService
from plantdesign.dwsim_workbench import DwsimWorkbench
from plantdesign.process_assessment import create_plan
from plantdesign.units import to_si


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--native-folder',required=True);parser.add_argument('--label',required=True);args=parser.parse_args()
    if not args.label.replace('_','').replace('-','').isalnum():parser.error('invalid label')
    folder=ROOT/'output/verification'/args.label;folder.mkdir(exist_ok=False)
    native=Path(args.native_folder);study=json.loads((native/'study.json').read_text(encoding='utf-8'))
    acceptance=json.loads((native/'results.json').read_text(encoding='utf-8'));assert acceptance['status']=='passed'
    db=Database(native/'process.sqlite3');db.initialize();service=DesignService(db);integration=IntegrationService(service);manager=DwsimWorkbench(service,integration)
    basis=json.loads((ROOT/'plantdesign/assessment_basis.json').read_text(encoding='utf-8'))
    plan=create_plan(manager,study['id'],basis);run=integration.run(plan['plan_id'],{});assert run['status']=='succeeded';repeat=integration.run(plan['plan_id'],{});assert repeat['summary']['reused_count']==5
    checks=[]
    def close(name,a,b):
        passed=abs(a-b)<=max(1e-8,abs(b)*1e-9);checks.append(dict(name=name,actual=a,expected=b,passed=passed));assert passed,checks[-1]
    for row in run['workflow']['runs']:
        index=int(row['step_id'].split('_')[1]);item=study['results']['items'][index];assert item['snapshot']['engine']['mode']=='automation'
        m=item['snapshot']['values'];v=row['result']['values'];prefix=item['name']+' / '
        q=lambda key,dim:to_si(m[key],dim,key)
        steam=q('reboiler_duty','power')/2100000*8000*3600;electric=(q('electric_power','power')+5000)*8000/1000;hot=q('hot_water_duty','power')*8000*3600/1e9
        close(prefix+'steam cost',v['annual_cost_breakdown']['steam'],steam*.025)
        close(prefix+'electricity cost',v['annual_cost_breakdown']['electricity'],electric*.12)
        close(prefix+'hot utility cost',v['annual_cost_breakdown']['hot_water'],hot*10)
        close(prefix+'purchased energy CO2e',v['annual_CO2e'],steam*.15+electric*.4+hot*60)
        close(prefix+'withdrawal versus circulation',v['annual_water_withdrawal'],q('condenser_duty','power')/(4200*10)*.02/1000*8000*3600)
        close(prefix+'product mass',v['annual_product_mass'],(q('gas_mass','mass_flow')+q('liquid_mass','mass_flow'))*8000*3600)
        close(prefix+'wastewater mass',v['annual_waste_mass'],q('bottoms_mass','mass_flow')*8000*3600)
        close(prefix+'no automatic gas-product vent',v['annual_air_mass'],0)
        depreciation=v['initial_capital']/10;cash=v['annual_revenue']-v['annual_operating_cost'];annual=cash-max(cash-depreciation,0)*.2
        expected=-v['initial_capital']-100000+sum((annual+(100000 if year==10 else 0))/(1.08**year) for year in range(1,11))
        close(prefix+'independent discounted cashflow NPV',v['npv'],expected)
        close(prefix+'cost breakdown',v['annual_operating_cost'],sum(v['annual_cost_breakdown'].values()))
    (folder/'assessment.json').write_text(json.dumps(dict(plan=plan,run=run),ensure_ascii=False,indent=2),encoding='utf-8')
    package=integration.export_package(run['id'],folder/'packages')
    (folder/'results.json').write_text(json.dumps(dict(status='passed',real_native_scenarios=5,checks=checks,reused_count=repeat['summary']['reused_count'],study_id=study['id'],plan_id=plan['plan_id'],run_id=run['id'],package=package,
        source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [*sorted((ROOT/'plantdesign').rglob('*.py')),ROOT/'plantdesign/assessment_basis.json',Path(__file__)]}),ensure_ascii=False,indent=2),encoding='utf-8')
    from plantdesign.reports import render
    from plantdesign.process_assessment import report
    (folder/'report.html').write_text(report(service,run['id']),encoding='utf-8')
    (folder/'calculations.html').write_text(render(service,[r['id'] for r in run['workflow']['runs']],title='실제 DWSIM 5조건 경제성·환경성 검증'),encoding='utf-8')
    print(json.dumps(dict(status='passed',checks=len(checks),native_scenarios=5,reused_count=5),ensure_ascii=True))


if __name__=='__main__':main()
