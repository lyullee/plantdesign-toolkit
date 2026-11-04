import math

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import positive_exp, product
from .stage2_common import log_ratio

G = 9.80665


def handling(data):
    """Model: 분체 저장·벨트 이송 (solids.handling).
    
    Operating scope: 벌크용량·수평/상향 벨트 예비 용량·동력
    Equations / numerical basis: V=m*t/(rho_bulk*fill); P=m*g*(lift+resistance*length)
    Required inputs: mass_flow, bulk_density, storage_time, working_fraction, belt_speed, belt_loading_area, conveyor_length, effective_resistance, drive_efficiency, coefficient_source.
    Optional inputs: conveyor_lift, no_load_power.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    flow = r.q("mass_flow", "mass_flow", positive=True)
    density = r.q("bulk_density", "density", positive=True)
    duration = r.q("storage_time", "time", positive=True)
    fraction = r.fraction("working_fraction", allow_zero=False)
    speed = r.q("belt_speed", "velocity", positive=True)
    area = r.q("belt_loading_area", "area", positive=True)
    length = r.q("conveyor_length", "length", nonnegative=True)
    lift = r.q("conveyor_lift", "length", 0, nonnegative=True)
    resistance = r.number("effective_resistance", nonnegative=True)
    efficiency = r.fraction("drive_efficiency", allow_zero=False)
    no_load = r.q("no_load_power", "power", 0, nonnegative=True)
    r.text("coefficient_source")
    capacity = product(density, area, speed)
    load_power = product(flow, G, math.fsum((lift, product(resistance, length))))
    return r.result({"gross_storage_volume": product(flow, duration, denominators=(density, fraction)),
                     "belt_mass_capacity": capacity, "load_power": load_power,
                     "drive_power": product(load_power+no_load, denominators=(efficiency,))},
                    {"gross_storage_volume": "m3", "belt_mass_capacity": "kg/s", "load_power": "W", "drive_power": "W"},
                    checks={"belt_capacity_sufficient": capacity >= flow},
                    assumptions=["벌크밀도·적재단면·유효 저항은 제공된 성능자료", "수평/상향 벨트 예비 동력; 사일로 구조·호퍼 유동성·하향 회생은 별도"])


def screen(data):
    """Model: 분급 회수율·물질수지 (solids.screen).
    
    Operating scope: 미립/조립 2성분군, 제공된 회수율
    Equations / numerical basis: undersize=m*(fine*fine_recovery+(1-fine)*(1-coarse_recovery))
    Required inputs: feed_mass_flow, feed_fines_fraction, fines_recovery_to_undersize, coarse_recovery_to_oversize.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    feed = r.q("feed_mass_flow", "mass_flow", positive=True)
    fine = r.fraction("feed_fines_fraction")
    fine_recovery = r.fraction("fines_recovery_to_undersize")
    coarse_recovery = r.fraction("coarse_recovery_to_oversize")
    fine_under = product(feed, fine, fine_recovery)
    coarse_under = product(feed, 1-fine, 1-coarse_recovery)
    fine_over = product(feed, fine, 1-fine_recovery)
    coarse_over = product(feed, 1-fine, coarse_recovery)
    undersize = math.fsum((fine_under, coarse_under))
    oversize = math.fsum((fine_over, coarse_over))
    return r.result({"undersize_mass_flow": undersize, "oversize_mass_flow": oversize,
                     "undersize_fines_fraction": fine_under/undersize if undersize else None,
                     "oversize_fines_fraction": fine_over/oversize if oversize else None,
                     "mass_balance_residual": math.fsum((feed, -undersize, -oversize))},
                    {"undersize_mass_flow": "kg/s", "oversize_mass_flow": "kg/s", "undersize_fines_fraction": "mass_fraction",
                     "oversize_fines_fraction": "mass_fraction", "mass_balance_residual": "kg/s"}, assumptions=["건식 성분군 2개: 미립/조립, 지정 회수율 기반"])


