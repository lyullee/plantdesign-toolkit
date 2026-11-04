"""Real native fixed-process -> correlated uncertainty, independent economic/environment checks."""
import argparse
import json
import math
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
    p=argparse.ArgumentParser();p.add_argument('--native-folder',required=True);p.add_argument('--label',required=True);args=p.parse_args()
    if not args.label.replace('_','').isalnum():p.error('invalid label')
    folder=ROOT/'output/verification'/args.label;folder.mkdir(exist_ok=False)
    native=Path(args.native_folder);assert json.loads((native/'results.json').read_text(encoding='utf-8'))['status']=='passed'
    study=json.loads((native/'study.json').read_text(encoding='utf-8'));db=Database(native/'process.sqlite3');db.initialize();service=DesignService(db);integration=IntegrationService(service);wb=DwsimWorkbench(service,integration)
    basis=json.loads((ROOT/'plantdesign/assessment_basis.json').read_text(encoding='utf-8'));options=json.loads((ROOT/'plantdesign/assessment_risk.json').read_text(encoding='utf-8'))
    plan=create_plan(wb,study['id'],basis,options);run=integration.run(plan['plan_id'],{});assert run['status']=='succeeded';again=integration.run(plan['plan_id'],{});assert again['summary']['reused_count']==5
    checks=[];common=None
    def close(name,actual,expected):
        passed=math.isclose(actual,expected,rel_tol=1e-9,abs_tol=1e-7);checks.append(dict(name=name,actual=actual,expected=expected,passed=passed));assert passed,checks[-1]
    for row in run['workflow']['runs']:
        index=int(row['step_id'].split('_')[1]);item=study['results']['items'][index];v=row['result']['values'];metrics=item['snapshot']['values'];assert item['snapshot']['engine']['mode']=='automation'
        if common is not None:assert common==v['input_samples']
        common=v['input_samples'];q=lambda key,dim:to_si(metrics[key],dim,key)
        steam=q('reboiler_duty','power')/2100000*8000*3600;electric=(q('electric_power','power')+5000)*8;hot=q('hot_water_duty','power')*8000*3600/1e9
        feed=q('feed_mass','mass_flow')*8000*3600;water=q('condenser_duty','power')/42000*.02/1000*8000*3600;waste=q('bottoms_mass','mass_flow')*8000*3600
        revenue=(q('gas_mass','mass_flow')*.7+q('liquid_mass','mass_flow')*.6)*8000*3600
        capacities=[q('shaft_power','power'),q('engine_area','area'),q('feed_mass','mass_flow'),q('distillate_mass','mass_flow')]
        capital=sum(cost*(size/reference)**.6 for cost,size,reference in zip([5000,15000,200000,20000],capacities,[1000,5,1.3838832,.71]))*3*1.15
        for j,(draw,outcome) in enumerate(zip(v['input_samples'],v['outcomes'])):
            co2=steam*draw['emission_factors.steam.value']+electric*.4+hot*60
            cost=feed*draw['feed_price_per_kg.value']+steam*draw['steam_price_per_kg.value']+electric*.12+hot*10+water+waste*.03+100000+co2*.03
            profit=revenue-cost;cash=profit-max(profit-capital/10,0)*.2;npv=-capital-100000+sum((cash+(100000 if year==10 else 0))/1.08**year for year in range(1,11))
            prefix=item['name']+'/'+str(j)
            close(prefix+'/CO2e',outcome['annual_CO2e'],co2);close(prefix+'/OPEX',outcome['annual_operating_cost'],cost);close(prefix+'/NPV',outcome['npv'],npv)
    (folder/'results.json').write_text(json.dumps(dict(status='passed',checks=checks,native_conditions=5,samples_per_condition=options['samples'],common_draws_verified=True,reused_count=5,study_id=study['id'],plan_id=plan['plan_id'],run_id=run['id']),ensure_ascii=False,indent=2),encoding='utf-8')
    (folder/'risk_run.json').write_text(json.dumps(run,ensure_ascii=False,indent=2),encoding='utf-8')
    from plantdesign.reports import render
    (folder/'report.html').write_text(render(service,[r['id'] for r in run['workflow']['runs']],title='실제 DWSIM 5조건 상관 불확실성 검증'),encoding='utf-8')
    print(json.dumps(dict(status='passed',checks=len(checks),native_conditions=5,samples_per_condition=options['samples'],reused_count=5)))


if __name__=='__main__':main()
