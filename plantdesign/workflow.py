"""계산 모듈 연결용 DAG 실행기. 공정 재순환의 수치 수렴 엔진과는 별개입니다."""

import re

from .database import encode, now
from .errors import DesignError
from .inputs import Inputs
from .registry import get_method
from .service import json_pointer


def reference_parts(reference):
    if not isinstance(reference, str) or "#" not in reference:
        raise DesignError("계산 참조는 step_id#/values/key 형식이어야 합니다.")
    step_id, pointer = reference.split("#", 1)
    if not step_id or (pointer and not pointer.startswith("/")):
        raise DesignError("계산 참조의 step_id와 JSON Pointer를 확인하세요.")
    return step_id, pointer


def collect_dependencies(value):
    if isinstance(value, list):
        return set().union(*(collect_dependencies(item) for item in value)) if value else set()
    if not isinstance(value, dict):
        return set()
    if "$ref" in value:
        if set(value) - {"$ref", "quantity"} or ("quantity" in value and not isinstance(value["quantity"], bool)):
            raise DesignError("$ref에는 선택적으로 quantity: true/false만 추가할 수 있습니다.")
        return {reference_parts(value["$ref"])[0]}
    return set().union(*(collect_dependencies(item) for item in value.values())) if value else set()


def resolve(value, context):
    if isinstance(value, list):
        return [resolve(item, context) for item in value]
    if not isinstance(value, dict):
        return value
    if "$ref" in value:
        step_id, pointer = reference_parts(value["$ref"])
        if step_id not in context:
            raise DesignError(f"선행 계산 결과가 없습니다: {step_id}")
        result = json_pointer(context[step_id], pointer)
        tokens = [token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/")] if pointer else []
        if len(tokens) >= 2 and tokens[0] in {"values", "normalized_inputs"} and isinstance(result, (int, float)) and not isinstance(result, bool):
            unit_map = context[step_id].get("units" if tokens[0] == "values" else "input_units", {})
            semantic_path = [token for token in tokens[1:] if not token.isdigit()]
            unit = None
            for key in sorted(unit_map, key=len, reverse=True):
                parts = key.split(".")
                if semantic_path[:len(parts)] == parts:
                    unit = unit_map[key]
                    break
            if value.get("quantity", True) and unit and unit not in {"1", "mass_fraction", "mole_fraction"}:
                return {"value": result, "unit": unit}
        return result
    return {key: resolve(item, context) for key, item in value.items()}


def prepare(data):
    r = Inputs(data)
    name = r.text("name", "공장설계 계산 워크플로")
    case_id = r.raw("case_id", None)
    if case_id is not None and not isinstance(case_id, str):
        raise DesignError("case_id는 문자열이어야 합니다.")
    raw_steps = r.array("steps")
    if len(raw_steps) > 128:
        raise DesignError("한 워크플로의 최대 단계 수는 128개입니다.")
    steps = {}
    for raw in raw_steps:
        s = Inputs(raw)
        step_id = s.text("id")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", step_id) or step_id in steps:
            raise DesignError("단계 id는 영문자로 시작하는 고유한 영문·숫자·밑줄·하이픈 문자열이어야 합니다.")
        method = s.text("method")
        get_method(method)
        inputs = s.mapping("inputs")
        explicit = s.array("depends_on", [], nonempty=False)
        if any(not isinstance(item, str) for item in explicit):
            raise DesignError("depends_on에는 단계 id 문자열만 사용할 수 있습니다.")
        dependencies = set(explicit) | collect_dependencies(inputs)
        s.finish()
        steps[step_id] = {"id": step_id, "method": method, "inputs": inputs, "depends_on": sorted(dependencies)}
    r.finish()
    for step in steps.values():
        if set(step["depends_on"]) - set(steps):
            raise DesignError("존재하지 않는 선행 단계가 있습니다.", details={"step": step["id"]})
    ordered, remaining = [], dict(steps)
    while remaining:
        ready = [key for key, step in remaining.items() if set(step["depends_on"]) <= set(ordered)]
        if not ready:
            raise DesignError("계산 의존성에 순환이 있습니다. 수치 재순환 계산은 현재 지원하지 않습니다.", code="dependency_cycle")
        ordered.extend(ready)
        for key in ready:
            del remaining[key]
    return name, case_id, steps, ordered


def execute(service, data):
    name, case_id, steps, order = prepare(data)
    if case_id is not None:
        service.db.get("design_case", case_id)
    workflow = service.db.insert("workflow_run", {"name": name, "case_id": case_id,
                                 "definition_json": encode({"steps": list(steps.values()), "execution_order": order}),
                                 "status": "running", "created_at": now()})
    context, statuses, run_ids = {}, {}, {}
    try:
        for step_id in order:
            step = steps[step_id]
            failed = [key for key in step["depends_on"] if statuses.get(key) != "succeeded"]
            inputs, error = step["inputs"], None
            if not failed:
                try:
                    inputs = resolve(inputs, context)
                except DesignError as exc:
                    error = exc.as_dict()
            run = service.calculate(step["method"], inputs, case_id, workflow_id=workflow["id"], step_id=step_id,
                                    blocked_reason=f"선행 단계 실패: {', '.join(failed)}" if failed else None,
                                    preflight_error=error, upstream_runs={key: run_ids[key] for key in step["depends_on"]})
            statuses[step_id] = run["status"]
            run_ids[step_id] = run["id"]
            if run["status"] == "succeeded":
                context[step_id] = run["result"]
        failed_steps = [key for key in order if statuses[key] != "succeeded"]
        service.db.finish_workflow(workflow["id"], "failed" if failed_steps else "succeeded",
                                   {"code": "step_failed", "steps": failed_steps} if failed_steps else None)
    except Exception as exc:
        service.db.finish_workflow(workflow["id"], "failed", {"code": "workflow_interrupted", "message": str(exc)})
        raise
    return service.get_resource("workflows", workflow["id"])
