"""명시한 가정값으로 통합 설계 입력 예제를 작성합니다. 실제 설계 데이터가 아닙니다."""

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def write(name, value):
    (ROOT/"examples"/name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def main():
    source = "설명용 가정값; 실측 물성·업체 견적 아님"
    param = lambda name: {"$param": name}
    ref = lambda step, field: {"$ref": step+"#/values/"+field}
    property_ref = lambda key: {"$property_alias": key}
    equipment = lambda tag, pointer: {"$equipment": tag, "pointer": "/"+pointer}
    parameters = dict(flow={"$case": "/basis/design_flow"}, feed_temperature={"$stream": "S-101", "pointer": "/temperature"},
                      annual_hours={"$case": "/basis/annual_hours"}, head_margin=.1,
                      steam_price={"$reference_alias": "prices", "pointer": "/steam"},
                      electricity_price={"$reference_alias": "prices", "pointer": "/electricity"},
                      annual_production=10000, annual_revenue={"value": 1000000, "unit": "USD/year"})
    specs = dict(flow=dict(dimension="volume_flow", minimum=0, exclusive_minimum=True),
                 feed_temperature=dict(dimension="temperature", minimum=0, exclusive_minimum=True),
                 annual_hours=dict(dimension="dimensionless", minimum=1, maximum=8784),
                 head_margin=dict(dimension="dimensionless", minimum=0, maximum=1))
    steps = [
        dict(id="pipe", method="hydraulics.pipe", inputs=dict(volume_flow=param("flow"), density=property_ref("rho"), viscosity=property_ref("mu"),
             internal_diameter={"value": 100, "unit": "mm"}, length=100, roughness={"value": .045, "unit": "mm"}, minor_loss_coefficient=4)),
        dict(id="pump", method="pump.size", inputs=dict(volume_flow=ref("pipe", "volume_flow"), density=property_ref("rho"),
             pressure_losses=ref("pipe", "total_pressure_drop"), source_pressure=equipment("P-101", "source_pressure"),
             destination_pressure=equipment("P-101", "destination_pressure"), elevation_difference=equipment("P-101", "elevation_difference"),
             pump_efficiency=equipment("P-101", "pump_efficiency"), motor_efficiency=equipment("P-101", "motor_efficiency"), head_margin_fraction=param("head_margin"))),
        dict(id="tank", method="tank.size", inputs=dict(volume_flow=param("flow"), storage_time=equipment("T-101", "storage_time"),
             working_fraction=equipment("T-101", "working_fraction"), height_to_diameter_ratio=1.2)),
        dict(id="duty", method="thermal.duty", inputs=dict(mass_flow=ref("pipe", "mass_flow"), heat_capacity=property_ref("cp"),
             inlet_temperature=param("feed_temperature"), outlet_temperature={"value": 40, "unit": "degC"})),
        dict(id="exchanger", method="thermal.exchanger", inputs=dict(heat_duty=ref("duty", "heating_duty"), hot_inlet_temperature={"value": 90, "unit": "degC"},
             hot_outlet_temperature={"value": 60, "unit": "degC"}, cold_inlet_temperature=param("feed_temperature"), cold_outlet_temperature={"value": 40, "unit": "degC"},
             overall_coefficient=equipment("E-101", "overall_coefficient"), correction_factor=.9, area_margin_fraction=.1)),
        dict(id="utility", method="utilities.demand", inputs=dict(heating_duty=ref("duty", "heating_duty"), electric_power=ref("pump", "electric_power"),
             steam_specific_energy={"value": 2100, "unit": "kJ/kg"}, annual_operating_hours=param("annual_hours"))),
    ]
    for identity, capacity, dimension, reference_capacity, base_cost in (
        ("exchanger_cost", ref("exchanger", "design_area"), "area", {"value": 20, "unit": "m2"}, 25000),
        ("pump_cost", ref("pump", "shaft_power"), "power", {"value": 20, "unit": "kW"}, 8000)):
        steps.append(dict(id=identity, method="cost.equipment", inputs=dict(capacity_dimension=dimension, capacity=capacity,
             reference_capacity=reference_capacity, base_cost=base_cost, scaling_exponent=.65, base_currency="USD",
             basis_date="2026-11-04", target_date="2026-11-04", basis_note=source)))
    steps.extend([
        dict(id="capital", method="cost.capex", inputs=dict(currency="USD", basis_date="2026-11-04", installation_factor=2.5, indirect_fraction=.15,
             contingency_fraction=.1, working_capital=10000, purchased_equipment=[dict(name="열교환기", cost=ref("exchanger_cost", "total_purchase_cost")),
                                                                              dict(name="펌프", cost=ref("pump_cost", "total_purchase_cost"))])),
        dict(id="operating", method="cost.opex", inputs=dict(currency="USD", basis_date="2026-11-04", annual_production=param("annual_production"), production_unit="t",
             items=[dict(name="스팀", category="utility", annual_quantity={**ref("utility", "annual_steam_mass"), "quantity": False}, quantity_unit="kg", unit_price=param("steam_price")),
                    dict(name="전력", category="utility", annual_quantity={**ref("utility", "annual_electricity"), "quantity": False}, quantity_unit="kWh", unit_price=param("electricity_price"))])),
        dict(id="economics", method="economics.project", inputs=dict(currency="USD", project_years=10, initial_capital=ref("capital", "fixed_capital"),
             working_capital=ref("capital", "working_capital"), annual_revenue=param("annual_revenue"), annual_operating_cost=ref("operating", "annual_operating_cost"), tax_rate=.2, discount_rate=.1)),
    ])
    resources = dict(
        chemicals=[dict(key="fluid", name="설명용 순환 유체", molecular_weight={"value": 18, "unit": "g/mol"})],
        properties=[dict(key=key, chemical_key="fluid", property_name=name, value=value, dataset_version="assumed-1", provenance={"source": source})
                    for key, name, value in [("rho", "density", {"value": 1000, "unit": "kg/m3"}), ("mu", "viscosity", {"value": 1, "unit": "cP"}),
                                             ("cp", "heat_capacity", {"value": 4.2, "unit": "kJ/(kg*K)"})]],
        references=[dict(key="prices", name="가상 유틸리티 단가", kind="price", data={"steam": {"value": .03, "unit": "USD/kg"},
                         "electricity": {"value": .1, "unit": "USD/kWh"}}, provenance={"source": source})],
        equipment=[dict(tag="P-101", kind="pump", specification=dict(source_pressure={"value": 1, "unit": "bar"}, destination_pressure={"value": 3, "unit": "bar"},
                        elevation_difference=8, pump_efficiency=.72, motor_efficiency=.9)),
                   dict(tag="T-101", kind="tank", specification=dict(storage_time={"value": 2, "unit": "h"}, working_fraction=.8)),
                   dict(tag="E-101", kind="heat_exchanger", specification=dict(overall_coefficient={"value": 500, "unit": "W/(m2*K)"}))],
        streams=[dict(tag=tag, phase="liquid", mass_flow=10, temperature={"value": 20, "unit": "degC"}, pressure={"value": pressure, "unit": "bar"}, composition={"assumed_fluid": 1})
                 for tag, pressure in (("S-101", 1), ("S-102", 3))],
        connections=[dict(stream_tag="S-101", from_equipment_tag="T-101", to_equipment_tag="P-101"),
                     dict(stream_tag="S-102", from_equipment_tag="P-101", to_equipment_tag="E-101")])
    blueprint = dict(project=dict(name="통합 설계 예제", description="가정값 기반 액체 순환계·설비비·사업성"),
                     case=dict(name="기준 설계", basis=dict(design_flow={"value": 36, "unit": "m3/h"}, annual_hours=8000,
                               scope="순환계 설계와 별도로 제공한 제품 생산량·매출의 사업 가정")), resources=resources,
                     plan=dict(name="순환계 통합 설계", parameters=parameters, parameter_specs=specs, steps=steps,
                               outputs=dict(pressure_drop=ref("pipe", "total_pressure_drop"), pump_power=ref("pump", "electric_power"), tank_volume=ref("tank", "total_gross_volume"),
                                            exchanger_area=ref("exchanger", "design_area"), capital=ref("capital", "total_capital"), annual_opex=ref("operating", "annual_operating_cost"), npv=ref("economics", "npv"))))
    # Closed-loop boundary: tank -> heater -> pump and dissipative piping/valve -> cooler -> tank.
    resources['equipment'][0]['specification'].update(source_pressure={'value':1,'unit':'bar'}, destination_pressure={'value':1,'unit':'bar'}, elevation_difference=0,
        suction_absolute_pressure={'value':1,'unit':'bar'}, vapor_pressure={'value':8,'unit':'kPa'}, npsh_required=3, npsh_margin=1)
    resources['equipment'].append(dict(tag='E-102',kind='heat_exchanger',specification=dict(overall_coefficient={'value':500,'unit':'W/(m2*K)'})))
    resources['references'][0]['data']['cooling_water']={'value':.00005,'unit':'USD/kg'}
    resources['streams']=[dict(tag=tag,phase='liquid',mass_flow=10,temperature={'value':temp,'unit':'degC'},pressure={'value':1,'unit':'bar'},composition={'assumed_fluid':1},metadata={'source':source,'role':'설계 경계의 기준 상태; 계산된 동력·압력·온도는 실행 결과 사용'}) for tag,temp in [('S-101',20),('S-102',40),('S-103',40),('S-104',20)]]
    resources['connections']=[dict(stream_tag=s,from_equipment_tag=a,to_equipment_tag=b) for s,a,b in [('S-101','T-101','E-101'),('S-102','E-101','P-101'),('S-103','P-101','E-102'),('S-104','E-102','T-101')]]
    # Do not save an assumed 40°C as though it were the computed post-dissipation state.
    resources['streams'][2].pop('temperature')
    resources['streams'][2].pop('pressure')
    resources['streams'][2]['metadata']['calculated_state']='loop.values.cooler_inlet_temperature; 압력은 pump 설계 양정과 배관/밸브 손실로 평가'
    parameters['cooling_water_price']={'$reference_alias':'prices','pointer':'/cooling_water'}
    steps_by_id={step['id']:step for step in steps}
    steps_by_id['pump']['inputs'].update({key:equipment('P-101',key) for key in ('suction_absolute_pressure','vapor_pressure','npsh_required','npsh_margin')})
    loop_inputs=dict(mass_flow=ref('pipe','mass_flow'),heat_capacity=property_ref('cp'),return_temperature=param('feed_temperature'),heated_temperature={'value':40,'unit':'degC'},
        pump_shaft_power=ref('pump','shaft_power'),pump_electric_power=ref('pump','electric_power'),hot_water_mass_flow=10,hot_water_heat_capacity=4200,
        hot_water_inlet_temperature={'value':90,'unit':'degC'},cooling_water_heat_capacity=4200,cooling_water_inlet_temperature={'value':10,'unit':'degC'},
        cooling_water_outlet_temperature={'value':15,'unit':'degC'},steam_condensing_temperature={'value':120,'unit':'degC'},assumption_source=source)
    steps.append(dict(id='loop',method='thermal.circulation',inputs=loop_inputs))
    steps_by_id['exchanger']['inputs']['hot_outlet_temperature']=ref('loop','hot_water_outlet_temperature')
    steps.append(dict(id='cooler',method='thermal.exchanger',inputs=dict(heat_duty=ref('loop','cooling_duty'),hot_inlet_temperature=ref('loop','cooler_inlet_temperature'),
        hot_outlet_temperature=param('feed_temperature'),cold_inlet_temperature={'value':10,'unit':'degC'},cold_outlet_temperature={'value':15,'unit':'degC'},
        overall_coefficient=equipment('E-102','overall_coefficient'),correction_factor=.9,area_margin_fraction=.1)))
    steps.append(dict(id='cooler_cost',method='cost.equipment',inputs=dict(capacity_dimension='area',capacity=ref('cooler','design_area'),reference_capacity={'value':20,'unit':'m2'},
        base_cost=25000,scaling_exponent=.65,base_currency='USD',basis_date='2026-11-04',target_date='2026-11-04',basis_note=source)))
    steps_by_id['utility']['inputs'].update(cooling_duty=ref('loop','cooling_duty'),cooling_water_heat_capacity=4200,cooling_water_temperature_rise=ref('loop','cooling_water_temperature_rise'))
    steps_by_id['capital']['inputs']['purchased_equipment'].append(dict(name='냉각기',cost=ref('cooler_cost','total_purchase_cost')))
    steps_by_id['operating']['inputs']['items'].append(dict(name='외부 냉각수',category='utility',annual_quantity={**ref('utility','annual_cooling_water_mass'),'quantity':False},quantity_unit='kg',unit_price=param('cooling_water_price')))
    blueprint['case']['basis']['physical_assumptions']=dict(source=source,topology='T-101 -> E-101 -> P-101 + 등가 저항/밸브 -> E-102 -> T-101',
        pressure_boundary='같은 탱크 출발·복귀; 순 정수두 0. 배관 K에 열교환기·피팅 손실 포함 가정. 양정 여유는 조절밸브가 소산.',
        pump_heat='축동력 전부 유체에 소산; 모터 손실 외기 방출',hot_water='10 kg/s, cp=4200 J/(kg K), 공급 90°C, 복귀 온도 계산',
        steam='120°C 등온 응축, 유효 엔탈피차 2100 kJ/kg의 가정; 2차 온수 가열기 공급, 별도 열손실 0',
        cooling_water='외부 10→15°C, cp=4200 J/(kg K), 필요 유량 계산. 외부 공급원 펌프·냉동기 동력은 경계 밖',
        npsh='흡입 플랜지 1 bar(abs), 40°C 등가 증기압 8 kPa, NPSHr 3m + 여유 1m 모두 가정; 실제 제조사 검증 아님',
        stream_states='S-103 표의 40°C는 기준 상태. 축동력·압력 소산을 포함한 냉각기 입구 등가 온도는 loop 결과 사용')
    blueprint['plan']['outputs'].update(cooling_duty=ref('loop','cooling_duty'),cooler_area=ref('cooler','design_area'),cooling_water_flow=ref('loop','cooling_water_mass_flow'),
        return_temperature=ref('loop','return_temperature'),loop_energy_residual=ref('loop','loop_energy_residual'),total_energy_residual=ref('loop','total_energy_residual'))
    write("integrated_project.json", blueprint)
    write("integrated_scenarios.json", dict(scenarios=[dict(name="유량 20% 증가", parameters=dict(flow={"value": 43.2, "unit": "m3/h"})),
                                                          dict(name="양정 여유 증가", parameters=dict(head_margin=.2)),
                                                          dict(name="스팀 단가 증가", parameters=dict(steam_price={"value": .04, "unit": "USD/kg"}))]))
    # A separate verification plan exercises every calculator; these are independent example branches, not one physical process.
    stage2 = json.loads((ROOT/"examples"/"stage2_workflow.json").read_text(encoding="utf-8"))["steps"]
    existing = {step["method"] for step in stage2}
    combined = copy.deepcopy(stage2)
    base_steps = {step["method"]: step for step in json.loads((ROOT/"examples"/"workflow.json").read_text(encoding="utf-8"))["steps"]}
    extra = {
        "hydraulics.pipe": json.loads((ROOT/"examples"/"pipe.json").read_text(encoding="utf-8")),
        "pump.size": json.loads((ROOT/"examples"/"pump.json").read_text(encoding="utf-8")),
        "tank.size": json.loads((ROOT/"examples"/"tank.json").read_text(encoding="utf-8")),
        "thermal.exchanger": json.loads((ROOT/"examples"/"exchanger.json").read_text(encoding="utf-8")),
        "thermal.duty": base_steps["thermal.duty"]["inputs"],
        "balance.mix": json.loads((ROOT/"examples"/"mix.json").read_text(encoding="utf-8")),
        "balance.split": dict(stream=dict(mass_flow=10, composition={"A": 1}), splits=[dict(name="a", fraction=.3), dict(name="b", fraction=.7)]),
        "balance.reaction": dict(component_molar_flows={"H2": 2, "O2": 1}, stoichiometry={"H2": -2, "O2": -1, "H2O": 2},
                                 molecular_weights={"H2": .002, "O2": .032, "H2O": .018}, key_reactant="H2", conversion=.5),
        "units.convert": dict(value=1, source_unit="m", target_unit="mm")}
    extra['thermal.circulation']={**loop_inputs,'mass_flow':10,'heat_capacity':4200,'return_temperature':293.15,'pump_shaft_power':1000,'pump_electric_power':1200}
    write('circulation.json',extra['thermal.circulation'])
    for method, inputs in extra.items():
        if method not in existing:
            combined.append(dict(id="standalone_"+method.replace(".", "_"), method=method, inputs=inputs))
    write("integrated_all_modules.json", dict(project=dict(name="37개 계산 방법 연결 검증"), case=dict(name="독립 가정 분기 검증"),
         plan=dict(name="37개 방법 실행 패키지", steps=combined, parameters={}, outputs=dict(npv=ref("economics_project", "npv"), vapor_fraction=ref("phase_flash", "vapor_fraction")))))


if __name__ == "__main__":
    main()
