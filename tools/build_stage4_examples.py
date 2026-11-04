"""Explicit assumed examples for the five 0.9 refinements."""
import copy
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def samples():
    note='고도화 검증용 가정값. 실측 속도상수·열전달·시장 분포·상관 자료 아님.'
    prior=json.loads((ROOT/'examples/stage3/assessment_process.json').read_text(encoding='utf-8'))
    risk=dict(distributions={'feed_price_per_kg.value':dict(distribution='uniform',minimum=.18,maximum=.22),
        'steam_price_per_kg.value':dict(distribution='triangular',minimum=.02,mode=.025,maximum=.03),
        'emission_factors.steam.value':dict(distribution='uniform',minimum=.12,maximum=.18)},latent_correlation=[[1,.5,0],[.5,1,.3],[0,.3,1]],samples=40,seed=42,uncertainty_source=note)
    hx=dict(arrangement='countercurrent',hot_inlet_temperature=400,cold_inlet_temperature=300,hot_mass_flow=1,cold_mass_flow=1,hot_heat_capacity=1000,cold_heat_capacity=1000,
        clean_overall_coefficient=100,total_fouling_resistance_m2_K_W=.001,area=10,coefficient_source=note)
    return {
        'thermal.pinch_segmented':dict(minimum_approach=10,streams=[dict(name='hot',kind='hot',data_source=note,segments=[dict(inlet_temperature=400,outlet_temperature=350,heat_capacity_flow_W_K=100),dict(inlet_temperature=350,outlet_temperature=300,heat_capacity_flow_W_K=200)],latent_loads=[dict(temperature=350,heat_duty=1000)]),dict(name='cold',kind='cold',data_source=note,segments=[dict(inlet_temperature=290,outlet_temperature=340,heat_capacity_flow_W_K=200),dict(inlet_temperature=340,outlet_temperature=390,heat_capacity_flow_W_K=100)],latent_loads=[dict(temperature=340,heat_duty=1000)])]),
        'thermal.exchanger_rating':hx,
        'reactor.nonisothermal':dict(reactor_type='PFR',inlet_concentration_mol_m3=100,inlet_temperature=300,reference_temperature=300,reference_rate_constant_SI=.1,activation_energy_J_mol=50000,reaction_order=1,reaction_enthalpy_J_mol=-10000,volumetric_heat_capacity_J_m3_K=4000000,volumetric_heat_transfer_W_m3_K=1000,coolant_temperature=290,kinetics_and_heat_transfer_source=note,minimum_valid_temperature=280,maximum_valid_temperature=360,active_volume=.1,volume_flow=.01),
        'design.multivariable':dict(method='thermal.exchanger_rating',base_inputs=hx,variables={'area':[5,10,15],'total_fouling_resistance_m2_K_W':[0,.001,.002]},objective='heat_duty',direction='max',constraints={'cold_outlet_temperature':{'maximum':360}}),
        'assessment.risk':dict(process_metrics=prior['process_metrics'],basis=prior['basis'],process_source='가정 공정량; 실제 스냅샷 평가는 별도 DB 연결',**risk)},risk


def main():
    from plantdesign.registry import calculate,METHODS
    values,risk=samples();(ROOT/'examples/stage4').mkdir(exist_ok=True)
    for slug,data in values.items():
        calculate(slug,data);(ROOT/'examples/stage4'/(slug.replace('.','_')+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (ROOT/'plantdesign/assessment_risk.json').write_text(json.dumps(risk,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    path=ROOT/'plantdesign/api_examples.json';ui=json.loads(path.read_text(encoding='utf-8'));ui['methods'].update(values);path.write_text(json.dumps(ui,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    path=ROOT/'examples/integrated_all_modules.json';all_data=json.loads(path.read_text(encoding='utf-8'));known={s['method'] for s in all_data['plan']['steps']}
    for slug,data in values.items():
        if slug not in known:all_data['plan']['steps'].append(dict(id='stage4_'+slug.replace('.','_'),method=slug,inputs=data))
    all_data['project']['name']=str(len(METHODS))+'개 계산 방법 연결 검증';all_data['plan']['name']=str(len(METHODS))+'개 방법 실행 패키지';path.write_text(json.dumps(all_data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('Validated',len(values),'refinements, total',len(METHODS))


if __name__=='__main__':main()
