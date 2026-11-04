from .errors import DesignError
from . import VERIFICATION_STATUS
from .units import SI_UNITS, finite_number, to_si

MISSING = object()


class Inputs:
    def __init__(self, data):
        if not isinstance(data, dict):
            raise DesignError("입력은 JSON 객체여야 합니다.")
        self.data = data
        self.normalized = {}
        self.input_units = {}
        self.consumed = set()

    def has(self, key):
        return key in self.data

    def raw(self, key, default=MISSING):
        self.consumed.add(key)
        value = self.data.get(key, default)
        if value is MISSING:
            raise DesignError(f"필수 입력이 없습니다: {key}")
        self.normalized[key] = value
        return value

    def q(self, key, dimension, default=MISSING, *, positive=False, nonnegative=False):
        value = to_si(self.raw(key, default), dimension, key)
        self._range(key, value, positive, nonnegative)
        self.normalized[key] = value
        self.input_units[key] = SI_UNITS[dimension]
        return value

    def number(self, key, default=MISSING, *, positive=False, nonnegative=False):
        value = finite_number(self.raw(key, default), key)
        self._range(key, value, positive, nonnegative)
        self.normalized[key] = value
        return value

    def integer(self, key, default=MISSING, *, minimum=0):
        value = self.raw(key, default)
        if isinstance(value, bool):
            raise DesignError(f"{key}: 정수가 필요합니다.")
        if not isinstance(value, int):
            value = finite_number(value, key)
            if not value.is_integer() or abs(value) > 2**53 - 1:
                raise DesignError(f"{key}: 정확하게 표현 가능한 정수가 필요합니다.")
            value = int(value)
        if value < minimum or value > 2**63 - 1:
            raise DesignError(f"{key}: {minimum} 이상의 정수가 필요합니다.")
        self.normalized[key] = value
        return value

    def money(self, key, unit, default=MISSING, *, positive=False, nonnegative=False):
        value = self.raw(key, default)
        if isinstance(value, dict):
            if set(value) != {"value", "unit"} or value["unit"] != unit:
                raise DesignError(f"{key}: {unit} 기준 금액이 필요합니다. 통화·가격 단위 자동 환산은 하지 않습니다.")
            value = value["value"]
        value = finite_number(value, key)
        self._range(key, value, positive, nonnegative)
        self.normalized[key] = value
        self.input_units[key] = unit
        return value

    def fraction(self, key, default=MISSING, *, allow_zero=True):
        value = self.q(key, "dimensionless", default)
        if not (0 <= value <= 1) or (not allow_zero and value == 0):
            raise DesignError(f"{key}: {'0 초과 ' if not allow_zero else ''}1 이하의 비율이 필요합니다.")
        return value

    def text(self, key, default=MISSING):
        value = self.raw(key, default)
        if not isinstance(value, str) or not value.strip():
            raise DesignError(f"{key}: 비어 있지 않은 문자열이 필요합니다.")
        self.normalized[key] = value.strip()
        return value.strip()

    def choice(self, key, choices, default=MISSING):
        value = self.text(key, default)
        if value not in choices:
            raise DesignError(f"{key}: 허용값은 {', '.join(choices)}입니다.")
        return value

    def boolean(self, key, default=MISSING):
        value = self.raw(key, default)
        if not isinstance(value, bool):
            raise DesignError(f"{key}: true/false가 필요합니다.")
        return value

    def array(self, key, default=MISSING, *, nonempty=True):
        value = self.raw(key, default)
        if not isinstance(value, list) or (nonempty and not value):
            raise DesignError(f"{key}: {'비어 있지 않은 ' if nonempty else ''}배열이 필요합니다.")
        return value

    def mapping(self, key, default=MISSING):
        value = self.raw(key, default)
        if not isinstance(value, dict):
            raise DesignError(f"{key}: JSON 객체가 필요합니다.")
        return value

    def finish(self):
        unknown = set(self.data) - self.consumed
        if unknown:
            raise DesignError("알 수 없는 입력 항목이 있습니다.", details={"fields": sorted(unknown)})

    def result(self, values, units, *, warnings=None, assumptions=None, checks=None):
        self.finish()
        return {
            "values": values,
            "units": units,
            "normalized_inputs": self.normalized,
            "input_units": self.input_units,
            "warnings": warnings or [],
            "assumptions": assumptions or [],
            "checks": checks or {},
            "verification_status": VERIFICATION_STATUS,
        }

    @staticmethod
    def _range(key, value, positive, nonnegative):
        if positive and value <= 0:
            raise DesignError(f"{key}: 양수여야 합니다.")
        if nonnegative and value < 0:
            raise DesignError(f"{key}: 0 이상이어야 합니다.")
