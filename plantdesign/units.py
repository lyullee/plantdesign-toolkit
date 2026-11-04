"""SI 정규화. 숫자 단독 입력은 해당 차원의 SI 단위로 해석합니다."""

import math
from dataclasses import dataclass

from .errors import DesignError
from .numeric import product


@dataclass(frozen=True)
class Unit:
    dimension: str
    factor: float
    offset: float = 0.0


UNITS = {}
SI_UNITS = {}


def _add(dimension, si, definitions):
    SI_UNITS[dimension] = si
    for names, factor, *offset in definitions:
        for name in names.split("|"):
            UNITS[name] = Unit(dimension, factor, offset[0] if offset else 0.0)


_add("length", "m", [("m", 1), ("mm", .001), ("um|µm", 1e-6), ("cm", .01), ("ft", .3048), ("in", .0254)])
_add("area", "m2", [("m2|m²", 1), ("ft2|ft²", .09290304), ("cm2", .0001)])
_add("volume", "m3", [("m3|m³", 1), ("L|l", .001), ("USgal", .003785411784)])
_add("time", "s", [("s", 1), ("min", 60), ("h|hr", 3600), ("day|d", 86400), ("year", 365.25*86400)])
_add("mass", "kg", [("kg", 1), ("g", .001), ("t|tonne", 1000), ("lb", .45359237)])
_add("mass_flow", "kg/s", [("kg/s", 1), ("kg/h|kg/hr", 1/3600), ("t/h", 1000/3600), ("lb/h", .45359237/3600)])
_add("molar_flow", "mol/s", [("mol/s", 1), ("kmol/s", 1000), ("kmol/h", 1000/3600), ("mol/h", 1/3600)])
_add("molar_mass", "kg/mol", [("kg/mol", 1), ("g/mol|kg/kmol", .001)])
_add("volume_flow", "m3/s", [("m3/s", 1), ("m3/h", 1/3600), ("L/s", .001), ("L/min", .001/60), ("USgpm", .003785411784/60)])
_add("pressure", "Pa", [("Pa", 1), ("kPa|kPaa", 1000), ("MPa", 1e6), ("bar|bara", 1e5), ("atm", 101325), ("psi|psia", 6894.757293168)])
_add("temperature", "K", [("K", 1), ("degC|°C|C", 1, 273.15), ("degF|°F|F", 5/9, 255.3722222222222)])
_add("temperature_difference", "delta_K", [("delta_K|delta_degC", 1), ("delta_degF", 5/9)])
_add("density", "kg/m3", [("kg/m3|kg/m³", 1), ("g/cm3", 1000), ("lb/ft3", 16.01846337396014)])
_add("viscosity", "Pa*s", [("Pa*s|Pa.s", 1), ("mPa*s|cP", .001)])
_add("heat_capacity", "J/(kg*K)", [("J/(kg*K)", 1), ("kJ/(kg*K)", 1000)])
_add("specific_energy", "J/kg", [("J/kg", 1), ("kJ/kg", 1000), ("kWh/t", 3600)])
_add("power", "W", [("W", 1), ("kW", 1000), ("MW", 1e6), ("hp", 745.6998715822702)])
_add("heat_transfer_coefficient", "W/(m2*K)", [("W/(m2*K)", 1), ("kW/(m2*K)", 1000)])
_add("thermal_conductivity", "W/(m*K)", [("W/(m*K)", 1)])
_add("velocity", "m/s", [("m/s", 1), ("ft/s", .3048), ("mm/year", .001/(365.25*86400))])
_add("frequency", "Hz", [("Hz|rps|1/s", 1), ("rpm", 1/60)])
_add("pressure_gradient", "Pa/m", [("Pa/m", 1), ("kPa/m", 1000)])
_add("specific_resistance", "m/kg", [("m/kg", 1)])
_add("inverse_length", "1/m", [("1/m", 1)])
_add("mass_flux", "kg/(m2*s)", [("kg/(m2*s)", 1), ("kg/(m2*h)", 1/3600)])
_add("torque", "N*m", [("N*m", 1)])
_add("valve_capacity", "Kv", [("Kv", 1), ("Cv", .003785411784*60/math.sqrt(6894.757293168/1e5))])
_add("dimensionless", "1", [("1", 1), ("%", .01)])
SI_UNITS["pressure_difference"] = "Pa"
GAUGE_UNITS = {"barg": 1e5, "kPag": 1000, "psig": 6894.757293168}


