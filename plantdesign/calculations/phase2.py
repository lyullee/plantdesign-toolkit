import math

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import product
from .stage2_common import fractions, log_mean, positive_map


def flash(data):
    """Model: 지정 K값 기액 플래시 (phase.flash).
    
    Operating scope: Rachford-Rice·2상/단일상 판정; K≈1에서는 기화율 미결정 반환
    Equations / numerical basis: sum(z_i*(K_i-1)/(1+beta*(K_i-1)))=0
    Required inputs: feed_molar_flow, temperature, pressure, composition, k_values, coefficient_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    feed = r.q("feed_molar_flow", "molar_flow", positive=True)
    r.q("temperature", "temperature", positive=True)
    r.q("pressure", "pressure", positive=True)
    z = fractions(r.mapping("composition"))
    k = positive_map(r.mapping("k_values"))
    r.text("coefficient_source")
    if set(z) != set(k):
        raise DesignError("composition과 k_values의 성분 ID가 일치해야 합니다.")
    r.normalized.update(composition=z, k_values=k)
    active = [key for key in z if z[key] > 0]
    if all(abs(k[key]-1) <= 1e-12 for key in active):
        return r.result({"phase": "indeterminate", "vapor_fraction": None, "vapor_molar_flow": None,
                         "liquid_molar_flow": None, "liquid_composition": z, "vapor_composition": z},
                        {"vapor_fraction": "1", "vapor_molar_flow": "mol/s", "liquid_molar_flow": "mol/s", "liquid_composition": "mole_fraction", "vapor_composition": "mole_fraction"},
                        warnings=["유효 성분의 K값이 모두 1에 가까워 기화율을 결정할 수 없습니다."], checks={"phase_fraction_determined": False})
    def rr(beta):
        terms = []
        for key in active:
            value = k[key]
            if value >= 1:
                inverse = 1/value
                term = product(z[key], 1-inverse, denominators=((1-beta)*inverse+beta,))
            else:
                term = product(z[key], value-1, denominators=((1-beta)+beta*value,))
            terms.append(term)
        return math.fsum(terms)
    f0, f1 = rr(0), rr(1)
    if f0 <= 0:
        beta, phase, x, y = 0.0, "liquid", z.copy(), None
    elif f1 >= 0:
        beta, phase, x, y = 1.0, "vapor", None, z.copy()
    else:
        lo, hi = 0.0, 1.0
        for _ in range(200):
            beta = lo+(hi-lo)/2
            residual = rr(beta)
            if abs(residual) <= 1e-12:
                break
            if beta == lo or beta == hi:
                raise DesignError("플래시 잔차를 수렴시킬 수 없습니다.", code="not_converged")
            if residual > 0:
                lo = beta
            else:
                hi = beta
        else:
            raise DesignError("플래시 수렴 실패", code="not_converged")
        phase = "two_phase"
        x = {key: product(z[key], denominators=((1-beta)+beta*k[key],)) for key in z}
        y = {key: product(k[key], x[key]) for key in z}
        if abs(math.fsum(x.values())-1) > 1e-10 or abs(math.fsum(y.values())-1) > 1e-10:
            raise DesignError("플래시 상별 조성 합계를 수렴시킬 수 없습니다.", code="not_converged")
    vapor, liquid = product(feed, beta), product(feed, 1-beta)
    residuals = {key: math.fsum((product(feed, z[key]), -product(liquid, x[key]) if x else 0,
                                -product(vapor, y[key]) if y else 0)) for key in z}
    return r.result({"phase": phase, "vapor_fraction": beta, "vapor_molar_flow": vapor, "liquid_molar_flow": liquid,
                     "liquid_composition": x, "vapor_composition": y, "component_balance_residuals": residuals},
                    {"vapor_fraction": "1", "vapor_molar_flow": "mol/s", "liquid_molar_flow": "mol/s",
                     "liquid_composition": "mole_fraction", "vapor_composition": "mole_fraction", "component_balance_residuals": "mol/s"},
                    assumptions=["지정 온도·압력에서 제공된 K값 사용; 자체 물성 예측 없음", "Rachford-Rice 이분법", "단일상에서는 존재하지 않는 상의 조성은 null"], checks={"phase_fraction_determined": True})


def phase_change(data):
    """Model: 응축기·리보일러·증발기 (thermal.phase_change).
    
    Operating scope: mass_flow 또는 molar_flow+molecular_weight; 상변화측 등온
    Equations / numerical basis: Q=m*latent*fraction+sensible; A=Q/(U*F*LMTD)
    Required inputs: mode, latent_heat, saturation_temperature, utility_inlet_temperature, utility_outlet_temperature, overall_coefficient.
    Optional inputs: mass_flow, molar_flow, molecular_weight, phase_change_fraction, correction_factor, area_margin_fraction, additional_heat_duty, utility_specific_energy.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    mode = r.choice("mode", ("condenser", "reboiler", "evaporator"))
    if r.has("mass_flow"):
        mass = r.q("mass_flow", "mass_flow", positive=True)
    else:
        mass = product(r.q("molar_flow", "molar_flow", positive=True), r.q("molecular_weight", "molar_mass", positive=True))
    latent = r.q("latent_heat", "specific_energy", positive=True)
    fraction = r.fraction("phase_change_fraction", 1, allow_zero=False)
    saturation = r.q("saturation_temperature", "temperature", positive=True)
    inlet = r.q("utility_inlet_temperature", "temperature", positive=True)
    outlet = r.q("utility_outlet_temperature", "temperature", positive=True)
    overall = r.q("overall_coefficient", "heat_transfer_coefficient", positive=True)
    correction = r.fraction("correction_factor", 1, allow_zero=False)
    margin = r.number("area_margin_fraction", 0, nonnegative=True)
    sensible = r.q("additional_heat_duty", "power", 0, nonnegative=True)
    if mode == "condenser":
        if inlet >= outlet:
            raise DesignError("응축기의 냉각 유틸리티는 출구 온도가 높아야 합니다.")
        differences = saturation-inlet, saturation-outlet
    else:
        if inlet <= outlet:
            raise DesignError("가열 유틸리티는 입구 온도가 높아야 합니다.")
        differences = inlet-saturation, outlet-saturation
    lmtd = log_mean(*differences)
    heat = math.fsum((product(mass, latent, fraction), sensible))
    area = product(heat, denominators=(overall, correction, lmtd))
    values = {"mass_flow": mass, "heat_duty": heat, "lmtd": lmtd, "required_area": area, "design_area": product(area, 1+margin)}
    units = {"mass_flow": "kg/s", "heat_duty": "W", "lmtd": "delta_K", "required_area": "m2", "design_area": "m2"}
    if r.has("utility_specific_energy"):
        values["utility_mass_flow"] = product(heat, denominators=(r.q("utility_specific_energy", "specific_energy", positive=True),))
        units["utility_mass_flow"] = "kg/s"
    return r.result(values, units, assumptions=["상변화 유체는 지정 포화온도에서 등온", "제공된 잠열·유효 U 사용; 상세 2상 압력손실·혼합물 온도활주는 별도"])