def grind(data):
    """Model: Bond 분쇄 동력 (solids.grind).
    
    Operating scope: 시험 일지수와 80% 통과입도, 원식 입도 um
    Equations / numerical basis: W=10*Wi*(1/sqrt(P80_um)-1/sqrt(F80_um))
    Required inputs: mass_flow, feed_p80, product_p80, bond_work_index, coefficient_source.
    Optional inputs: drive_efficiency.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    flow = r.q("mass_flow", "mass_flow", positive=True)
    feed = r.q("feed_p80", "length", positive=True)
    output = r.q("product_p80", "length", positive=True)
    index = r.q("bond_work_index", "specific_energy", positive=True)
    efficiency = r.fraction("drive_efficiency", 1, allow_zero=False)
    r.text("coefficient_source")
    if output >= feed:
        raise DesignError("제품 P80은 공급 F80보다 작아야 합니다.")
    # Bond's size convention is micrometres; work index is normalized to J/kg.
    difference = product(positive_exp(.5*(math.log(1e-6)-math.log(output))), -math.expm1(.5*log_ratio(output, feed)))
    energy = product(10, index, difference)
    return r.result({"specific_grinding_energy": energy, "shaft_power": product(flow, energy),
                     "drive_power": product(flow, energy, denominators=(efficiency,))},
                    {"specific_grinding_energy": "J/kg", "shaft_power": "W", "drive_power": "W"},
                    assumptions=["Bond 80% 통과입도 식, 원식 입도 단위 um·일지수 kWh/t", "시험으로 확보한 Bond 일지수 사용; 습식·폐회로 보정은 별도"])


def _stokes(r):
    diameter = r.q("particle_diameter", "length", positive=True)
    particle = r.q("particle_density", "density", positive=True)
    fluid = r.q("fluid_density", "density", positive=True)
    viscosity = r.q("viscosity", "viscosity", positive=True)
    if particle <= fluid:
        raise DesignError("중력 침강에서는 입자 밀도가 유체보다 커야 합니다.")
    velocity = product(particle-fluid, G, diameter, diameter, denominators=(18, viscosity))
    reynolds = product(fluid, velocity, diameter, denominators=(viscosity,))
    if reynolds > .1:
        raise DesignError("Stokes 적용범위 Re_p <= 0.1을 벗어났습니다.", code="outside_validity_range")
    return velocity, reynolds


def settling(data):
    """Model: Stokes 침강·면적 (solids.settling).
    
    Operating scope: 희석 구형 입자 Re_p<=0.1
    Equations / numerical basis: v=(rhoP-rhoF)*g*d^2/(18*mu); A=Q/v
    Required inputs: particle_diameter, particle_density, fluid_density, viscosity, volume_flow.
    Optional inputs: area_margin_fraction.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    velocity, reynolds = _stokes(r)
    flow = r.q("volume_flow", "volume_flow", positive=True)
    margin = r.number("area_margin_fraction", 0, nonnegative=True)
    area = product(flow, 1+margin, denominators=(velocity,))
    return r.result({"settling_velocity": velocity, "particle_reynolds": reynolds, "required_area": area},
                    {"settling_velocity": "m/s", "particle_reynolds": "1", "required_area": "m2"}, assumptions=["독립 구형 입자·희석 현탁액 Stokes 침강", "응집·간섭 침강은 별도"])


