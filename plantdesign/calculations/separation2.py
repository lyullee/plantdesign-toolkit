import math

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import positive_exp, product
from .stage2_common import bounded, log_mean


def binary_distillation(data):
    """Model: 이성분 증류 단수·환류비 (distillation.binary).
    
    Operating scope: 이상계·일정 상대휘발도·포화액 feed(q=1), McCabe-Thiele 단수
    Equations / numerical basis: Fenske Nmin; McCabe-Thiele equilibrium and operating lines
    Required inputs: feed_molar_flow, feed_light_fraction, distillate_light_fraction, bottoms_light_fraction, relative_volatility, reflux_ratio, equilibrium_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    flow = r.q("feed_molar_flow", "molar_flow", positive=True)
    z = r.fraction("feed_light_fraction")
    xd = r.fraction("distillate_light_fraction")
    xb = r.fraction("bottoms_light_fraction")
    alpha = r.number("relative_volatility", positive=True)
    reflux = r.number("reflux_ratio", nonnegative=True)
    r.text("equilibrium_source")
    if not 0 < xb < z < xd < 1 or alpha <= 1:
        raise DesignError("0 < xB < zF < xD < 1, 상대휘발도 > 1 조건이 필요합니다.")
    equilibrium_feed = product(alpha, z, denominators=(1+(alpha-1)*z,))
    minimum_reflux = max(0, (xd-equilibrium_feed)/(equilibrium_feed-z))
    if reflux <= minimum_reflux:
        raise DesignError("환류비가 최소환류비보다 커야 합니다.", code="infeasible_design")
    minimum_stages = (math.log(xd)-math.log1p(-xd)+math.log1p(-xb)-math.log(xb))/math.log(alpha)
    distillate = product(flow, z-xb, denominators=(xd-xb,))
    bottoms = flow-distillate
    slope = reflux/(reflux+1)
    intercept = xd/(reflux+1)
    feed_y = slope*z+intercept
    stripping_slope = (feed_y-xb)/(z-xb)
    y, previous_x, feed_stage = xd, xd, None
    profile = []
    for stage in range(1, 10001):
        x = y/(alpha-(alpha-1)*y)
        profile.append({"stage": stage, "liquid_light_fraction": x, "vapor_light_fraction": y})
        if feed_stage is None and x <= z:
            feed_stage = stage
        if x <= xb:
            break
        if previous_x-x <= 1e-14*max(previous_x, 1e-100):
            raise DesignError("운전선 핀치로 단수를 수렴시킬 수 없습니다.", code="not_converged")
        previous_x = x
        y = slope*x+intercept if x >= z else stripping_slope*x+xb*(1-stripping_slope)
        if not 0 < y < 1:
            raise DesignError("운전선이 조성 범위를 벗어났습니다.", code="infeasible_design")
    else:
        raise DesignError("이론단수 10000단 한계를 초과했습니다.", code="not_converged")
    return r.result({"minimum_stages": minimum_stages, "minimum_reflux_ratio": minimum_reflux,
                     "theoretical_stages": stage, "feed_stage": feed_stage, "distillate_molar_flow": distillate,
                     "bottoms_molar_flow": bottoms, "stage_profile": profile,
                     "light_component_balance_residual": product(flow, z)-product(distillate, xd)-product(bottoms, xb)},
                    {"minimum_stages": "1", "minimum_reflux_ratio": "1", "theoretical_stages": "1", "feed_stage": "1",
                     "distillate_molar_flow": "mol/s", "bottoms_molar_flow": "mol/s", "light_component_balance_residual": "mol/s",
                     "stage_profile.stage": "1", "stage_profile.liquid_light_fraction": "mole_fraction", "stage_profile.vapor_light_fraction": "mole_fraction"},
                    assumptions=["2성분·일정 상대휘발도·포화액 공급(q=1)·일정 몰유량", "Fenske 최소단수; McCabe-Thiele 평형/운전선 계단법", "이론단수는 리보일러 포함·전응축기 제외, 마지막 부분단은 1단으로 올림", "공비·비이상계·트레이 효율은 별도"])


def column(data):
    """Model: 트레이·충전탑 예비 수력학 (column.hydraulics).
    
    Operating scope: 제공된 용량계수·압력손실 성능자료; 상세 내부구조 검토는 별도
    Equations / numerical basis: u_flood=C*sqrt((rhoL-rhoV)/rhoV); A=Q/u_design
    Required inputs: kind, gas_volume_flow, gas_density, liquid_density, capacity_factor, fraction_of_flooding, coefficient_source.
    Optional inputs: actual_trays, tray_spacing, pressure_drop_per_tray, packed_height, pressure_drop_per_height, additional_height.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    kind = r.choice("kind", ("tray", "packed"))
    gas = r.q("gas_volume_flow", "volume_flow", positive=True)
    rho_v = r.q("gas_density", "density", positive=True)
    rho_l = r.q("liquid_density", "density", positive=True)
    coefficient = r.q("capacity_factor", "velocity", positive=True)
    fraction = r.fraction("fraction_of_flooding", allow_zero=False)
    if rho_l <= rho_v or fraction >= 1:
        raise DesignError("액 밀도 > 기체 밀도, 0 < 설계 플러딩 비율 < 1 조건이 필요합니다.")
    r.text("coefficient_source")
    flood = product(coefficient, math.sqrt((rho_l-rho_v)/rho_v))
    velocity = product(flood, fraction)
    area = product(gas, denominators=(velocity,))
    diameter = math.sqrt(product(4, area, denominators=(math.pi,)))
    if kind == "tray":
        count = r.integer("actual_trays", minimum=1)
        spacing = r.q("tray_spacing", "length", positive=True)
        height = product(count, spacing)
        drop = product(count, r.q("pressure_drop_per_tray", "pressure_difference", nonnegative=True))
    else:
        height = r.q("packed_height", "length", positive=True)
        drop = product(height, r.q("pressure_drop_per_height", "pressure_gradient", nonnegative=True))
    top_bottom = r.q("additional_height", "length", 0, nonnegative=True)
    return r.result({"flooding_velocity": flood, "design_velocity": velocity, "cross_sectional_area": area,
                     "internal_diameter": diameter, "active_height": height, "total_height": height+top_bottom, "pressure_drop": drop},
                    {"flooding_velocity": "m/s", "design_velocity": "m/s", "cross_sectional_area": "m2", "internal_diameter": "m",
                     "active_height": "m", "total_height": "m", "pressure_drop": "Pa"},
                    assumptions=["업체/실험 기반 Souders-Brown 용량계수와 압력손실 계수 사용", "유효 단면적 기준, 상세 다운커머·위핑·분배기 설계는 별도"])