def batch(data):
    """Model: 배치 사이클·생산능력 (batch.capacity).
    
    Operating scope: 독립 병렬 용기·순차 레시피·완성 배치 기준
    Equations / numerical basis: cycle=sum(step times); annual=mass_per_batch*floor(available_time/cycle)*vessels
    Required inputs: batch_product_mass, annual_operating_hours, steps.
    Optional inputs: availability, parallel_vessels, target_annual_mass.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    batch_mass = r.q("batch_product_mass", "mass", positive=True)
    hours = r.number("annual_operating_hours", positive=True)
    if hours > 8784:
        raise DesignError("연간 운전시간은 8784 이하이어야 합니다.")
    availability = r.fraction("availability", 1, allow_zero=False)
    count = r.integer("parallel_vessels", 1, minimum=1)
    steps, seen = [], set()
    for raw in r.array("steps"):
        step = Inputs(raw)
        name = step.text("name")
        duration = step.q("duration", "time", nonnegative=True)
        step.finish()
        if name in seen:
            raise DesignError("배치 단계 이름이 중복됩니다.")
        seen.add(name)
        steps.append({"name": name, "duration": duration})
    cycle = math.fsum(step["duration"] for step in steps)
    if cycle <= 0:
        raise DesignError("배치 사이클 시간은 양수여야 합니다.")
    available = product(hours, 3600, availability)
    per_vessel = math.floor(available/cycle)
    completed = per_vessel*count
    values = {"cycle_time": cycle, "completed_batches_per_vessel": per_vessel, "completed_batches": completed,
              "annual_product_mass": product(batch_mass, completed), "longest_step": max(steps, key=lambda step: step["duration"])["name"]}
    units = {"cycle_time": "s", "completed_batches": "1", "completed_batches_per_vessel": "1", "annual_product_mass": "kg"}
    checks = {}
    if r.has("target_annual_mass"):
        target = r.q("target_annual_mass", "mass", positive=True)
        capacity = product(batch_mass, per_vessel)
        values["required_parallel_vessels"] = math.ceil(target/capacity) if capacity else None
        units["required_parallel_vessels"] = "1"
        checks["target_satisfied"] = values["annual_product_mass"] >= target
    r.normalized["steps"] = steps
    return r.result(values, units, checks=checks, assumptions=["같은 용기에서 모든 단계를 순차 수행", "동일 레시피의 독립 병렬 용기; 용기 간 공유 자원·세척 간섭 없음", "연간 운전시간에 availability를 적용한 뒤 완성 배치만 산정"])