def centrifuge(data):
    """Model: Sigma 원심분리 용량 (solids.centrifuge).
    
    Operating scope: 제공된 등가 Sigma 면적·효율, Stokes 입자
    Equations / numerical basis: Q_capacity=v_gravity*Sigma*efficiency
    Required inputs: particle_diameter, particle_density, fluid_density, viscosity, volume_flow, equivalent_sigma_area, sigma_efficiency, coefficient_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    velocity, reynolds = _stokes(r)
    sigma = r.q("equivalent_sigma_area", "area", positive=True)
    efficiency = r.fraction("sigma_efficiency", allow_zero=False)
    requested = r.q("volume_flow", "volume_flow", positive=True)
    r.text("coefficient_source")
    capacity = product(velocity, sigma, efficiency)
    return r.result({"gravity_settling_velocity": velocity, "particle_reynolds": reynolds, "volume_capacity": capacity},
                    {"gravity_settling_velocity": "m/s", "particle_reynolds": "1", "volume_capacity": "m3/s"},
                    checks={"capacity_sufficient": capacity >= requested}, assumptions=["제공된 유효 Sigma 등가침강면적 사용", "저농도·Stokes 입자, 장치 형상·회전수·동력은 별도"])


def filtration(data):
    """Model: 정압 케이크 여과 (solids.filter).
    
    Operating scope: 비압축성 케이크, 초기 케이크 0; 면적 또는 시간 산정
    Equations / numerical basis: t=mu*alpha*c*V^2/(2*A^2*dP)+mu*Rm*V/(A*dP)
    Required inputs: mode, viscosity, specific_cake_resistance, solids_per_filtrate_volume, filtrate_volume, pressure_difference, medium_resistance, coefficient_source.
    Optional inputs: filtration_time, filtration_area.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    mode = r.choice("mode", ("area", "time"))
    viscosity = r.q("viscosity", "viscosity", positive=True)
    alpha = r.q("specific_cake_resistance", "specific_resistance", nonnegative=True)
    concentration = r.q("solids_per_filtrate_volume", "density", nonnegative=True)
    volume = r.q("filtrate_volume", "volume", positive=True)
    pressure = r.q("pressure_difference", "pressure_difference", positive=True)
    medium = r.q("medium_resistance", "inverse_length", nonnegative=True)
    r.text("coefficient_source")
    b = product(viscosity, alpha, concentration, volume, volume, denominators=(2, pressure))
    c = product(viscosity, medium, volume, denominators=(pressure,))
    if b == 0 and c == 0:
        raise DesignError("케이크 또는 여재 저항 중 하나는 양수여야 합니다.")
    if mode == "area":
        time = r.q("filtration_time", "time", positive=True)
        # A = C/(2t) + hypot(C/(2t), sqrt(B/t)); no C^2 overflow.
        half_c = product(c, denominators=(2, time))
        area = half_c+math.hypot(half_c, math.sqrt(product(b, denominators=(time,))))
    else:
        area = r.q("filtration_area", "area", positive=True)
        time = math.fsum((product(b, denominators=(area, area)), product(c, denominators=(area,))))
    return r.result({"filtration_area": area, "filtration_time": time}, {"filtration_area": "m2", "filtration_time": "s"},
                    assumptions=["정압·비압축성 케이크; 초기 케이크 0", "t=mu*alpha*c*V^2/(2*A^2*dP)+mu*Rm*V/(A*dP)", "세척·배출 시간은 배치 모듈에 별도 입력"])


