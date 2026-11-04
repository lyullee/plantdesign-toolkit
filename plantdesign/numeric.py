"""중간 곱셈의 overflow/underflow를 피하고 표현 불가능한 결과를 명시합니다."""

import math

from .errors import DesignError


def range_error(reason):
    return DesignError("계산 결과가 부동소수점 표현 범위를 벗어났습니다.", code="numeric_range_error", details={"reason": reason})


def product(*factors, denominators=()):
    values = (*factors, *denominators)
    if any(not math.isfinite(value) for value in values):
        raise range_error("nonfinite operand")
    if any(value == 0 for value in denominators):
        raise range_error("division by zero")
    if any(value == 0 for value in factors):
        return 0.0
    mantissa, exponent = 1.0, 0
    for value in factors:
        part, power = math.frexp(value)
        mantissa, adjustment = math.frexp(mantissa * part)
        exponent += power + adjustment
    for value in denominators:
        part, power = math.frexp(value)
        mantissa, adjustment = math.frexp(mantissa / part)
        exponent += adjustment - power
    try:
        result = math.ldexp(mantissa, exponent)
    except OverflowError:
        raise range_error("overflow") from None
    if result == 0:
        raise range_error("nonzero result underflowed to zero")
    if not math.isfinite(result):
        raise range_error("overflow")
    return result


def positive_exp(log_value):
    if not math.isfinite(log_value):
        raise range_error("nonfinite logarithm")
    try:
        result = math.exp(log_value)
    except OverflowError:
        raise range_error("overflow") from None
    if result == 0:
        raise range_error("nonzero result underflowed to zero")
    return result
