from ..errors import DesignError
from ..inputs import Inputs
from ..units import finite_number, to_si
from ..numeric import product
import math


def mass_stream(data):
    r = Inputs(data)
    name = r.text("name", "stream")
    flow = r.q("mass_flow", "mass_flow", nonnegative=True)
    composition = r.mapping("composition")
    if not composition:
        raise DesignError("composition에 성분별 질량분율이 필요합니다.")
    normalized = {}
    for component, value in composition.items():
        if not isinstance(component, str) or not component.strip():
            raise DesignError("성분 식별자는 비어 있지 않은 문자열이어야 합니다.")
        fraction = to_si(value, "dimensionless", component)
        if not 0 <= fraction <= 1:
            raise DesignError(f"{component}: 질량분율은 0~1이어야 합니다.")
        normalized[component] = fraction
    total = sum(normalized.values())
    if abs(total - 1) > 1e-8:
        raise DesignError("질량분율 합은 1이어야 합니다.", details={"sum": total})
    normalized = {key: value / total for key, value in normalized.items()}
    r.finish()
    return {"name": name, "mass_flow": flow, "composition": normalized}


def mix(data):
    """Model: 질량기준 혼합 (balance.mix).
    
    Operating scope: 비반응 정상 혼합; streams=[{name,mass_flow,composition}]
    Equations / numerical basis: 성분별 질량 보존
    Required inputs: streams.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    streams = [mass_stream(item) for item in r.array("streams")]
    r.normalized["streams"] = streams
    total = math.fsum(stream["mass_flow"] for stream in streams)
    if total <= 0:
        raise DesignError("혼합 유량의 합이 양수여야 합니다.")
    components = {}
    for stream in streams:
        for key, fraction in stream["composition"].items():
            components[key] = math.fsum((components.get(key, 0), product(fraction, stream["mass_flow"])))
    return r.result({"mass_flow": total, "component_mass_flows": components,
                     "composition": {key: product(flow, denominators=(total,)) for key, flow in components.items()},
                     "mass_balance_residual": total - sum(components.values())},
                    {"mass_flow": "kg/s", "component_mass_flows": "kg/s", "composition": "mass_fraction", "mass_balance_residual": "kg/s"},
                    assumptions=["정상상태·비반응 혼합", "조성은 질량분율", "온도·엔탈피 혼합은 별도 열수지 필요"])


def split(data):
    """Model: 질량기준 분할 (balance.split).
    
    Operating scope: splits=[{name,fraction}]; 성분 선택성이 없는 분할
    Equations / numerical basis: 분할비 합=1
    Required inputs: stream, splits.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    stream = mass_stream(r.mapping("stream"))
    r.normalized["stream"] = stream
    outlets, normalized, names = [], [], set()
    for item in r.array("splits"):
        s = Inputs(item)
        name = s.text("name")
        if name in names:
            raise DesignError("분할 스트림 이름은 중복될 수 없습니다.")
        names.add(name)
        fraction = s.fraction("fraction")
        s.finish()
        normalized.append({"name": name, "fraction": fraction})
    total = sum(item["fraction"] for item in normalized)
    if abs(total - 1) > 1e-8:
        raise DesignError("분할비 합은 1이어야 합니다.", details={"sum": total})
    for item in normalized:
        outlets.append({"name": item["name"], "mass_flow": product(stream["mass_flow"], item["fraction"], denominators=(total,)),
                        "composition": stream["composition"].copy()})
    r.normalized["splits"] = normalized
    return r.result({"outlets": outlets, "mass_balance_residual": stream["mass_flow"] - sum(item["mass_flow"] for item in outlets)},
                    {"outlets.mass_flow": "kg/s", "outlets.composition": "mass_fraction", "mass_balance_residual": "kg/s"},
                    assumptions=["성분별 선택성이 없는 단순 분할"])


def reaction(data):
    """Model: 전환율 기준 단일 반응 (balance.reaction).
    
    Operating scope: 반응물 계수 음수·생성물 양수; 분자량 기준 질량수지 검사
    Equations / numerical basis: n_out=n_in+nu*extent
    Required inputs: component_molar_flows, stoichiometry, molecular_weights, key_reactant, conversion.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    flows = {key: to_si(value, "molar_flow", key) for key, value in r.mapping("component_molar_flows").items()}
    stoich = {key: finite_number(value, key) for key, value in r.mapping("stoichiometry").items()}
    weights = {key: to_si(value, "molar_mass", key) for key, value in r.mapping("molecular_weights").items()}
    reactant = r.text("key_reactant")
    conversion = r.fraction("conversion")
    species = set(flows) | set(stoich)
    if not species or any(not isinstance(key, str) or not key.strip() for key in species):
        raise DesignError("성분 식별자가 필요합니다.")
    if any(value < 0 for value in flows.values()) or not species <= set(weights) or any(weights[key] <= 0 for key in species):
        raise DesignError("모든 성분에 음수가 아닌 몰유량과 양의 분자량이 필요합니다.")
    if stoich.get(reactant, 0) >= 0 or flows.get(reactant, 0) <= 0 or not any(value > 0 for value in stoich.values()):
        raise DesignError("양의 공급량을 가진 기준 반응물의 계수는 음수이고 생성물 계수는 양수여야 합니다.")
    stoich_mass = math.fsum(product(coefficient, weights[key]) for key, coefficient in stoich.items())
    mass_scale = math.fsum(abs(product(coefficient, weights[key])) for key, coefficient in stoich.items())
    if abs(stoich_mass) > 1e-6 * mass_scale:
        raise DesignError("화학양론 계수와 분자량의 질량수지가 맞지 않습니다.", details={"stoichiometric_mass_residual": stoich_mass})
    extent = product(flows[reactant], conversion, denominators=(-stoich[reactant],))
    reaction_flows = {key: product(stoich.get(key, 0), extent) for key in species}
    outlets = {key: math.fsum((flows.get(key, 0), reaction_flows[key])) for key in species}
    if any(value < -1e-12 * max(abs(flows.get(key, 0)), abs(reaction_flows[key])) for key, value in outlets.items()):
        raise DesignError("지정 전환율에서 다른 반응물이 부족합니다.", code="infeasible_design")
    outlets = {key: max(0, value) for key, value in outlets.items()}
    component_mass = {key: product(value, weights[key]) for key, value in outlets.items()}
    inlet_mass = math.fsum(product(flow, weights[key]) for key, flow in flows.items())
    outlet_mass = math.fsum(component_mass.values())
    r.normalized.update(component_molar_flows=flows, stoichiometry=stoich, molecular_weights=weights)
    return r.result({"reaction_extent": extent, "component_molar_flows": outlets,
                     "component_mass_flows": component_mass, "mass_flow": outlet_mass,
                     "composition": {key: product(value, denominators=(outlet_mass,)) for key, value in component_mass.items()},
                     "mass_balance_residual": outlet_mass - inlet_mass},
                    {"reaction_extent": "mol/s", "component_molar_flows": "mol/s", "component_mass_flows": "kg/s",
                     "mass_flow": "kg/s", "composition": "mass_fraction", "mass_balance_residual": "kg/s"},
                    assumptions=["단일 반응의 지정 전환율 모델", "화학양론 계수는 반응물 음수·생성물 양수", "반응속도·평형·열수지는 별도"])
