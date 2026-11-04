import math

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import positive_exp, product
from .costs import currency


def _annual(r, key, code, years):
    raw = r.raw(key)
    values = raw if isinstance(raw, list) else [raw]*years
    if len(values) != years:
        raise DesignError(f"{key}: 프로젝트 연수와 동일한 길이의 배열이 필요합니다.")
    result = []
    for value in values:
        item = Inputs({"amount": value})
        result.append(item.money("amount", code+"/year", nonnegative=True))
    r.normalized[key] = result
    r.input_units[key] = code+"/year"
    return result


def _discount(value, rate, year):
    return math.copysign(positive_exp(math.log(abs(value))-year*math.log1p(rate)), value) if value else 0.0


def _irr(flows):
    if flows[0] >= 0 or any(value < 0 for value in flows[1:]) or not any(value > 0 for value in flows[1:]):
        return None, "nonconventional_or_no_return"
    def scaled_npv(log_rate):
        terms = [(math.log(abs(value))-year*log_rate, math.copysign(1, value)) for year, value in enumerate(flows) if value]
        maximum = max(value for value, sign in terms)
        return math.fsum(sign*math.exp(value-maximum) for value, sign in terms)
    lo, hi = -32.0, 32.0
    if scaled_npv(lo) <= 0 or scaled_npv(hi) >= 0:
        return None, "outside_irr_search_range"
    for _ in range(200):
        mid = (lo+hi)/2
        residual = scaled_npv(mid)
        if residual > 0:
            lo = mid
        else:
            hi = mid
        if hi-lo < 1e-13:
            break
    return math.expm1((lo+hi)/2), "unique_conventional"


def _payback(flows):
    accumulated = flows[0]
    if accumulated >= 0:
        return 0.0
    for year, value in enumerate(flows[1:], 1):
        if value > 0 and accumulated+value >= 0:
            return year-1+(-accumulated)/value
        accumulated = math.fsum((accumulated, value))
    return None


def _metrics(flows, rate):
    discounted = [_discount(value, rate, year) for year, value in enumerate(flows)]
    irr, status = _irr(flows)
    return dict(npv=math.fsum(discounted), irr=irr, irr_status=status, payback_years=_payback(flows),
                discounted_payback_years=_payback(discounted))


