import math

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import product

GRAVITY = 9.80665


def darcy_factor(reynolds, relative_roughness):
    if reynolds < 2300:
        return 64 / reynolds, "laminar"
    if reynolds < 4000:
        raise DesignError("천이영역(Re 2300~4000)은 현재 배관 모듈의 적용범위 밖입니다.", code="outside_validity_range")
    if relative_roughness > .05:
        raise DesignError("상대조도 0.05 초과는 현재 상관식 적용범위 밖입니다.", code="outside_validity_range")
    factor = .02
    for _ in range(100):
        updated = (-2 * math.log10(relative_roughness / 3.7 + 2.51 / (reynolds * math.sqrt(factor)))) ** -2
        if abs(updated - factor) < 1e-12:
            return updated, "turbulent"
        factor = updated
    raise DesignError("Colebrook 마찰계수가 수렴하지 않았습니다.", code="not_converged")


def pipe(data):
    """Model: 배관 압력손실 (hydraulics.pipe).
    
    Operating scope: volume_flow/mass_flow 중 하나 필수; 정상 단상 비압축성 Newtonian 유체; 천이영역 제외
    Equations / numerical basis: Darcy-Weisbach; Colebrook; laminar f=64/Re
    Required inputs: density, viscosity, internal_diameter, length.
    Optional inputs: volume_flow, mass_flow, roughness, minor_loss_coefficient, fittings, max_velocity, max_pressure_drop.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    density = r.q("density", "density", positive=True)
    viscosity = r.q("viscosity", "viscosity", positive=True)
    if r.has("volume_flow") == r.has("mass_flow"):
        raise DesignError("volume_flow 또는 mass_flow 중 하나를 지정하세요.")
    flow = r.q("volume_flow", "volume_flow", positive=True) if r.has("volume_flow") else product(r.q("mass_flow", "mass_flow", positive=True), denominators=(density,))
    diameter = r.q("internal_diameter", "length", positive=True)
    length = r.q("length", "length", nonnegative=True)
    roughness = r.q("roughness", "length", 0, nonnegative=True)
    loss_k = r.number("minor_loss_coefficient", 0, nonnegative=True)
    fittings = []
    for item in r.array("fittings", [], nonempty=False):
        f = Inputs(item)
        name = f.text("name", "fitting")
        count = f.integer("count", 1, minimum=1)
        coefficient = f.number("k", nonnegative=True)
        f.finish()
        loss_k += count * coefficient
        fittings.append({"name": name, "count": count, "k": coefficient})
    r.normalized["fittings"] = fittings
    relative_roughness = product(roughness, denominators=(diameter,))
    if relative_roughness > .05:
        raise DesignError("상대조도 0.05 초과는 현재 배관 모듈의 적용범위 밖입니다.", code="outside_validity_range")
    velocity = product(4, flow, denominators=(math.pi, diameter, diameter))
    reynolds = product(density, velocity, diameter, denominators=(viscosity,))
    factor, regime = darcy_factor(reynolds, relative_roughness)
    if regime == "laminar":
        friction_drop = product(32, viscosity, length, velocity, denominators=(diameter, diameter))
    else:
        friction_drop = product(factor, length, density, velocity, velocity, .5, denominators=(diameter,))
    minor_drop = product(loss_k, density, velocity, velocity, .5)
    total_drop = math.fsum((friction_drop, minor_drop))
    checks, warnings = {}, []
    if r.has("max_velocity"):
        maximum = r.q("max_velocity", "velocity", positive=True)
        checks["velocity_within_limit"] = velocity <= maximum
        if velocity > maximum:
            warnings.append("지정한 최대 유속을 초과합니다.")
    if r.has("max_pressure_drop"):
        maximum = r.q("max_pressure_drop", "pressure_difference", nonnegative=True)
        checks["pressure_drop_within_limit"] = total_drop <= maximum
        if total_drop > maximum:
            warnings.append("지정한 최대 압력손실을 초과합니다.")
    return r.result({
        "volume_flow": flow, "mass_flow": product(flow, density), "velocity": velocity,
        "reynolds": reynolds, "darcy_friction_factor": factor, "flow_regime": regime,
        "total_minor_loss_coefficient": loss_k, "friction_pressure_drop": friction_drop,
        "minor_pressure_drop": minor_drop, "total_pressure_drop": total_drop,
        "head_loss": product(total_drop, denominators=(density, GRAVITY)),
    }, {"volume_flow": "m3/s", "mass_flow": "kg/s", "velocity": "m/s", "reynolds": "1",
        "darcy_friction_factor": "1", "friction_pressure_drop": "Pa", "minor_pressure_drop": "Pa",
        "total_pressure_drop": "Pa", "head_loss": "m", "total_minor_loss_coefficient": "1"},
        warnings=warnings, checks=checks,
        assumptions=["정상상태 단상 비압축성 Newtonian 유체", "Darcy 마찰계수 사용; Fanning 계수와 구분", "관경은 실제 내경", "정수두·경계 압력차는 펌프 모듈에서 별도 계산"])


def pump(data):
    """Model: 펌프 양정·동력 (pump.size).
    
    Operating scope: 지정 효율의 예비 선정; NPSH는 흡입 플랜지 정압 기준
    Equations / numerical basis: H=deltaP/(rho*g)+deltaZ+loss/(rho*g); P=rho*g*Q*H/efficiency
    Required inputs: volume_flow, density, source_pressure, destination_pressure, pump_efficiency.
    Optional inputs: elevation_difference, pressure_losses, motor_efficiency, head_margin_fraction, suction_absolute_pressure, vapor_pressure, suction_velocity, npsh_required, npsh_margin.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    flow = r.q("volume_flow", "volume_flow", positive=True)
    density = r.q("density", "density", positive=True)
    source_pressure = r.q("source_pressure", "pressure", positive=True)
    destination_pressure = r.q("destination_pressure", "pressure", positive=True)
    elevation = r.q("elevation_difference", "length", 0)
    losses = r.q("pressure_losses", "pressure_difference", 0, nonnegative=True)
    efficiency = r.fraction("pump_efficiency", allow_zero=False)
    motor_efficiency = r.fraction("motor_efficiency", 1, allow_zero=False)
    design_margin = r.number("head_margin_fraction", 0, nonnegative=True)
    boundary_head = product(destination_pressure-source_pressure, denominators=(density, GRAVITY))
    system_head = math.fsum((boundary_head, elevation, product(losses, denominators=(density, GRAVITY))))
    design_head = product(max(0, system_head), 1 + design_margin)
    hydraulic_power = product(density, GRAVITY, flow, design_head)
    shaft_power = product(hydraulic_power, denominators=(efficiency,))
    values = {"system_head": system_head, "design_head": design_head,
              "hydraulic_power": hydraulic_power, "shaft_power": shaft_power,
              "electric_power": product(shaft_power, denominators=(motor_efficiency,))}
    units = {"system_head": "m", "design_head": "m", "hydraulic_power": "W", "shaft_power": "W", "electric_power": "W"}
    checks, warnings = {}, []
    if system_head <= 0:
        warnings.append("경계조건상 추가 펌프 양정이 필요하지 않습니다. 소요 동력은 0으로 계산했습니다.")
    npsh_fields = {"suction_absolute_pressure", "vapor_pressure", "suction_velocity", "npsh_required", "npsh_margin"}
    if any(r.has(key) for key in npsh_fields):
        suction = r.q("suction_absolute_pressure", "pressure", positive=True)
        vapor = r.q("vapor_pressure", "pressure", nonnegative=True)
        velocity = r.q("suction_velocity", "velocity", 0, nonnegative=True)
        available = math.fsum((product(suction-vapor, denominators=(density, GRAVITY)), product(velocity, velocity, denominators=(2, GRAVITY))))
        values["npsh_available"] = available
        units["npsh_available"] = "m"
        checks["npsh_available_nonnegative"] = available >= 0
        if available < 0:
            warnings.append("가용 NPSH가 음수입니다. 지정 흡입조건을 재검토하세요.")
        if r.has("npsh_required"):
            required = r.q("npsh_required", "length", nonnegative=True)
            margin = r.q("npsh_margin", "length", 0, nonnegative=True)
            values["npsh_surplus"] = available - required
            units["npsh_surplus"] = "m"
            checks["npsh_margin_satisfied"] = available >= required + margin
            if not checks["npsh_margin_satisfied"]:
                warnings.append("제조사 요구 NPSH와 지정 여유를 만족하지 않습니다.")
        elif r.has("npsh_margin"):
            raise DesignError("npsh_margin을 지정하려면 제조사의 npsh_required가 필요합니다.")
    return r.result(values, units, warnings=warnings, checks=checks,
        assumptions=["경계의 속도수두 차이는 무시", "elevation_difference는 목적지 액면 높이 - 출발지 액면 높이", "NPSH용 suction_absolute_pressure는 펌프 흡입 플랜지의 정압", "효율·NPSH required는 사용자 또는 제조사 제공값"])
