"""설계 파라미터와 케이스 자료를 한 SQLite 읽기 스냅샷에서 고정합니다."""

import copy

from .database import decode, digest
from .errors import DesignError, NotFound
from .inputs import Inputs
from .registry import get_method
from .service import json_pointer
from .units import SI_UNITS, to_si
from .workflow import collect_dependencies, prepare

MARKERS = {"$param", "$case", "$equipment", "$stream", "$property", "$reference"}


class PlanCompiler:
    def __init__(self, db, case, definition, overrides=None):
        self.db, self.case, self.definition = db, case, definition
        self.defaults = definition.get("parameters", {})
        self.specs = definition.get("parameter_specs", {})
        self.overrides = {} if overrides is None else overrides
        if not isinstance(self.defaults, dict) or not isinstance(self.specs, dict) or not isinstance(self.overrides, dict):
            raise DesignError("parameters·parameter_specs·overrides는 객체여야 합니다.")
        if len(self.defaults) > 256 or any(not isinstance(key, str) or not key.strip() for key in self.defaults):
            raise DesignError("파라미터 이름과 256개 한계를 확인하세요.")
        if set(self.overrides)-set(self.defaults) or set(self.specs)-set(self.defaults):
            raise DesignError("정의되지 않은 파라미터가 있습니다.")
        self.raw_parameters = {**self.defaults, **self.overrides}
        self.parameters, self.parameter_sources, self.resources = {}, {}, {}

    def _parameter(self, name, trail):
        if name not in self.raw_parameters:
            raise DesignError(f"정의되지 않은 파라미터: {name}")
        token = "parameter:"+name
        if token in trail:
            raise DesignError("파라미터 참조가 순환합니다.", code="dependency_cycle")
        if name not in self.parameters:
            sources = []
            value = self.bind(self.raw_parameters[name], sources, (*trail, token), allow_steps=False)
            if name in self.specs:
                r = Inputs(self.specs[name])
                dimension = r.choice("dimension", tuple(SI_UNITS))
                number = to_si(value, dimension, name)
                lower = to_si(r.raw("minimum"), dimension, name+" minimum") if r.has("minimum") else None
                upper = to_si(r.raw("maximum"), dimension, name+" maximum") if r.has("maximum") else None
                exclusive_lower = r.boolean("exclusive_minimum", False)
                exclusive_upper = r.boolean("exclusive_maximum", False)
                integer = r.boolean("integer", False)
                r.finish()
                if lower is not None and upper is not None and lower > upper:
                    raise DesignError(f"{name}: 최소/최대 범위가 뒤집혔습니다.")
                if ((lower is not None and (number < lower or (exclusive_lower and number == lower)))
                        or (upper is not None and (number > upper or (exclusive_upper and number == upper)))):
                    raise DesignError(f"{name}: 파라미터 적용범위를 벗어났습니다.", code="outside_validity_range")
                if integer and (dimension != "dimensionless" or not number.is_integer() or abs(number) > 2**53-1):
                    raise DesignError(f"{name}: 정확한 무차원 정수가 필요합니다.")
                value = (int(number) if integer else number) if dimension == "dimensionless" else {"value": number, "unit": SI_UNITS[dimension]}
            self.parameters[name] = value
            self.parameter_sources[name] = sources
        return copy.deepcopy(self.parameters[name]), copy.deepcopy(self.parameter_sources[name])

    def _record(self, table, key, *, tag=False):
        identity = table+":"+str(key)
        if identity not in self.resources:
            if tag:
                with self.db.connection() as con:
                    row = con.execute(f"SELECT * FROM {table} WHERE case_id=? AND tag=?", (self.case["id"], key)).fetchone()
                if row is None:
                    raise NotFound(f"현재 케이스에 {table} 태그가 없습니다: {key}")
                record = decode(row)
            else:
                record = self.db.get(table, key)
            self.resources[identity] = record
        return self.resources[identity]

    def bind(self, value, sources, trail=(), *, allow_steps=True):
        if len(trail) > 32:
            raise DesignError("자료 참조 깊이 32를 초과했습니다.")
        if isinstance(value, list):
            return [self.bind(item, sources, (*trail, "array"), allow_steps=allow_steps) for item in value]
        if not isinstance(value, dict):
            return copy.deepcopy(value)
        if "$ref" in value:
            if not allow_steps or set(value)-{"$ref", "quantity"}:
                raise DesignError("파라미터·자료 안에서 계산 결과를 참조할 수 없습니다.")
            collect_dependencies(value)
            return copy.deepcopy(value)
        markers = set(value) & MARKERS
        if not markers:
            if any(isinstance(key, str) and key.startswith("$") for key in value):
                raise DesignError("알 수 없는 자료 참조 형식입니다.")
            return {key: self.bind(item, sources, (*trail, "object"), allow_steps=allow_steps) for key, item in value.items()}
        if len(markers) != 1:
            raise DesignError("한 객체에는 자료 참조를 하나만 지정하세요.")
        marker = next(iter(markers))
        if set(value)-{marker, "pointer", "quantity"} or not isinstance(value[marker], str):
            raise DesignError("자료 참조의 키·문자열·pointer를 확인하세요.")
        if "quantity" in value and not isinstance(value["quantity"], bool):
            raise DesignError("quantity는 true/false여야 합니다.")
        key = value[marker]
        pointer = value.get("pointer", "")
        token = marker+":"+key+":"+str(pointer)
        if token in trail:
            raise DesignError("자료 참조가 순환합니다.", code="dependency_cycle")
        chain = (*trail, token)
        if marker == "$param":
            bound, origin = self._parameter(key, chain)
            sources.extend(origin)
            bound = json_pointer(bound, pointer)
            sources.append({"kind": "parameter", "name": key, "pointer": pointer, "value": copy.deepcopy(bound)})
        elif marker == "$case":
            if "pointer" in value:
                raise DesignError("$case 값 자체에 JSON Pointer를 지정하세요.")
            bound = json_pointer(self.case, key)
            sources.append({"kind": "case", "record": self.case, "pointer": key})
            bound = self.bind(bound, sources, chain, allow_steps=False)
        else:
            table = {"$equipment": "equipment", "$stream": "stream", "$property": "property_value", "$reference": "reference_data"}[marker]
            record = self._record(table, key, tag=marker in {"$equipment", "$stream"})
            if marker == "$property":
                if pointer:
                    raise DesignError("$property에는 pointer를 사용하지 않습니다.")
                bound = {"value": record["value"], "unit": record["unit"]}
            else:
                base = record["specification"] if marker == "$equipment" else record["data"] if marker == "$reference" else record
                bound = json_pointer(base, pointer)
                stream_units = {"/mass_flow": "kg/s", "/temperature": "K", "/pressure": "Pa"}
                if marker == "$stream" and pointer in stream_units and bound is not None:
                    bound = {"value": bound, "unit": stream_units[pointer]}
                bound = self.bind(bound, sources, chain, allow_steps=False)
            sources.append({"kind": table, "record": record, "pointer": pointer})
        if value.get("quantity") is False and isinstance(bound, dict) and set(bound) == {"value", "unit"}:
            return bound["value"]
        return copy.deepcopy(bound)

    def compile(self):
        for name in self.raw_parameters:
            self._parameter(name, ())
        steps, bindings = [], {}
        raw_steps = self.definition.get("steps")
        if not isinstance(raw_steps, list):
            raise DesignError("설계 계획에 steps 배열이 필요합니다.")
        for step in raw_steps:
            if not isinstance(step, dict) or "inputs" not in step:
                raise DesignError("설계 단계에 inputs 객체가 필요합니다.")
            if not isinstance(step.get("id"), str):
                raise DesignError("설계 단계 id는 문자열이어야 합니다.")
            sources = []
            inputs = self.bind(step["inputs"], sources)
            steps.append({**step, "inputs": inputs})
            bindings[step.get("id")] = sources
        _, _, by_id, order = prepare({"case_id": self.case["id"], "steps": steps})
        for step in by_id.values():
            method = get_method(step["method"])
            missing = set(method.required_inputs)-set(step["inputs"])
            unknown = set(step["inputs"])-set(method.required_inputs)-set(method.optional_inputs)
            if missing or unknown:
                raise DesignError("설계 단계의 입력 계약이 맞지 않습니다.", details={"step": step["id"], "missing": sorted(missing), "unknown": sorted(unknown)})
        output_sources = []
        outputs = self.bind(self.definition.get("outputs", {}), output_sources)
        if not isinstance(outputs, dict) or not outputs or len(outputs) > 50:
            raise DesignError("선택 결과 outputs는 1~50개의 이름 있는 객체여야 합니다.")
        if any(not isinstance(name, str) or not name.strip() or name.startswith("$") for name in outputs):
            raise DesignError("결과 이름은 비어 있지 않은 문자열이어야 합니다.")
        if collect_dependencies(outputs)-set(by_id):
            raise DesignError("outputs가 존재하지 않는 계산 단계를 참조합니다.")
        local = {key: digest({"method": get_method(by_id[key]["method"]).metadata(), "step": by_id[key], "bindings": bindings[key]}) for key in order}
        return {"parameters": self.parameters, "steps": by_id, "order": order, "outputs": outputs, "bindings": bindings,
                "local_signatures": local, "snapshot": {"case": self.case, "resources": self.resources, "output_bindings": output_sources}}
