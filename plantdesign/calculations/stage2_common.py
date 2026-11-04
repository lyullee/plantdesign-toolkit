import math

from ..errors import DesignError
from ..numeric import product
from ..units import finite_number, to_si


def bounded(value, low, high, name, *, open_low=False, open_high=False):
    if value < low or value > high or (open_low and value == low) or (open_high and value == high):
        raise DesignError(f"{name}: 적용범위 {low}~{high}를 확인하세요.", code="outside_validity_range")
    return value


def fractions(values, name="composition"):
    if not isinstance(values, dict) or not values:
        raise DesignError(f"{name}: 성분별 분율 객체가 필요합니다.")
    result = {}
    for key, value in values.items():
        if not isinstance(key, str) or not key.strip():
            raise DesignError(f"{name}: 성분 ID가 필요합니다.")
        result[key] = bounded(to_si(value, "dimensionless", key), 0, 1, key)
    total = math.fsum(result.values())
    if abs(total-1) > 1e-8:
        raise DesignError(f"{name}: 분율의 합은 1이어야 합니다.")
    return {key: product(value, denominators=(total,)) for key, value in result.items()}


def log_mean(a, b):
    if a <= 0 or b <= 0:
        raise DesignError("전달 구동력이 0 이하입니다.", code="infeasible_design")
    if abs(a-b) <= 1e-10*max(a, b):
        return a + (b-a)/2
    relative = (a-b)/b
    denominator = math.log1p(relative) if math.isfinite(relative) and relative > -1 else math.log(a)-math.log(b)
    return (a-b)/denominator


def log_ratio(a, b):
    relative = (a-b)/b
    return math.log1p(relative) if math.isfinite(relative) and abs(relative) < .5 else math.log(a)-math.log(b)


def positive_map(raw, dimension=None):
    result = {key: to_si(value, dimension, key) if dimension else finite_number(value, key) for key, value in raw.items()}
    if any(value <= 0 for value in result.values()):
        raise DesignError("모든 계수는 양수여야 합니다.")
    return result
