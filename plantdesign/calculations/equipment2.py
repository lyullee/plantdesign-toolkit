import math

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import positive_exp, product
from .stage2_common import log_ratio


def compressor(data):
    """Model: 이상기체 다단 압축기 (gas.compressor).
    
    Operating scope: 일정 cp·gamma, 동일 단별 압력비, 완전 중간냉각 선택
    Equations / numerical basis: dT=T*((P2/P1)^((gamma-1)/gamma)-1)/eta; P=m*cp*dT
    Required inputs: mass_flow, inlet_temperature, inlet_pressure, outlet_pressure, heat_capacity, heat_capacity_ratio, isentropic_efficiency.
    Optional inputs: motor_efficiency, stages, perfect_intercooling, maximum_outlet_temperature.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    mass = r.q("mass_flow", "mass_flow", positive=True)
    temperature = r.q("inlet_temperature", "temperature", positive=True)
    p1 = r.q("inlet_pressure", "pressure", positive=True)
    p2 = r.q("outlet_pressure", "pressure", positive=True)
    cp = r.q("heat_capacity", "heat_capacity", positive=True)
    gamma = r.number("heat_capacity_ratio", positive=True)
    efficiency = r.fraction("isentropic_efficiency", allow_zero=False)
    motor = r.fraction("motor_efficiency", 1, allow_zero=False)
    count = r.integer("stages", 1, minimum=1)
    intercooling = r.boolean("perfect_intercooling", True)
    if gamma <= 1 or gamma > 2 or count > 100 or p2 <= p1:
        raise DesignError("1 < 비열비 <= 2, 1~100단, 토출압력 > 흡입압력 조건이 필요합니다.")
    stage_log_ratio = log_ratio(p2, p1)/count
    rows, temperature_in = [], temperature
    for index in range(count):
        rise = product(temperature_in, math.expm1((gamma-1)/gamma*stage_log_ratio), denominators=(efficiency,))
        outlet = temperature_in+rise
        rows.append({"stage": index+1, "inlet_temperature": temperature_in, "outlet_temperature": outlet,
                     "outlet_pressure": p2 if index+1 == count else positive_exp(math.log(p1)+(index+1)*stage_log_ratio),
                     "shaft_power": product(mass, cp, rise)})
        temperature_in = temperature if intercooling else outlet
    power = math.fsum(row["shaft_power"] for row in rows)
    checks, warnings = {}, []
    if r.has("maximum_outlet_temperature"):
        maximum = r.q("maximum_outlet_temperature", "temperature", positive=True)
        checks["outlet_temperature_within_limit"] = all(row["outlet_temperature"] <= maximum for row in rows)
        if not checks["outlet_temperature_within_limit"]:
            warnings.append("지정 토출 온도 한계를 초과합니다.")
    return r.result({"shaft_power": power, "electric_power": product(power, denominators=(motor,)),
                     "outlet_temperature": rows[-1]["outlet_temperature"], "stage_pressure_ratio": positive_exp(stage_log_ratio), "stages": rows},
                    {"shaft_power": "W", "electric_power": "W", "outlet_temperature": "K", "stage_pressure_ratio": "1",
                     "stages.inlet_temperature": "K", "stages.outlet_temperature": "K", "stages.outlet_pressure": "Pa", "stages.shaft_power": "W"},
                    checks=checks, warnings=warnings, assumptions=["이상기체·일정 비열·비열비", "동일 단별 압력비·효율; 단간 압력손실 없음", "완전 중간냉각 선택 시 각 단 입구를 최초 온도로 복귀"])


def blower(data):
    """Model: 저압 송풍기 (gas.blower).
    
    Operating scope: ΔP/P<=0.1, 입구 실제 체적유량
    Equations / numerical basis: P=Q*dP/eta
    Required inputs: volume_flow, inlet_pressure, pressure_rise, efficiency.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    flow = r.q("volume_flow", "volume_flow", positive=True)
    pressure = r.q("inlet_pressure", "pressure", positive=True)
    rise = r.q("pressure_rise", "pressure_difference", positive=True)
    efficiency = r.fraction("efficiency", allow_zero=False)
    if rise/pressure > .1:
        raise DesignError("저압 송풍 근사 적용범위 ΔP/P <= 0.1을 벗어났습니다.", code="outside_validity_range")
    return r.result({"fluid_power": product(flow, rise), "shaft_power": product(flow, rise, denominators=(efficiency,))},
                    {"fluid_power": "W", "shaft_power": "W"}, assumptions=["입구 실제 체적유량; 압축성 효과를 무시하는 저압 근사"])