def finite_number(value, name="value"):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DesignError(f"{name}: 유한한 숫자가 필요합니다.")
    try:
        result = float(value)
    except (OverflowError, ValueError):
        raise DesignError(f"{name}: 숫자 범위를 벗어났습니다.") from None
    if not math.isfinite(result):
        raise DesignError(f"{name}: NaN/무한대는 허용하지 않습니다.")
    return result


def to_si(value, dimension, name="value"):
    if dimension not in SI_UNITS:
        raise DesignError(f"지원하지 않는 차원: {dimension}")
    if not isinstance(value, dict):
        result = finite_number(value, name)
    else:
        unknown = set(value) - {"value", "unit", "atmospheric_pressure"}
        if unknown or "value" not in value or "unit" not in value:
            raise DesignError(f"{name}: value/unit 형식을 확인하세요.", details={"unknown_fields": sorted(unknown)})
        number = finite_number(value["value"], name)
        unit_name = value["unit"]
        if not isinstance(unit_name, str):
            raise DesignError(f"{name}.unit: 문자열이 필요합니다.")
        if unit_name in GAUGE_UNITS:
            if dimension != "pressure" or "atmospheric_pressure" not in value:
                raise DesignError(f"{name}: 게이지압은 절대압 변환에 사용할 atmospheric_pressure가 필요합니다.")
            atmosphere = to_si(value["atmospheric_pressure"], "pressure", "atmospheric_pressure")
            if atmosphere <= 0:
                raise DesignError("atmospheric_pressure는 양수여야 합니다.")
            result = product(number, GAUGE_UNITS[unit_name]) + atmosphere
        else:
            if "atmospheric_pressure" in value:
                raise DesignError(f"{name}: atmospheric_pressure는 게이지압 단위에만 사용합니다.")
            unit = UNITS.get(unit_name)
            if unit is None:
                raise DesignError(f"{name}: 지원하지 않는 단위 {unit_name!r}")
            if dimension == "pressure_difference" and unit.dimension == "pressure":
                result = product(number, unit.factor)
            elif dimension == "temperature_difference" and unit_name == "K":
                result = number
            elif unit.dimension != dimension:
                raise DesignError(f"{name}: {dimension} 차원에 {unit_name} 단위를 사용할 수 없습니다.")
            else:
                result = product(number, unit.factor) + unit.offset
    if not math.isfinite(result):
        raise DesignError(f"{name}: SI 변환 결과가 숫자 범위를 벗어났습니다.")
    if dimension in {"temperature", "pressure"} and result < 0:
        raise DesignError(f"{name}: 절대온도·절대압은 음수가 될 수 없습니다.")
    return result


def convert(value, source_unit, target_unit, atmospheric_pressure=None):
    source = UNITS.get(source_unit)
    target = UNITS.get(target_unit)
    source_dimension = "pressure" if source_unit in GAUGE_UNITS else (source.dimension if source else None)
    target_dimension = "pressure" if target_unit in GAUGE_UNITS else (target.dimension if target else None)
    if source_dimension is None or source_dimension != target_dimension:
        raise DesignError("변환할 단위의 차원이 일치하지 않습니다.")
    supplied = {"value": value, "unit": source_unit}
    if source_unit in GAUGE_UNITS:
        supplied["atmospheric_pressure"] = atmospheric_pressure
    si = to_si(supplied, source_dimension)
    if target_unit in GAUGE_UNITS:
        if atmospheric_pressure is None:
            raise DesignError("게이지압 출력에는 atmospheric_pressure가 필요합니다.")
        atmosphere = to_si(atmospheric_pressure, "pressure")
        if atmosphere <= 0:
            raise DesignError("atmospheric_pressure는 양수여야 합니다.")
        return product(si-atmosphere, denominators=(GAUGE_UNITS[target_unit],))
    return product(si-target.offset, denominators=(target.factor,))
