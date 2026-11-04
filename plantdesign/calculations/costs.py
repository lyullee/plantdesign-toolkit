import re
import math
from datetime import date

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import positive_exp, product


def currency(r, key="currency", default=None):
    value = r.text(key) if default is None else r.text(key, default)
    if not re.fullmatch(r"[A-Z]{3}", value):
        raise DesignError(f"{key}: USD/KRW 등 대문자 3자리 통화코드를 사용하세요.")
    return value


def iso_date(r, key):
    value = r.text(key)
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("YYYY-MM-DD required")
        return date.fromisoformat(value)
    except ValueError:
        raise DesignError(f"{key}: YYYY-MM-DD 형식이 필요합니다.") from None


def equipment(data):
    """Model: 장치 구매비·보정 (cost.equipment).
    
    Operating scope: 사용자 제공 기준비용·지수; 통화 변경은 환율 필수, 날짜 변경은 비용지수 필수
    Equations / numerical basis: C=Cref*(S/Sref)^n*material*pressure*location*(I/Iref)*fx
    Required inputs: capacity_dimension, capacity, reference_capacity, base_cost, scaling_exponent, base_currency, basis_date, target_date, basis_note.
    Optional inputs: target_currency, material_factor, pressure_factor, location_factor, quantity, base_index, target_index, exchange_rate, minimum_capacity, maximum_capacity, allow_extrapolation.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    dimension = r.choice("capacity_dimension", ("area", "volume", "power", "mass_flow", "volume_flow", "mass", "length"))
    size = r.q("capacity", dimension, positive=True)
    reference_size = r.q("reference_capacity", dimension, positive=True)
    exponent = r.number("scaling_exponent", positive=True)
    base_currency = currency(r, "base_currency")
    base_cost = r.money("base_cost", base_currency, positive=True)
    target_currency = currency(r, "target_currency", base_currency)
    basis_date = iso_date(r, "basis_date")
    target_date = iso_date(r, "target_date")
    basis_note = r.text("basis_note")
    material = r.number("material_factor", 1, positive=True)
    pressure = r.number("pressure_factor", 1, positive=True)
    location = r.number("location_factor", 1, positive=True)
    count = r.integer("quantity", 1, minimum=1)
    warnings = []
    if basis_date != target_date or r.has("base_index") or r.has("target_index"):
        base_index = r.number("base_index", positive=True)
        target_index = r.number("target_index", positive=True)
        index_factor = product(target_index, denominators=(base_index,))
    else:
        index_factor = 1
    if base_currency != target_currency:
        fx = r.number("exchange_rate", positive=True)
    else:
        fx = r.number("exchange_rate", 1, positive=True)
        if fx != 1:
            raise DesignError("동일 통화의 exchange_rate는 1이어야 합니다.")
    allow_extrapolation = r.boolean("allow_extrapolation", False)
    lower = r.q("minimum_capacity", dimension, positive=True) if r.has("minimum_capacity") else None
    upper = r.q("maximum_capacity", dimension, positive=True) if r.has("maximum_capacity") else None
    if lower is not None and upper is not None and lower > upper:
        raise DesignError("minimum_capacity는 maximum_capacity 이하여야 합니다.")
    outside = (lower is not None and size < lower) or (upper is not None and size > upper)
    if outside and not allow_extrapolation:
        raise DesignError("비용상관식의 용량 적용범위를 벗어났습니다.", code="outside_validity_range")
    if outside:
        warnings.append("사용자가 외삽을 허용한 비용 추정값입니다.")
    scaled = positive_exp(math.log(base_cost) + exponent * (math.log(size)-math.log(reference_size)))
    unit_cost = product(scaled, material, pressure, location, index_factor, fx)
    return r.result({"scaled_base_cost": scaled, "index_factor": index_factor,
                     "corrected_unit_cost": unit_cost, "total_purchase_cost": product(unit_cost, count),
                     "currency": target_currency, "basis_date": basis_date.isoformat(),
                     "target_date": target_date.isoformat(), "basis_note": basis_note},
                    {"scaled_base_cost": base_currency, "index_factor": "1", "corrected_unit_cost": target_currency, "total_purchase_cost": target_currency},
                    warnings=warnings, checks={"within_capacity_range": not outside},
                    assumptions=["사용자가 제공한 기준비용·용량지수·보정계수 사용", "환율은 기준통화 1단위당 목표통화", "용량 지수를 0.6으로 자동 가정하지 않음", "계산식의 문헌 출처와 기준 견적의 출처는 별도 관리"])


def capex(data):
    """Model: 설치비·총투자비 (cost.capex).
    
    Operating scope: 설치계수에 구매비 포함; 간접비·OSBL·예비비 별도 집계
    Equations / numerical basis: TCI=fixed_capital+working_capital+land
    Required inputs: currency, basis_date, purchased_equipment, installation_factor.
    Optional inputs: indirect_fraction, contingency_fraction, offsite_cost, working_capital, land_cost.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    code = currency(r)
    items = []
    for value in r.array("purchased_equipment"):
        item = Inputs(value)
        name = item.text("name")
        item_currency = currency(item, default=code)
        cost = item.money("cost", code, nonnegative=True)
        if item_currency != code:
            raise DesignError("CAPEX 입력 비용은 동일 통화·기준일로 보정해 입력하세요.")
        item.finish()
        items.append({"name": name, "cost": cost, "currency": code})
    r.normalized["purchased_equipment"] = items
    basis = iso_date(r, "basis_date")
    installation = r.number("installation_factor", positive=True)
    if installation < 1:
        raise DesignError("installation_factor는 구매비를 포함하는 계수로 1 이상이어야 합니다.")
    indirect_fraction = r.number("indirect_fraction", 0, nonnegative=True)
    contingency_fraction = r.number("contingency_fraction", 0, nonnegative=True)
    offsites = r.money("offsite_cost", code, 0, nonnegative=True)
    working = r.money("working_capital", code, 0, nonnegative=True)
    land = r.money("land_cost", code, 0, nonnegative=True)
    purchased = sum(item["cost"] for item in items)
    installed = product(purchased, installation)
    direct = installed + offsites
    indirect = product(direct, indirect_fraction)
    contingency = product(direct + indirect, contingency_fraction)
    fixed = direct + indirect + contingency
    values = {"purchased_equipment_cost": purchased, "installed_isbl_cost": installed,
              "offsite_cost": offsites, "total_direct_cost": direct, "indirect_cost": indirect,
              "contingency": contingency, "fixed_capital": fixed, "working_capital": working,
              "land_cost": land, "total_capital": fixed + working + land}
    return r.result({**values, "currency": code, "basis_date": basis.isoformat()}, {key: code for key in values},
                    assumptions=["설치계수는 ISBL 구매비를 포함하며 OSBL·간접비·예비비는 포함하지 않음", "간접비는 ISBL 설치비 + OSBL 비용 기준", "예비비는 직접비 + 간접비 기준", "토지비·운전자본은 고정자본과 별도로 합산", "입력 구매비는 동일 기준일로 보정된 값"])


