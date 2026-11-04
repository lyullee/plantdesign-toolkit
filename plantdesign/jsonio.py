import json
import math

from .errors import DesignError

MAX_JSON_DEPTH = 128


def _check_depth(value):
    """Bound nesting before parsing, independently of CPython recursion behavior.

    String-contained brackets are ignored, including escaped quotes/backslashes.
    The decoder still owns complete syntax validation and bracket matching.
    """
    depth=0;quoted=False;escaped=False
    for character in value:
        if quoted:
            if escaped:escaped=False
            elif character=='\\':escaped=True
            elif character=='"':quoted=False
        elif character=='"':quoted=True
        elif character in '[{':
            depth+=1
            if depth>MAX_JSON_DEPTH:
                raise DesignError(f"JSON 중첩은 최대 {MAX_JSON_DEPTH}단계입니다.",status=400)
        elif character in ']}':depth-=1


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise DesignError(f"중복 JSON 키가 있습니다: {key}", status=400)
        result[key] = value
    return result


def _constant(value):
    raise DesignError(f"JSON에 {value}를 사용할 수 없습니다.", status=400)


def _float(value):
    result = float(value)
    if not math.isfinite(result):
        raise DesignError("JSON 숫자가 유한한 범위를 벗어났습니다.", status=400)
    return result


def loads(value):
    try:
        if isinstance(value,(bytes,bytearray)):
            value=value.decode('utf-8-sig')
        if isinstance(value,str):_check_depth(value)
        return json.loads(value, object_pairs_hook=_pairs, parse_constant=_constant, parse_float=_float)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as exc:
        raise DesignError(f"JSON을 읽을 수 없습니다: {exc}", status=400) from exc