def liquid_valve(data):
    """Model: 비초크 액체 조절밸브 (valve.liquid).
    
    Operating scope: 난류·비초크·Fp=1; FL 제공, 플래싱/초크는 거부
    Equations / numerical basis: Kv=Q_m3h*sqrt(SG/dP_bar); FF=0.96-0.28*sqrt(Pv/Pc); dP_limit=FL^2*(P1-FF*Pv)
    Required inputs: volume_flow, density, inlet_pressure, outlet_pressure, vapor_pressure, critical_pressure, liquid_recovery_factor.
    Optional inputs: selected_kv.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    flow = r.q("volume_flow", "volume_flow", positive=True)
    density = r.q("density", "density", positive=True)
    p1 = r.q("inlet_pressure", "pressure", positive=True)
    p2 = r.q("outlet_pressure", "pressure", positive=True)
    vapor = r.q("vapor_pressure", "pressure", nonnegative=True)
    critical = r.q("critical_pressure", "pressure", positive=True)
    recovery = r.fraction("liquid_recovery_factor", allow_zero=False)
    if p1 <= p2 or p2 <= vapor or vapor >= critical:
        raise DesignError("P1 > P2 > 증기압, 증기압 < 임계압력 조건이 필요합니다.", code="infeasible_design")
    ff = .96-.28*math.sqrt(vapor/critical)
    limit = product(recovery, recovery, p1-ff*vapor)
    drop = p1-p2
    if drop >= limit:
        raise DesignError("액상 비초크 모듈의 압력강하 범위를 벗어났습니다.", code="outside_validity_range")
    kv = product(flow, 3600, math.sqrt(product(density, 100, denominators=(drop,))))
    cv = product(flow, 60/.003785411784, math.sqrt(product(density, 6894.757293168, denominators=(1000, drop))))
    checks = {"nonchoked": True}
    if r.has("selected_kv"):
        checks["selected_capacity_sufficient"] = r.q("selected_kv", "valve_capacity", positive=True) >= kv
    return r.result({"required_kv": kv, "required_cv": cv, "pressure_drop": drop, "choked_pressure_drop_limit": limit},
                    {"required_kv": "Kv", "required_cv": "Cv", "pressure_drop": "Pa", "choked_pressure_drop_limit": "Pa"}, checks=checks,
                    assumptions=["난류·비플래싱·비초크 액체, 배관 보정계수 Fp=1", "FL은 제공된 밸브 성능값", "캐비테이션 시작점·소음·점성 보정·최종 트림 선정은 별도"])


def mixer(data):
    """Model: 교반 동력·토크 (mixing.power).
    
    Operating scope: 단일 임펠러, Re<=10 또는 Re>=10000; 제공된 계수
    Equations / numerical basis: Re=rho*N*D^2/mu; P=Np*rho*N^3*D^5
    Required inputs: density, viscosity, rotation_frequency, impeller_diameter, tank_diameter, regime, coefficient_source.
    Optional inputs: drive_efficiency, power_number, laminar_constant.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    density = r.q("density", "density", positive=True)
    viscosity = r.q("viscosity", "viscosity", positive=True)
    speed = r.q("rotation_frequency", "frequency", positive=True)
    diameter = r.q("impeller_diameter", "length", positive=True)
    tank = r.q("tank_diameter", "length", positive=True)
    regime = r.choice("regime", ("laminar", "turbulent"))
    efficiency = r.fraction("drive_efficiency", 1, allow_zero=False)
    r.text("coefficient_source")
    reynolds = product(density, speed, diameter, diameter, denominators=(viscosity,))
    if diameter >= tank or (regime == "laminar" and reynolds > 10) or (regime == "turbulent" and reynolds < 10000):
        raise DesignError("임펠러/탱크 형상 또는 선택한 유동영역의 적용범위를 확인하세요.", code="outside_validity_range")
    np = r.number("power_number", positive=True) if regime == "turbulent" else product(r.number("laminar_constant", positive=True), denominators=(reynolds,))
    power = product(np, density, speed, speed, speed, diameter, diameter, diameter, diameter, diameter)
    return r.result({"impeller_reynolds": reynolds, "power_number": np, "mixing_power": power,
                     "drive_power": product(power, denominators=(efficiency,)), "torque": product(power, denominators=(2, math.pi, speed)),
                     "tip_speed": product(math.pi, diameter, speed)},
                    {"impeller_reynolds": "1", "power_number": "1", "mixing_power": "W", "drive_power": "W", "torque": "N*m", "tip_speed": "m/s"},
                    assumptions=["제공된 형상·매질의 Np 또는 층류 상수 사용", "층류 Re<=10 / 난류 Re>=10000, 천이영역 제외", "임펠러 1개·비기포 유체"])