def project(data):
    """Model: 현금흐름·NPV·IRR·회수기간 (economics.project).
    
    Operating scope: 연말 현금흐름·정액 감가상각·제공 세율·균등 원리금; 비전형 현금흐름 IRR 미선택
    Equations / numerical basis: NPV=sum(CF_t/(1+r)^t); after-tax annual project/equity cash flows
    Required inputs: currency, project_years, initial_capital, annual_revenue, annual_operating_cost, discount_rate.
    Optional inputs: working_capital, depreciable_capital, depreciation_residual, depreciation_years, salvage_value, tax_rate, loan_principal, loan_interest_rate, loan_years.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    code = currency(r)
    years = r.integer("project_years", minimum=1)
    dep_years = r.integer("depreciation_years", years, minimum=1)
    if max(years, dep_years) > 200:
        raise DesignError("프로젝트·감가상각 기간은 200년 이하이어야 합니다.")
    capital = r.money("initial_capital", code, positive=True)
    working = r.money("working_capital", code, 0, nonnegative=True)
    depreciable = r.money("depreciable_capital", code, capital, nonnegative=True)
    residual_book = r.money("depreciation_residual", code, 0, nonnegative=True)
    salvage = r.money("salvage_value", code, 0, nonnegative=True)
    tax = r.fraction("tax_rate", 0)
    rate = r.number("discount_rate")
    if rate <= -1 or depreciable > capital or residual_book > depreciable:
        raise DesignError("할인율 > -1, 감가상각잔존가 <= 감가상각기준 <= 초기투자 조건이 필요합니다.")
    revenues = _annual(r, "annual_revenue", code, years)
    expenses = _annual(r, "annual_operating_cost", code, years)
    principal = r.money("loan_principal", code, 0, nonnegative=True)
    loan_rate = r.number("loan_interest_rate", 0, nonnegative=True)
    loan_years = r.integer("loan_years", years, minimum=1)
    if principal > capital or loan_years > years:
        raise DesignError("차입금 <= 초기투자, 대출기간 <= 프로젝트 기간이어야 합니다.")
    payment = 0.0
    if principal:
        payment = principal/loan_years if loan_rate == 0 else product(principal, loan_rate, denominators=(-math.expm1(-loan_years*math.log1p(loan_rate)),))
    straight_line = (depreciable-residual_book)/dep_years
    outstanding, book = principal, depreciable
    project_flows, equity_flows = [-(capital+working)], [-(capital+working-principal)]
    rows = []
    for index, (revenue, expense) in enumerate(zip(revenues, expenses), 1):
        depreciation = min(straight_line, max(book-residual_book, 0)) if index <= dep_years else 0
        book = max(residual_book, book-depreciation)
        interest = product(outstanding, loan_rate) if index <= loan_years else 0
        repayment = min(outstanding, max(payment-interest, 0)) if index < loan_years else outstanding if index == loan_years else 0
        outstanding = max(0, outstanding-repayment)
        ebit = revenue-expense-depreciation
        project_tax = product(max(ebit, 0), tax)
        equity_tax = product(max(ebit-interest, 0), tax)
        terminal = working+salvage-product(max(salvage-book, 0), tax) if index == years else 0
        project_cf = math.fsum((revenue, -expense, -project_tax, terminal))
        equity_cf = math.fsum((revenue, -expense, -equity_tax, -interest, -repayment, terminal))
        project_flows.append(project_cf)
        equity_flows.append(equity_cf)
        rows.append(dict(year=index, revenue=revenue, operating_cost=expense, depreciation=depreciation, book_value=book,
                         loan_interest=interest, loan_repayment=repayment, loan_balance=outstanding,
                         project_tax=project_tax, equity_tax=equity_tax, terminal_recovery=terminal,
                         project_cash_flow=project_cf, equity_cash_flow=equity_cf))
    metrics, equity = _metrics(project_flows, rate), _metrics(equity_flows, rate)
    warnings = [] if metrics["irr"] is not None else ["단일 IRR을 보장하지 않는 현금흐름 또는 탐색범위 밖입니다. IRR은 null로 반환합니다."]
    values = dict(project_cash_flows=project_flows, equity_cash_flows=equity_flows, schedule=rows,
                  npv=metrics["npv"], irr=metrics["irr"], irr_status=metrics["irr_status"], payback_years=metrics["payback_years"],
                  discounted_payback_years=metrics["discounted_payback_years"], equity_npv=equity["npv"], equity_irr=equity["irr"],
                  equity_irr_status=equity["irr_status"], currency=code)
    units = dict(project_cash_flows=code, equity_cash_flows=code, npv=code, equity_npv=code, irr="1", equity_irr="1",
                 payback_years="year", discounted_payback_years="year")
    units.update({"schedule."+key: code for key in rows[0] if key != "year"})
    return r.result(values, units, warnings=warnings, assumptions=["t=0 투자, 연말 현금흐름·할인", "정액 감가상각; 적자 세금/손실 이월 혜택 없음",
                     "최종 운전자본 전액 회수, 처분 이익만 과세; 처분 손실 공제 없음", "차입금은 고정 금리 균등 원리금, 원금 말년 정산",
                     "project NPV/IRR은 무차입 기준, equity는 차입·이자세금효과 반영", "다중 부호변화의 IRR은 임의의 근을 선택하지 않음"])


def sensitivity(data):
    """Model: 시나리오·민감도·손익분기 (economics.sensitivity).
    
    Operating scope: OAT 절대 시나리오, project NPV 기준 비교; 확률분석 별도
    Equations / numerical basis: delta_NPV=NPV_scenario-NPV_base; break-even: project NPV(revenue)=0
    Required inputs: base_inputs, variations.
    Optional inputs: solve_break_even_revenue.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    base = r.mapping("base_inputs")
    baseline = project(base)
    baseline_npv = baseline["values"]["npv"]
    code = baseline["values"]["currency"]
    rows, ranking, seen = [], [], set()
    allowed = {"initial_capital", "annual_revenue", "annual_operating_cost", "discount_rate", "tax_rate", "salvage_value", "working_capital"}
    for raw in r.array("variations"):
        variation = Inputs(raw)
        name = variation.text("name")
        field = variation.choice("field", tuple(sorted(allowed)))
        values = variation.array("values")
        variation.finish()
        if name in seen or len(values) > 20 or len(rows)+len(values) > 100:
            raise DesignError("민감도 이름은 고유해야 하며 변수별 20개·전체 100개 시나리오 이하여야 합니다.")
        seen.add(name)
        impacts = []
        for value in values:
            result = project({**base, field: value})
            npv = result["values"]["npv"]
            rows.append(dict(name=name, field=field, value=value, npv=npv, delta_npv=npv-baseline_npv, irr=result["values"]["irr"]))
            impacts.append(abs(npv-baseline_npv))
        ranking.append(dict(name=name, field=field, maximum_absolute_npv_change=max(impacts)))
    break_even = None
    warnings = []
    if r.boolean("solve_break_even_revenue", True):
        if isinstance(base["annual_revenue"], list) or isinstance(base["annual_operating_cost"], list):
            warnings.append("연도별 배열에서는 단일 연매출 손익분기를 계산하지 않습니다.")
        else:
            def npv_at(revenue):
                return project({**base, "annual_revenue": revenue})["values"]["npv"]
            lo = 0.0
            hi = max(1, baseline["normalized_inputs"]["initial_capital"], *baseline["normalized_inputs"]["annual_operating_cost"])
            if npv_at(0) >= 0:
                break_even = 0.0
            else:
                for _ in range(60):
                    if npv_at(hi) >= 0:
                        break
                    hi = product(hi, 2)
                else:
                    raise DesignError("손익분기 매출의 탐색구간을 찾지 못했습니다.", code="not_converged")
                for _ in range(100):
                    mid = lo+(hi-lo)/2
                    if npv_at(mid) >= 0:
                        hi = mid
                    else:
                        lo = mid
                break_even = (lo+hi)/2
    return r.result({"baseline_npv": baseline_npv, "scenarios": rows, "ranking": sorted(ranking, key=lambda row: -row["maximum_absolute_npv_change"]),
                     "break_even_annual_revenue": break_even, "currency": code},
                    {"baseline_npv": code, "scenarios.npv": code, "scenarios.delta_npv": code, "scenarios.irr": "1",
                     "ranking.maximum_absolute_npv_change": code, "break_even_annual_revenue": code+"/year"}, warnings=warnings,
                    assumptions=["한 번에 한 변수(OAT), 제공된 절대 시나리오 값", "무차입 project NPV 기준 비교·손익분기", "확률 분포·상관관계·Monte Carlo는 별도"])
