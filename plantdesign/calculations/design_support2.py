from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import product
from ..units import GAUGE_UNITS, SI_UNITS, UNITS, to_si


def materials(data):
    """Model: 재질·균일 부식 검토 (materials.select).
    
    Operating scope: 제공된 매질·온도·농도·부식률 데이터 범위 내 선별
    Equations / numerical basis: required_corrosion_allowance=corrosion_rate*design_life
    Required inputs: fluid_name, temperature, concentration, design_life, corrosion_allowance, candidates.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    fluid = r.text("fluid_name")
    temperature = r.q("temperature", "temperature", positive=True)
    concentration = r.fraction("concentration")
    life = r.q("design_life", "time", positive=True)
    allowance = r.q("corrosion_allowance", "length", nonnegative=True)
    rows, seen = [], set()
    for raw in r.array("candidates"):
        item = Inputs(raw)
        identity, name = item.text("id"), item.text("name")
        service = item.text("fluid_name")
        t_min = item.q("minimum_temperature", "temperature", positive=True)
        t_max = item.q("maximum_temperature", "temperature", positive=True)
        c_min, c_max = item.fraction("minimum_concentration"), item.fraction("maximum_concentration")
        rate = item.q("corrosion_rate", "velocity", nonnegative=True)
        source = item.text("source_note")
        item.finish()
        if identity in seen or t_min > t_max or c_min > c_max:
            raise DesignError("재질 ID 또는 유효 데이터 범위가 잘못됐습니다.")
        seen.add(identity)
        required = product(rate, life)
        reasons = []
        if service != fluid:
            reasons.append("fluid_mismatch")
        if not t_min <= temperature <= t_max:
            reasons.append("temperature_outside_data")
        if not c_min <= concentration <= c_max:
            reasons.append("concentration_outside_data")
        if required > allowance:
            reasons.append("corrosion_allowance_insufficient")
        rows.append(dict(id=identity, name=name, eligible=not reasons, rejection_reasons=reasons, required_corrosion_allowance=required,
                         corrosion_rate=rate, source_note=source))
    eligible = sorted((row for row in rows if row["eligible"]), key=lambda row: (row["corrosion_rate"], row["id"]))
    return r.result({"eligible_candidates": eligible, "evaluated_candidates": rows},
                    {"eligible_candidates.corrosion_rate": "m/s", "eligible_candidates.required_corrosion_allowance": "m",
                     "evaluated_candidates.corrosion_rate": "m/s", "evaluated_candidates.required_corrosion_allowance": "m"},
                    checks={"eligible_material_available": bool(eligible)}, warnings=[] if eligible else ["입력된 데이터에서 적합 후보를 찾지 못했습니다."],
                    assumptions=["제공된 매질·온도·농도 범위에서만 비교; 외삽하지 않음", "균일 부식률*수명 기준, 피팅·응력부식·오염·기계강도는 별도", "후보 순위는 부식률 기준이며 최종 재질 승인은 별도"])


def controls(data):
    """Model: 계기·제어루프·알람·인터록 초안 (controls.review).
    
    Operating scope: 제공된 태그·범위·설정값·동작의 일관성 검토, 독립 단순 루프
    Equations / numerical basis: range, alarm/trip ordering, tag consistency
    Required inputs: equipment_tags, loops.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    equipment = r.array("equipment_tags")
    if any(not isinstance(tag, str) or not tag.strip() for tag in equipment) or len(set(equipment)) != len(equipment):
        raise DesignError("equipment_tags는 고유한 문자열이어야 합니다.")
    loops, instruments, interlocks, loop_tags, instrument_tags = [], [], [], set(), set()
    allowed_dimensions = {"temperature": {"temperature"}, "pressure": {"pressure"}, "flow": {"mass_flow", "molar_flow", "volume_flow"},
                          "level": {"length", "dimensionless"}, "composition": {"dimensionless"}}
    for raw in r.array("loops"):
        item = Inputs(raw)
        tag, equipment_tag = item.text("loop_tag"), item.text("equipment_tag")
        variable = item.choice("variable", tuple(allowed_dimensions))
        unit = item.text("unit")
        dimension = "pressure" if unit in GAUGE_UNITS else UNITS[unit].dimension if unit in UNITS else None
        if dimension not in allowed_dimensions[variable] or equipment_tag not in equipment or tag in loop_tags:
            raise DesignError("제어 변수의 단위·장치 태그·루프 고유값을 확인하세요.")
        loop_tags.add(tag)
        atmosphere = item.raw("atmospheric_pressure") if item.has("atmospheric_pressure") else None
        if unit in GAUGE_UNITS and atmosphere is None:
            raise DesignError("게이지압 제어범위에는 기준 대기압이 필요합니다.")
        def quantity(key):
            value = item.raw(key)
            if not isinstance(value, dict):
                value = {"value": value, "unit": unit}
                if unit in GAUGE_UNITS:
                    value["atmospheric_pressure"] = atmosphere
            return to_si(value, dimension, key)
        bounds = {key: quantity(key) for key in ("minimum_value", "maximum_value", "setpoint")}
        low, high, sp = bounds["minimum_value"], bounds["maximum_value"], bounds["setpoint"]
        if not low < high or not low <= sp <= high:
            raise DesignError("계기 범위와 설정값이 일치하지 않습니다.")
        for key in ("low_alarm", "high_alarm", "low_trip", "high_trip"):
            if item.has(key):
                value = quantity(key)
                if not low <= value <= high or (key.startswith("low") and value >= sp) or (key.startswith("high") and value <= sp):
                    raise DesignError("알람·트립 값은 계기 범위와 설정값의 방향을 만족해야 합니다.")
                bounds[key] = value
        if ("low_trip" in bounds and "low_alarm" in bounds and bounds["low_trip"] > bounds["low_alarm"]) or ("high_trip" in bounds and "high_alarm" in bounds and bounds["high_trip"] < bounds["high_alarm"]):
            raise DesignError("트립은 알람보다 바깥쪽 경계에 있어야 합니다.")
        tags = {key: item.text(key) for key in ("measurement_tag", "controller_tag", "final_element_tag")}
        for role, instrument in tags.items():
            if instrument in instrument_tags:
                raise DesignError("단순 제어 루프에서는 계기·조작부 태그가 중복될 수 없습니다.")
            instrument_tags.add(instrument)
            instruments.append(dict(tag=instrument, role=role, equipment_tag=equipment_tag, loop_tag=tag))
        for side in ("low", "high"):
            if side+"_trip" in bounds:
                action = item.text(side+"_trip_action")
                interlocks.append(dict(loop_tag=tag, condition="measurement "+("<=" if side == "low" else ">=")+" "+str(bounds[side+"_trip"]),
                                       unit=SI_UNITS[dimension], action=action, review_status="draft"))
        item.finish()
        loops.append(dict(loop_tag=tag, equipment_tag=equipment_tag, variable=variable, **tags,
                          limits={key: {"value": value, "unit": SI_UNITS[dimension]} for key, value in bounds.items()}, review_status="draft"))
    return r.result({"loops": loops, "instrument_index": instruments, "interlocks": interlocks, "review_status": "draft"}, {},
                    assumptions=["사용자가 지정한 장치·계기·알람·트립·동작을 검토하고 초안으로 정리", "단순 독립 루프; cascade·override·SIL·동특성 튜닝은 별도", "각 limits 값은 SI 단위 객체로 보존"])