def opex(data):
    """Model: 운영비·단위 제조원가 (cost.opex).
    
    Operating scope: items=[{name,category,annual_quantity,quantity_unit,unit_price,currency?}]
    Equations / numerical basis: annual_cost=sum(quantity*unit_price)
    Required inputs: currency, basis_date, annual_production, production_unit, items.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    code = currency(r)
    basis = iso_date(r, "basis_date")
    production = r.number("annual_production", positive=True)
    production_unit = r.text("production_unit")
    lines, categories = [], {}
    for value in r.array("items"):
        item = Inputs(value)
        name = item.text("name")
        category = item.choice("category", ("raw_material", "utility", "labor", "maintenance", "waste", "other"))
        quantity = item.number("annual_quantity", nonnegative=True)
        quantity_unit = item.text("quantity_unit")
        price = item.money("unit_price", f"{code}/{quantity_unit}", nonnegative=True)
        item_code = currency(item, default=code)
        if item_code != code:
            raise DesignError("OPEX 단가는 동일 통화로 보정해 입력하세요.")
        item.finish()
        cost = product(quantity, price)
        categories[category] = categories.get(category, 0) + cost
        lines.append({"name": name, "category": category, "annual_quantity": quantity,
                      "quantity_unit": quantity_unit, "unit_price": price, "annual_cost": cost, "currency": code})
    r.normalized["items"] = lines
    total = sum(categories.values())
    return r.result({"items": lines, "cost_by_category": categories, "annual_operating_cost": total,
                     "unit_production_cost": product(total, denominators=(production,)), "currency": code, "basis_date": basis.isoformat()},
                    {"items.annual_cost": f"{code}/year", "cost_by_category": f"{code}/year",
                     "annual_operating_cost": f"{code}/year", "unit_production_cost": f"{code}/{production_unit}"},
                    assumptions=["annual_quantity와 unit_price는 동일 quantity_unit 기준", "고정 연간 비용은 annual_quantity=1, quantity_unit=year로 입력", "감가상각·금융비용·세금은 현재 OPEX 집계에 자동 포함하지 않음"])