def stage_ratio(factor, stages):
    if abs(factor-1) <= 1e-12:
        return 1/(stages+1)
    logarithm = math.log(factor)
    exponent = (stages+1)*logarithm
    if factor < 1:
        return math.expm1(logarithm)/math.expm1(exponent)
    # The exponential in the denominator is rearranged to avoid overflow.
    return positive_exp(math.log(math.expm1(logarithm))-exponent-math.log(-math.expm1(-exponent)))


def equilibrium_stages(data):
    """Model: 흡수·스트리핑·추출 평형단 (separation.stages).
    
    Operating scope: Kremser, 선형 평형·신선 상대상·희석 용질<=0.1
    Equations / numerical basis: remaining=(A-1)/(A^(N+1)-1); at A=1: 1/(N+1)
    Required inputs: mode, feed_carrier_flow, solvent_carrier_flow, equilibrium_slope, equilibrium_stages, inlet_solute_fraction, equilibrium_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    mode = r.choice("mode", ("absorption", "stripping", "extraction"))
    feed = r.q("feed_carrier_flow", "molar_flow", positive=True)
    solvent = r.q("solvent_carrier_flow", "molar_flow", positive=True)
    slope = r.number("equilibrium_slope", positive=True)
    stages = r.number("equilibrium_stages", positive=True)
    inlet = r.fraction("inlet_solute_fraction", allow_zero=False)
    r.text("equilibrium_source")
    bounded(inlet, 0, .1, "inlet_solute_fraction", open_low=True)
    bounded(stages, 0, 10000, "equilibrium_stages", open_low=True)
    factor = product(solvent, denominators=(slope, feed)) if mode == "absorption" else product(slope, solvent, denominators=(feed,))
    remaining = stage_ratio(factor, stages)
    outlet = product(inlet, remaining)
    return r.result({"separation_factor": factor, "remaining_fraction": remaining,
                     "removal_fraction": -math.expm1(math.log(remaining)), "outlet_solute_fraction": outlet},
                    {"separation_factor": "1", "remaining_fraction": "1", "removal_fraction": "1", "outlet_solute_fraction": "mole_fraction"},
                    assumptions=["Kremser: 희석 용질·일정 carrier 몰유량·선형 평형·신선한 무용질 상대상", "흡수 m=y_gas/x_liquid; 스트리핑 m=y_gas/x_liquid; 추출 m=x_extract/x_raffinate", "흡수 A=L/(mV), 스트리핑 S=mV/L, 추출 E=mS/F"])


def packed_height(data):
    """Model: HTU/NTU 충전높이 (separation.packed_height).
    
    Operating scope: 선형 구동력 변화·제공된 총괄 HTU
    Equations / numerical basis: NTU=(y_in-y_out)/log_mean_driving_force; Z=HTU*NTU
    Required inputs: inlet_solute_fraction, outlet_solute_fraction, htu, coefficient_source.
    Optional inputs: equilibrium_fraction_at_inlet, equilibrium_fraction_at_outlet.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    inlet = r.fraction("inlet_solute_fraction", allow_zero=False)
    outlet = r.fraction("outlet_solute_fraction", allow_zero=False)
    eq_in = r.fraction("equilibrium_fraction_at_inlet", 0)
    eq_out = r.fraction("equilibrium_fraction_at_outlet", 0)
    htu = r.q("htu", "length", positive=True)
    r.text("coefficient_source")
    if outlet >= inlet:
        raise DesignError("출구 용질분율은 입구보다 작아야 합니다.")
    driving = log_mean(inlet-eq_in, outlet-eq_out)
    ntu = (inlet-outlet)/driving
    return r.result({"ntu": ntu, "packed_height": product(htu, ntu), "log_mean_driving_force": driving},
                    {"ntu": "1", "packed_height": "m", "log_mean_driving_force": "1"},
                    assumptions=["선형 평형·운전선에서 구동력이 선형 변화", "제공된 총괄 HTU 사용, 일정 carrier 유량"])
