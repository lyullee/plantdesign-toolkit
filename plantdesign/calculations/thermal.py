import math

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import product


def circulation(data):
    """Model: 폐회로 순환계 열수지 (thermal.circulation).
    
    Operating scope: 일정 물성 액체 폐회로, 축동력 전량 소산·모터손실 외기 방출의 등가 모델
    Equations / numerical basis: Qcool=Qheat+Pshaft; Tcool_in=Theated+Pshaft/(m*Cp); Qheat+Pelectric=Qcool+Qmotor
    Required inputs: mass_flow, heat_capacity, return_temperature, heated_temperature, pump_shaft_power, hot_water_mass_flow, hot_water_heat_capacity, hot_water_inlet_temperature, cooling_water_heat_capacity, cooling_water_inlet_temperature, cooling_water_outlet_temperature, steam_condensing_temperature, assumption_source.
    Optional inputs: pump_electric_power.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    mass = r.q('mass_flow', 'mass_flow', positive=True)
    cp = r.q('heat_capacity', 'heat_capacity', positive=True)
    return_t = r.q('return_temperature', 'temperature', positive=True)
    heated = r.q('heated_temperature', 'temperature', positive=True)
    shaft = r.q('pump_shaft_power', 'power', nonnegative=True)
    electric = r.q('pump_electric_power', 'power', shaft, nonnegative=True)
    hot_flow = r.q('hot_water_mass_flow', 'mass_flow', positive=True)
    hot_cp = r.q('hot_water_heat_capacity', 'heat_capacity', positive=True)
    hot_in = r.q('hot_water_inlet_temperature', 'temperature', positive=True)
    cw_cp = r.q('cooling_water_heat_capacity', 'heat_capacity', positive=True)
    cw_in = r.q('cooling_water_inlet_temperature', 'temperature', positive=True)
    cw_out = r.q('cooling_water_outlet_temperature', 'temperature', positive=True)
    steam_t = r.q('steam_condensing_temperature', 'temperature', positive=True)
    source = r.text('assumption_source')
    if heated <= return_t or cw_out <= cw_in or electric < shaft:
        raise DesignError('가열·냉각수 온도 순서 또는 전력/축동력 관계를 확인하세요.', code='infeasible_design')
    capacity = product(mass, cp)
    heating = product(capacity, heated-return_t)
    dissipation_rise = product(shaft, denominators=(capacity,))
    cooler_in = heated + dissipation_rise
    cooling = math.fsum((heating, shaft))
    hot_out = hot_in-product(heating, denominators=(hot_flow, hot_cp))
    if min(hot_in-heated, hot_out-return_t, cooler_in-cw_out, return_t-cw_in, steam_t-hot_in) <= 0:
        raise DesignError('가열기·냉각기·스팀 공급계의 온도 접근차가 성립하지 않습니다.', code='infeasible_design')
    cw_flow = product(cooling, denominators=(cw_cp, cw_out-cw_in))
    recovered = cooler_in-product(cooling, denominators=(capacity,))
    residual = math.fsum((heating, shaft, -cooling))
    motor_loss = electric-shaft
    values = dict(heating_duty=heating, cooling_duty=cooling, pump_heat_to_loop=shaft,
                  motor_heat_to_ambient=motor_loss, cooler_inlet_temperature=cooler_in,
                  return_temperature=recovered, hot_water_outlet_temperature=hot_out,
                  cooling_water_mass_flow=cw_flow, cooling_water_temperature_rise=cw_out-cw_in,
                  loop_energy_residual=residual, total_energy_residual=math.fsum((heating,electric,-cooling,-motor_loss)))
    units = {key: ('K' if 'temperature' in key else 'kg/s' if key=='cooling_water_mass_flow' else 'W') for key in values}
    units['cooling_water_temperature_rise']='delta_K'
    return r.result(values, units, checks=dict(loop_energy_closed=abs(residual)<=max(1e-9,abs(cooling)*1e-12)),
        assumptions=['가정 출처: '+source, '일정 비열·정상상태·비압축성 액체; 순환 질량 유출입 없음',
                     '펌프 축동력 전부가 펌프 내부·배관·조절밸브에서 유체 열로 소산; 모터 손실은 외기로 방출',
                     '기계적 소산을 가열기 이후 냉각기 이전에 집중시킨 등가 모델; cooler_inlet_temperature는 혼합된 열적 등가 온도',
                     '배관 외부 열손실 0; 열교환기 압력손실은 사용자 입력 배관 등가 저항에 포함',
                     '스팀은 별도 2차 온수 공급기를 가열; 냉각수는 외부 공급, 공급원 냉동기·펌프 동력은 경계 밖'])


def duty(data):
    """Model: 현열·잠열 부하 (thermal.duty).
    
    Operating scope: 제공된 평균 비열·잠열 기반; 양의 부하는 열 투입
    Equations / numerical basis: Q=m*Cp*(Tout-Tin)+m*latent*fraction+additional
    Required inputs: mass_flow, heat_capacity, inlet_temperature, outlet_temperature.
    Optional inputs: latent_heat, phase_change_fraction, additional_heat_duty.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    mass_flow = r.q("mass_flow", "mass_flow", positive=True)
    cp = r.q("heat_capacity", "heat_capacity", positive=True)
    inlet = r.q("inlet_temperature", "temperature", positive=True)
    outlet = r.q("outlet_temperature", "temperature", positive=True)
    latent = r.q("latent_heat", "specific_energy", 0, nonnegative=True)
    phase_fraction = r.number("phase_change_fraction", 0)
    if not -1 <= phase_fraction <= 1:
        raise DesignError("phase_change_fraction은 -1~1이어야 합니다. 증발은 양수, 응축은 음수입니다.")
    if phase_fraction and latent == 0:
        raise DesignError("상변화가 있으면 latent_heat가 필요합니다.")
    additional = r.q("additional_heat_duty", "power", 0)
    sensible = product(mass_flow, cp, outlet - inlet)
    latent_duty = product(mass_flow, latent, phase_fraction)
    total = math.fsum((sensible, latent_duty, additional))
    return r.result({"sensible_heat_duty": sensible, "latent_heat_duty": latent_duty,
                     "total_heat_duty": total, "heating_duty": max(total, 0), "cooling_duty": max(-total, 0)},
                    {key: "W" for key in ("sensible_heat_duty", "latent_heat_duty", "total_heat_duty", "heating_duty", "cooling_duty")},
                    assumptions=["제공된 평균 비열 및 잠열 사용", "양의 열부하는 유체에 가하는 열", "반응열 등은 부호를 정의한 additional_heat_duty로 입력"])