def cyclone(data):
    """Model: Lapple 사이클론 예비 성능 (solids.cyclone).
    
    Operating scope: 제공된 유효 회전수·손실계수, 단일 입경 효율
    Equations / numerical basis: d50=sqrt(9*mu*b/(2*pi*Ne*uin*(rhoP-rhoG))); eta=d^2/(d^2+d50^2)
    Required inputs: gas_volume_flow, inlet_width, inlet_height, gas_viscosity, gas_density, particle_density, effective_turns, pressure_loss_coefficient, coefficient_source.
    Optional inputs: particle_diameter.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    flow = r.q("gas_volume_flow", "volume_flow", positive=True)
    width = r.q("inlet_width", "length", positive=True)
    height = r.q("inlet_height", "length", positive=True)
    viscosity = r.q("gas_viscosity", "viscosity", positive=True)
    gas = r.q("gas_density", "density", positive=True)
    particle = r.q("particle_density", "density", positive=True)
    turns = r.number("effective_turns", positive=True)
    coefficient = r.number("pressure_loss_coefficient", nonnegative=True)
    r.text("coefficient_source")
    if particle <= gas:
        raise DesignError("입자 밀도는 기체 밀도보다 커야 합니다.")
    velocity = product(flow, denominators=(width, height))
    cut = math.sqrt(product(9, viscosity, width, denominators=(2, math.pi, turns, velocity, particle-gas)))
    values = {"inlet_velocity": velocity, "cut_diameter": cut, "pressure_drop": product(coefficient, gas, velocity, velocity, .5)}
    units = {"inlet_velocity": "m/s", "cut_diameter": "m", "pressure_drop": "Pa"}
    if r.has("particle_diameter"):
        diameter = r.q("particle_diameter", "length", positive=True)
        logarithm = 2*log_ratio(cut, diameter)
        log_efficiency = -logarithm-math.log1p(math.exp(-logarithm)) if logarithm >= 0 else -math.log1p(math.exp(logarithm))
        values["grade_efficiency"] = positive_exp(log_efficiency)
        units["grade_efficiency"] = "1"
    return r.result(values, units, assumptions=["Lapple 예비 cut-size 모델; 지정 유효 회전수와 손실계수", "단일 입경 효율 d^2/(d^2+d50^2), 재비산·고농도 효과는 별도"])


def dryer(data):
    """Model: 건조기 수지·열부하·면적 (solids.dryer).
    
    Operating scope: 습량기준 수분·수분수지 공기량; 제공 건조속도로 면적 산정
    Equations / numerical basis: dry_solid=mfeed*(1-Xin); Q=evaporation*latent/(1-loss)
    Required inputs: wet_feed_mass_flow, inlet_moisture_fraction, outlet_moisture_fraction, latent_heat, inlet_humidity_ratio, outlet_humidity_ratio.
    Optional inputs: heat_loss_fraction, additional_sensible_heat, drying_flux, coefficient_source.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    feed = r.q("wet_feed_mass_flow", "mass_flow", positive=True)
    inlet = r.fraction("inlet_moisture_fraction")
    outlet = r.fraction("outlet_moisture_fraction")
    if not 0 <= outlet < inlet < 1:
        raise DesignError("습량기준 0 <= 출구 수분 < 입구 수분 < 1 조건이 필요합니다.")
    latent = r.q("latent_heat", "specific_energy", positive=True)
    humidity_in = r.number("inlet_humidity_ratio", nonnegative=True)
    humidity_out = r.number("outlet_humidity_ratio", positive=True)
    if humidity_out <= humidity_in:
        raise DesignError("배출 공기의 습도비는 입구보다 커야 합니다.")
    loss = r.fraction("heat_loss_fraction", 0)
    if loss >= 1:
        raise DesignError("열손실 비율은 1 미만이어야 합니다.")
    additional = r.q("additional_sensible_heat", "power", 0, nonnegative=True)
    solids = product(feed, 1-inlet)
    product_flow = product(solids, denominators=(1-outlet,))
    evaporation = product(feed, inlet-outlet, denominators=(1-outlet,))
    heat = product(product(evaporation, latent)+additional, denominators=(1-loss,))
    values = {"dry_solids_mass_flow": solids, "product_mass_flow": product_flow, "evaporation_mass_flow": evaporation,
              "heat_duty": heat, "dry_air_mass_flow": product(evaporation, denominators=(humidity_out-humidity_in,))}
    units = {"dry_solids_mass_flow": "kg/s", "product_mass_flow": "kg/s", "evaporation_mass_flow": "kg/s", "heat_duty": "W", "dry_air_mass_flow": "kg/s"}
    if r.has("drying_flux"):
        flux = r.q("drying_flux", "mass_flux", positive=True)
        r.text("coefficient_source")
        values["drying_area"] = product(evaporation, denominators=(flux,))
        units["drying_area"] = "m2"
    return r.result(values, units, assumptions=["입출구 수분은 물/습윤물의 질량분율", "습도비는 kg-water/kg-dry-air", "열부하는 지정 잠열·현열·손실 기반; 공기량은 수분수지 기준", "면적은 제공된 유효 건조속도 기준, 공기 열용량·건조동역학 상세해석은 별도"])
