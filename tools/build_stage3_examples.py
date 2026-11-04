"""Reproducible, explicitly assumed independent examples for source-catalog extensions."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def samples():
    note='사용자 검토용 가정 예제. 실제 견적·배출계수·현장 성능 데이터 아님.'
    financial=dict(currency='USD',project_years=10,initial_capital=1000000,annual_revenue=400000,annual_operating_cost=200000,discount_rate=.08)
    basis=dict(currency='USD',annual_operating_hours=8000,project_years=10,discount_rate=.08,tax_rate=.2,cost_and_factor_source=note,basis_date='2026-11-04',
        steam_specific_energy={'value':2100,'unit':'kJ/kg'},cooling_water_heat_capacity=4200,cooling_water_temperature_rise=10,auxiliary_electric_power={'value':5,'unit':'kW'},
        cooling_water_makeup_fraction=.02,water_density=1000,water_consumption_fraction=.5,steam_price_per_kg={'value':.025,'unit':'USD/kg'},electricity_price_per_kWh={'value':.12,'unit':'USD/kWh'},
        hot_water_price_per_GJ={'value':10,'unit':'USD/GJ'},makeup_water_price_per_m3={'value':1,'unit':'USD/m3'},feed_price_per_kg={'value':.2,'unit':'USD/kg'},waste_treatment_price_per_kg={'value':.03,'unit':'USD/kg'},
        annual_fixed_operating_cost={'value':100000,'unit':'USD/year'},working_capital=100000,installed_cost_factor=3,contingency_fraction=.15,carbon_price_per_tonne={'value':30,'unit':'USD/tCO2e'},
        equipment_costs=[dict(tag=tag,capacity_metric=key,capacity_dimension=dimension,reference_capacity={'value':size,'unit':unit},reference_cost=cost,scaling_exponent=.6,quote_source=note) for tag,key,dimension,size,unit,cost in
            [('P-101','shaft_power','power',1000,'W',5000),('E-101','engine_area','area',5,'m2',15000),('T-101','feed_mass','mass_flow',1.3838832,'kg/s',200000),('S-101','distillate_mass','mass_flow',.71,'kg/s',20000)]],
        stream_disposition={'GAS':dict(product=1,air=0,wastewater=0,solid=0,recycle=0),'LIQUID':dict(product=1,air=0,wastewater=0,solid=0,recycle=0),'BOTTOMS':dict(product=0,air=0,wastewater=1,solid=0,recycle=0)},
        product_price_per_kg={tag:{'value':price,'unit':'USD/kg'} for tag,price in [('GAS',.7),('LIQUID',.6),('BOTTOMS',0)]},minimum_methanol_mass_fraction={'GAS':0,'LIQUID':0,'BOTTOMS':0},
        emission_factors={'electricity':dict(value=.4,unit='kgCO2e/kWh',source=note),'steam':dict(value=.15,unit='kgCO2e/kg',source=note),'hot_water':dict(value=60,unit='kgCO2e/GJ',source=note)},additional_emission_activities=[])
    metrics=json.loads((ROOT/'tests/fixtures/dwsim_process.json').read_text(encoding='utf-8'))['values']
    metrics.update(reboiler_duty={'value':abs(metrics['reboiler_raw']['value']),'unit':metrics['reboiler_raw']['unit']},condenser_duty=metrics['condenser_raw'],electric_power={'value':metrics['shaft_power']['value']/.9,'unit':metrics['shaft_power']['unit']},hot_water_duty={'value':134945.6,'unit':'W'})
    result={
      'thermal.pinch':dict(minimum_approach=10,streams=[dict(name='hot',inlet_temperature=400,outlet_temperature=300,heat_capacity_flow_W_K=100),dict(name='cold',inlet_temperature=290,outlet_temperature=390,heat_capacity_flow_W_K=100)]),
      'process.routes':dict(weights={'cost':dict(weight=.5,direction='min'),'CO2':dict(weight=.5,direction='min',limit=200)},alternatives=[dict(name='A',metrics=dict(cost=100,CO2=150)),dict(name='B',metrics=dict(cost=120,CO2=100))]),
      'vessel.preliminary':dict(design_pressure_difference=1e6,inside_diameter=1,straight_length=3,allowable_stress=1e8,joint_efficiency=.85,corrosion_allowance=.002,minimum_fabrication_thickness=.005,material_density=7850,code_basis='문헌 예비 내압식; 실제 코드 검토 별도',code_edition='Towler/Sinnott 2판 2013; 인증 규격 아님',stress_source=note),
      'reactor.ideal':dict(reactor_type='CSTR',inlet_concentration_mol_m3=100,rate_constant_SI=.1,reaction_order=1,conversion=.5,kinetics_source=note,volume_flow=.01,reaction_enthalpy_J_mol=-10000),
      'separator.gravity':dict(mode='vapor_liquid',continuous_volume_flow=.1,light_density=2,heavy_density=1000,residence_time=120,working_fraction=.7,souders_brown_coefficient=.1,liquid_volume_flow=.001),
      'separation.adsorption':dict(solute_mass_flow=.001,adsorption_time=3600,langmuir_capacity_kg_kg=.2,langmuir_affinity_m3_kg=1,feed_concentration_kg_m3=1,regeneration_concentration_kg_m3=0,bed_utilization=.8,bulk_density=500,performance_source=note),
      'separation.membrane':dict(feed_volume_flow=.01,water_recovery=.5,solute_rejection=.9,feed_concentration_kg_m3=1,hydraulic_permeability_m_Pa_s=1e-10,pressure_difference=2e5,osmotic_pressure_difference=1e5,performance_source=note),
      'separation.ion_exchange':dict(volume_flow=.001,ionic_load_eq_m3=2,service_time=3600,resin_capacity_eq_m3=1000,capacity_utilization=.8,regenerant_kg_per_eq=.1,performance_source=note),
      'separation.crystallization':dict(feed_mass_flow=10,feed_solute_fraction=.3,solubility_kg_per_kg_solvent=.2,solvent_evaporated_fraction=0,solubility_source=note),
      'design.optimize':dict(method='reactor.ideal',base_inputs=dict(reactor_type='CSTR',inlet_concentration_mol_m3=100,rate_constant_SI=.1,reaction_order=1,kinetics_source=note,volume_flow=.01),variable='conversion',objective='active_volume',direction='min',lower=.2,upper=.8,grid_points=7,constraints={'exit_concentration_mol_m3':{'maximum':60}}),
      'economics.uncertainty':dict(base_inputs=financial,samples=100,seed=42,distributions={'annual_revenue':dict(distribution='triangular',minimum=300000,mode=400000,maximum=500000)}),
      'safety.hazop_fmea':dict(node_tags=['T-101'],reviews=[dict(id='R1',node='T-101',deviation='고압',cause='응축 냉각 상실',consequence='용기 과압',severity=8,occurrence=3,detection=4,safeguards=['압력 알람'],recommendation='방출 시나리오 전문 검토',owner='공정 검토자',status='open')]),
      'safety.relief':dict(fluid_model='ideal_gas',relief_mass_flow=1,relieving_absolute_pressure=300000,back_absolute_pressure=100000,discharge_coefficient=.8,combined_correction=1,scenario='사용자 지정 정상 단상 방출 부하',code_basis='일반 단상 오리피스 식; 인증 아님',code_edition='교재 2013 예비 모델',coefficient_source=note,heat_capacity_ratio=1.4,molar_mass=.02897,temperature=300),
      'environment.inventory':dict(annual_operating_hours=8000,boundary='예시 지정 경계',inventory_source=note,streams=[dict(tag='product',mass_flow=1,disposition=dict(product=.9,air=0,wastewater=.1,solid=0,recycle=0),pollutant_mass_fractions={'methanol':.01})],activities=[dict(name='purchased electricity',scope='scope2',annual_quantity=1000,activity_unit='kWh',kg_CO2e_per_unit=.4,factor_source=note)],water_withdrawal_flow=.001,water_consumption_fraction=.5),
      'layout.review':dict(equipment=[dict(tag='A',x=0,y=0,footprint_radius=1),dict(tag='B',x=10,y=0,footprint_radius=1)],connections=[{'from':'A','to':'B','required_clearance':5,'clearance_basis':note}]),
      'properties.interpolate':dict(temperature=310,property_unit='kg/m3',source=note,points=[dict(temperature=300,value=1000),dict(temperature=320,value=980)]),
      'pump.operating_point':dict(static_head=10,system_resistance_s2_m5=100000,density=1000,pump_efficiency=.8,curve_source=note,curve=[dict(volume_flow=0,head=30),dict(volume_flow=.02,head=10)]),
      'utilities.inventory':dict(annual_operating_hours=8000,consumers=[dict(tag='P1',utility='electricity',dimension='power',demand={'value':1,'unit':'kW'}),dict(tag='N1',utility='nitrogen',dimension='mass_flow',demand=.01)]),
      'hydraulics.economic':dict(hydraulic_inputs=dict(volume_flow=.001,density=1000,viscosity=.001,length=100,roughness=.00001),currency='USD',pump_efficiency=.8,electricity_price_per_kWh={'value':.1,'unit':'USD/kWh'},annual_operating_hours=8000,annual_capital_charge_fraction=.1,cost_source=note,candidates=[dict(name='50 mm',diameter=.05,installed_cost=10000),dict(name='80 mm',diameter=.08,installed_cost=15000)]),
      'balance.recycle':dict(fresh_reactant_flow=100,single_pass_conversion=.5,unreacted_recovery=.9,purge_fraction=.1),
      'environment.treatment':dict(annual_operating_hours=8000,inlet_pollutant_mass_flows={'VOC':{'value':.1,'unit':'kg/s'}},performance_source=note,stages=[dict(name='capture',removal_fractions={'VOC':.9},electric_power=1000,coefficient_source=note),dict(name='polish',removal_fractions={'VOC':.5},electric_power=500,coefficient_source=note)]),
      'environment.receiving_water':dict(receiving_volume_flow=9,effluent_volume_flow=1,receiving_temperature=293.15,effluent_temperature=313.15,density=1000,heat_capacity=4200,mixing_basis=note,receiving_concentrations_kg_m3={'A':.001},effluent_concentrations_kg_m3={'A':.011}),
      'environment.noise':dict(acoustic_basis=note,sources=[dict(name='P1',sound_power_dBA=90,distance=10,directivity_factor=1,additional_attenuation_dB=0),dict(name='P2',sound_power_dBA=90,distance=10,directivity_factor=1,additional_attenuation_dB=0)]),
      'environment.impacts':dict(inventory={'CO2':dict(value=100,unit='kg/year'),'CH4':dict(value=2,unit='kg/year')},characterization_source=note,characterization_factors=[dict(flow='CO2',category='GWP_example',inventory_unit='kg/year',impact_unit='kgCO2e/year',factor=1),dict(flow='CH4',category='GWP_example',inventory_unit='kg/year',impact_unit='kgCO2e/year',factor=25)]),
      'assessment.process':dict(process_metrics=metrics,basis=basis,process_source='가정 예제; 계약 fixture 기반 공정량, 현장 데이터 아님')}
    return result,basis


def main():
    result,basis=samples();(ROOT/'examples/stage3').mkdir(exist_ok=True)
    from plantdesign.registry import calculate,METHODS
    for slug,inputs in result.items():
        calculate(slug,inputs)
        (ROOT/'examples/stage3'/(slug.replace('.','_')+'.json')).write_text(json.dumps(inputs,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (ROOT/'plantdesign/assessment_basis.json').write_text(json.dumps(basis,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    ui=ROOT/'plantdesign/api_examples.json';v=json.loads(ui.read_text(encoding='utf-8'));v['methods'].update(result);ui.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    p=ROOT/'examples/integrated_all_modules.json';v=json.loads(p.read_text(encoding='utf-8'));known={s['method'] for s in v['plan']['steps']}
    for slug,inputs in result.items():
        if slug not in known:v['plan']['steps'].append(dict(id='stage3_'+slug.replace('.','_'),method=slug,inputs=inputs))
    v['project']['name']=str(len(METHODS))+'개 계산 방법 연결 검증';v['plan']['name']=str(len(METHODS))+'개 방법 실행 패키지';p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('Examples validated:',len(result),'total methods:',len(METHODS))


if __name__=='__main__':main()