def exchanger(data):
    """Model: 열교환기 LMTD 기본설계 (thermal.exchanger).
    
    Operating scope: 지정 열부하·온도·유효 U 사용; 단상 기본설계
    Equations / numerical basis: Q=U*A*F*LMTD
    Required inputs: heat_duty, hot_inlet_temperature, hot_outlet_temperature, cold_inlet_temperature, cold_outlet_temperature, overall_coefficient.
    Optional inputs: flow_arrangement, correction_factor, area_margin_fraction, installed_area.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    heat = r.q("heat_duty", "power", positive=True)
    hot_in = r.q("hot_inlet_temperature", "temperature", positive=True)
    hot_out = r.q("hot_outlet_temperature", "temperature", positive=True)
    cold_in = r.q("cold_inlet_temperature", "temperature", positive=True)
    cold_out = r.q("cold_outlet_temperature", "temperature", positive=True)
    overall = r.q("overall_coefficient", "heat_transfer_coefficient", positive=True)
    configuration = r.choice("flow_arrangement", ("countercurrent", "parallel"), "countercurrent")
    correction = r.fraction("correction_factor", 1, allow_zero=False)
    margin = r.number("area_margin_fraction", 0, nonnegative=True)
    if hot_in <= hot_out or cold_out <= cold_in:
        raise DesignError("단상 기본설계에서는 고온측 냉각과 저온측 가열 온도조건이 필요합니다.")
    if configuration == "countercurrent":
        delta1, delta2 = hot_in - cold_out, hot_out - cold_in
    else:
        delta1, delta2 = hot_in - cold_in, hot_out - cold_out
    if min(delta1, delta2) <= 0:
        raise DesignError("온도 접근차가 0 이하입니다. 현재 열교환기 조건은 성립하지 않습니다.", code="infeasible_design")
    if abs(delta1 - delta2) <= 1e-10 * max(delta1, delta2):
        lmtd = delta1 + (delta2 - delta1) / 2
    else:
        # log(a)-log(b) avoids an overflowing/underflowing a/b ratio.
        relative_difference = (delta1-delta2) / delta2
        log_ratio = math.log1p(relative_difference) if math.isfinite(relative_difference) and relative_difference > -1 else math.log(delta1)-math.log(delta2)
        lmtd = (delta1-delta2) / log_ratio
    area = product(heat, denominators=(overall, correction, lmtd))
    values = {"heat_duty": heat, "terminal_temperature_difference_1": delta1,
              "terminal_temperature_difference_2": delta2, "lmtd": lmtd,
              "corrected_lmtd": product(lmtd, correction), "required_area": area,
              "design_area": product(area, 1 + margin)}
    units = {"heat_duty": "W", "terminal_temperature_difference_1": "delta_K",
             "terminal_temperature_difference_2": "delta_K", "lmtd": "delta_K", "corrected_lmtd": "delta_K",
             "required_area": "m2", "design_area": "m2"}
    checks, warnings = {}, []
    if r.has("installed_area"):
        installed = r.q("installed_area", "area", positive=True)
        values["available_heat_duty_at_specified_temperatures"] = product(overall, installed, correction, lmtd)
        units["available_heat_duty_at_specified_temperatures"] = "W"
        checks["installed_area_sufficient"] = installed >= values["design_area"]
        if not checks["installed_area_sufficient"]:
            warnings.append("설치면적이 설계여유를 포함한 요구면적보다 작습니다.")
    return r.result(values, units, warnings=warnings, checks=checks,
        assumptions=["지정된 유효 총괄전열계수 U 사용", "입출구 온도 및 열부하는 외부 물질·열수지에서 결정", "기하구조·진동·튜브/쉘 압력손실은 현재 계산범위에 포함하지 않음", "installed_area 평가는 지정 온도조건에서 수행"])


def utilities(data):
    """Model: 유틸리티 소요량 (utilities.demand).
    
    Operating scope: 가열부하가 있으면 스팀 엔탈피 차이, 냉각부하가 있으면 냉각수 비열·온도상승 필수
    Equations / numerical basis: steam=Q/delta_h; cooling_water=Q/(Cp*deltaT)
    Required inputs: annual_operating_hours.
    Optional inputs: heating_duty, cooling_duty, electric_power, steam_specific_energy, cooling_water_heat_capacity, cooling_water_temperature_rise.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    heating = r.q("heating_duty", "power", 0, nonnegative=True)
    cooling = r.q("cooling_duty", "power", 0, nonnegative=True)
    electric = r.q("electric_power", "power", 0, nonnegative=True)
    hours = r.number("annual_operating_hours", positive=True)
    if hours > 8784:
        raise DesignError("annual_operating_hours는 8784 이하이어야 합니다.")
    steam_flow = water_flow = 0.0
    if heating > 0 or r.has("steam_specific_energy"):
        steam_energy = r.q("steam_specific_energy", "specific_energy", positive=True)
        steam_flow = product(heating, denominators=(steam_energy,))
    if cooling > 0 or r.has("cooling_water_heat_capacity") or r.has("cooling_water_temperature_rise"):
        water_cp = r.q("cooling_water_heat_capacity", "heat_capacity", positive=True)
        rise = r.q("cooling_water_temperature_rise", "temperature_difference", positive=True)
        water_flow = product(cooling, denominators=(water_cp, rise))
    return r.result({"steam_mass_flow": steam_flow, "cooling_water_mass_flow": water_flow,
                     "annual_steam_mass": product(steam_flow, hours, 3600),
                     "annual_cooling_water_mass": product(water_flow, hours, 3600),
                     "annual_electricity": product(electric, hours, denominators=(1000,))},
                    {"steam_mass_flow": "kg/s", "cooling_water_mass_flow": "kg/s", "annual_steam_mass": "kg",
                     "annual_cooling_water_mass": "kg", "annual_electricity": "kWh"},
                    assumptions=["steam_specific_energy는 공급 스팀과 회수 응축수의 유효 엔탈피 차이", "연간 사용량은 지정 부하가 운전시간 동안 일정하다고 가정"])
