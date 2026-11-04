import logging
import json
import re

from .calculations.balance import mass_stream
from .database import Database, digest, encode, now
from .errors import DesignError, NotFound
from .inputs import Inputs
from .registry import METHODS, calculate, get_method
from .units import SI_UNITS
from . import VERIFICATION_STATUS

LOG = logging.getLogger(__name__)
RESOURCES = {
    "projects": ("project", ()), "cases": ("design_case", ("project_id",)),
    "chemicals": ("chemical", ()), "properties": ("property_value", ("chemical_id", "property_name", "dataset_version")),
    "equipment": ("equipment", ("case_id",)), "streams": ("stream", ("case_id",)),
    "connections": ("connection", ("case_id",)), "reference-data": ("reference_data", ("kind",)),
    "runs": ("calculation_run", ("case_id", "workflow_id", "status", "method_slug")),
    "workflows": ("workflow_run", ("case_id", "status")),
    "documents": ("document_revision", ("case_id",)),
    "audit": ("audit_event", ("entity_id", "entity_type")),
    "plans": ("design_plan", ("case_id",)),
    "plan-runs": ("plan_run", ("plan_id", "case_id", "status", "run_kind")),
    "plan-batches": ("scenario_batch", ("plan_id", "case_id", "status")),
    "design-packages": ("design_package", ("plan_run_id", "case_id")),
}
REFERENCE_KINDS = ("construction_material", "pipe_size", "fitting", "pump_curve", "packing", "impeller",
                   "cost_correlation", "cost_index", "exchange_rate", "utility_tariff", "price",
                   "calculation_rule", "reaction_kinetics", "separation_performance", "phase_equilibrium",
                   "material_compatibility", "control_scheme", "batch_recipe", "process_simulation", "emission_factor",
                   "environmental_inventory", "characterization_factor", "site_criteria", "safety_review")
PROPERTY_DIMENSIONS = {"density": "density", "viscosity": "viscosity", "heat_capacity": "heat_capacity",
                       "thermal_conductivity": "thermal_conductivity", "molecular_weight": "molar_mass",
                       "vapor_pressure": "pressure", "latent_heat": "specific_energy"}


def json_pointer(value, pointer):
    if pointer == "":
        return value
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise DesignError("pointer는 /로 시작하는 JSON Pointer여야 합니다.")
    try:
        for token in pointer[1:].split("/"):
            token = token.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list):
                if not token.isdigit():
                    raise KeyError(token)
                value = value[int(token)]
            elif isinstance(value, dict):
                value = value[token]
            else:
                raise KeyError(token)
    except (KeyError, IndexError, ValueError):
        raise DesignError(f"JSON Pointer 경로를 찾을 수 없습니다: {pointer}") from None
    return value


def provenance(r):
    value = r.mapping("provenance")
    if not isinstance(value.get("source"), str) or not value["source"].strip():
        raise DesignError("provenance.source에 데이터 출처가 필요합니다.")
    return value


class DesignService:
    def __init__(self, db=None):
        self.db = db or Database()

    def resource(self, name):
        if name not in RESOURCES:
            raise NotFound(f"지원하지 않는 리소스: {name}")
        return RESOURCES[name]

    def list_resource(self, name, filters=None, limit=100, offset=0):
        table, allowed = self.resource(name)
        filters = filters or {}
        if set(filters) - set(allowed):
            raise DesignError(f"{name}에서 지원하지 않는 필터입니다.")
        return self.db.list(table, filters, limit, offset)

    def get_resource(self, name, record_id):
        if name == "plan-runs":
            from .integration import IntegrationService
            return IntegrationService(self).get_run(record_id)
        table, _ = self.resource(name)
        if name == "audit":
            raise DesignError("audit는 목록 조회를 사용하세요.")
        record = self.db.get(table, record_id)
        if name == "workflows":
            record["runs"] = self.db.list("calculation_run", {"workflow_id": record_id}, 1000)
        return record

    def modules(self):
        result = []
        for row in self.db.list("module_catalog", limit=1000):
            methods = [method.metadata() for method in METHODS.values() if row["id"] in method.module_ids]
            implemented = bool(methods) or row["id"] in {"F01", "F03", "F04", "F05", "S07"}
            result.append({**row["metadata"], "implementation_status": VERIFICATION_STATUS if implemented else "planned",
                           "methods": methods})
        return result

    def create_resource(self, name, data):
        if name == "plans":
            from .integration import IntegrationService
            return IntegrationService(self).create_plan(data)
        table, _ = self.resource(name)
        values = self._prepare(name, data)
        stamp = now()
        return self.db.insert(table, {**values, "created_at": stamp, "updated_at": stamp}, audit=True)

    def update_resource(self, name, record_id, data):
        if name == "plans":
            from .integration import IntegrationService
            return IntegrationService(self).update_plan(record_id, data)
        if name not in {"projects", "cases", "chemicals", "equipment", "streams", "reference-data"}:
            raise DesignError("이 리소스는 수정 대신 새 레코드를 등록하세요.")
        if not isinstance(data, dict):
            raise DesignError("수정 입력은 JSON 객체여야 합니다.")
        r = Inputs({"revision": data.get("revision")})
        revision = r.integer("revision", minimum=1)
        existing = self.get_resource(name, record_id)
        payload = {key: value for key, value in existing.items() if key not in {"id", "revision", "created_at", "updated_at"}}
        payload.update({key: value for key, value in data.items() if key != "revision"})
        owner_key = "case_id" if name in {"equipment", "streams"} else "project_id" if name == "cases" else None
        if owner_key and payload.get(owner_key) != existing[owner_key]:
            raise DesignError(f"{owner_key}는 수정할 수 없습니다. 새 레코드를 등록하세요.")
        values = self._prepare(name, payload)
        table, _ = self.resource(name)
        return self.db.revise(table, record_id, revision, values)

    def _prepare(self, name, data):
        r = Inputs(data)
        if name == "projects":
            values = {"name": r.text("name"), "description": r.text("description", "공장설계 프로젝트"), "metadata_json": encode(r.mapping("metadata", {}))}
        elif name == "cases":
            project_id = r.text("project_id")
            self.db.get("project", project_id)
            values = {"project_id": project_id, "name": r.text("name"), "basis_json": encode(r.mapping("basis", {}))}
        elif name == "chemicals":
            cas = r.raw("cas_number", None)
            if cas is not None and (not isinstance(cas, str) or not re.fullmatch(r"\d{2,7}-\d{2}-\d", cas)):
                raise DesignError("cas_number 형식을 확인하세요.")
            weight = r.q("molecular_weight", "molar_mass", positive=True) if r.has("molecular_weight") and r.data["molecular_weight"] is not None else r.raw("molecular_weight", None)
            values = {"name": r.text("name"), "cas_number": cas, "molecular_weight": weight, "metadata_json": encode(r.mapping("metadata", {}))}
        elif name == "properties":
            chemical_id = r.text("chemical_id")
            self.db.get("chemical", chemical_id)
            property_name = r.choice("property_name", tuple(PROPERTY_DIMENSIONS))
            dimension = PROPERTY_DIMENSIONS[property_name]
            value = r.q("value", dimension, nonnegative=True)
            if property_name != "vapor_pressure" and value <= 0:
                raise DesignError("이 물성값은 양수여야 합니다.")
            values = {"chemical_id": chemical_id, "property_name": property_name, "value": value,
                      "unit": SI_UNITS[dimension], "phase": r.choice("phase", ("liquid", "gas", "solid", "unspecified"), "unspecified"),
                      "temperature": r.q("temperature", "temperature", positive=True) if r.has("temperature") else None,
                      "pressure": r.q("pressure", "pressure", positive=True) if r.has("pressure") else None,
                      "dataset_version": r.text("dataset_version"), "provenance_json": encode(provenance(r))}
            original_observation = {key: data[key] for key in ("value", "temperature", "pressure") if key in data}
            import_provenance = dict(r.normalized["provenance"])
            import_provenance["original_observation"] = original_observation
            values["provenance_json"] = encode(import_provenance)
        elif name in {"equipment", "streams", "connections"}:
            case_id = r.text("case_id")
            self.db.get("design_case", case_id)
            values = {"case_id": case_id}
            if name == "equipment":
                values.update(tag=r.text("tag"), kind=r.text("kind"), specification_json=encode(r.mapping("specification", {})))
            elif name == "streams":
                tag = r.text("tag")
                stream = mass_stream({"name": tag, "mass_flow": r.raw("mass_flow"), "composition": r.mapping("composition")})
                values.update(tag=tag, phase=r.choice("phase", ("liquid", "gas", "solid", "mixed", "unspecified"), "unspecified"),
                              mass_flow=stream["mass_flow"], composition_json=encode(stream["composition"]),
                              temperature=r.q("temperature", "temperature", positive=True) if r.has("temperature") and r.data["temperature"] is not None else r.raw("temperature", None),
                              pressure=r.q("pressure", "pressure", positive=True) if r.has("pressure") and r.data["pressure"] is not None else r.raw("pressure", None),
                              metadata_json=encode(r.mapping("metadata", {})))
            else:
                stream_id = r.text("stream_id")
                stream = self.db.get("stream", stream_id)
                if stream["case_id"] != case_id:
                    raise DesignError("스트림과 연결의 case_id가 일치하지 않습니다.")
                values["stream_id"] = stream_id
                for key in ("from_equipment_id", "to_equipment_id"):
                    equipment_id = r.raw(key, None)
                    if equipment_id is not None:
                        if not isinstance(equipment_id, str) or self.db.get("equipment", equipment_id)["case_id"] != case_id:
                            raise DesignError("연결 장치의 case_id가 일치하지 않습니다.")
                    values[key] = equipment_id
                if values["from_equipment_id"] is None and values["to_equipment_id"] is None:
                    raise DesignError("연결에는 출발 또는 도착 장치가 필요합니다.")
                values["metadata_json"] = encode(r.mapping("metadata", {}))
        elif name == "reference-data":
            values = {"kind": r.choice("kind", REFERENCE_KINDS), "name": r.text("name"),
                      "data_json": encode(r.mapping("data")), "provenance_json": encode(provenance(r))}
        else:
            raise DesignError("이 리소스는 계산·워크플로·보고서 명령으로 생성합니다.")
        r.finish()
        return values

    def resolve_inputs(self, value, snapshots):
        if isinstance(value, list):
            return [self.resolve_inputs(item, snapshots) for item in value]
        if not isinstance(value, dict):
            return value
        if "$property" in value:
            if set(value) != {"$property"} or not isinstance(value["$property"], str):
                raise DesignError("물성 참조는 {$property: id} 형식이어야 합니다.")
            record = self.db.get("property_value", value["$property"])
            snapshots.append({"type": "property", "record": record})
            return {"value": record["value"], "unit": record["unit"]}
        if "$reference" in value:
            if set(value) - {"$reference", "pointer"} or not isinstance(value["$reference"], str):
                raise DesignError("참조 데이터 형식을 확인하세요.")
            record = self.db.get("reference_data", value["$reference"])
            snapshots.append({"type": "reference_data", "record": record})
            return json_pointer(record["data"], value.get("pointer", ""))
        return {key: self.resolve_inputs(item, snapshots) for key, item in value.items()}

    def calculate(self, slug, inputs, case_id=None, *, workflow_id=None, step_id=None, blocked_reason=None, preflight_error=None,
                  upstream_runs=None, context_provenance=None, snapshot_case=None, reuse_run_id=None):
        method = get_method(slug)
        if not isinstance(inputs, dict):
            raise DesignError("inputs는 JSON 객체여야 합니다.")
        if case_id is not None and not isinstance(case_id, str):
            raise DesignError("case_id는 문자열이어야 합니다.")
        if snapshot_case is not None and (not isinstance(snapshot_case, dict) or snapshot_case.get("id") != case_id):
            raise DesignError("고정한 케이스 정보가 case_id와 일치하지 않습니다.")
        case_snapshot = snapshot_case if snapshot_case is not None else self.db.get("design_case", case_id) if case_id is not None else None
        snapshots = []
        effective_inputs = inputs
        if not blocked_reason and preflight_error is None:
            try:
                effective_inputs = self.resolve_inputs(inputs, snapshots)
            except DesignError as exc:
                preflight_error = exc.as_dict()
        source_modules = [self.db.get("module_catalog", module_id)["metadata"] for module_id in method.module_ids]
        computation_hash = digest({"inputs": effective_inputs, "data": snapshots, "method": method.metadata(), "context": context_provenance or {}})
        reusable = None
        if reuse_run_id and not blocked_reason and preflight_error is None:
            candidate = self.db.get("calculation_run", reuse_run_id)
            if (candidate["status"] == "succeeded" and candidate["case_id"] == case_id and candidate["method_slug"] == slug
                    and candidate["method_version"] == method.version and candidate["provenance"].get("computation_hash") == computation_hash
                    and candidate["provenance"].get("result_hash") == digest(candidate["result"])):
                reusable = candidate
        run_values = {
            "case_id": case_id, "workflow_id": workflow_id, "step_id": step_id,
            "method_slug": slug, "method_version": method.version, "status": "running", "inputs_json": encode(inputs),
            "input_hash": digest({"effective_inputs": effective_inputs, "data_snapshots": snapshots, "case": case_snapshot, "method": method.metadata()}),
            "provenance_json": encode({"case": case_snapshot, "data_snapshots": snapshots,
                                        "upstream_runs": upstream_runs or {},
                                        "context": context_provenance or {}, "computation_hash": computation_hash,
                                        "reused_from_run_id": reusable["id"] if reusable else None,
                                        "method": method.metadata(), "source_modules": source_modules,
                                        "source_purpose": "계산 방법의 문헌 근거; 입력 물성·가격의 출처는 data_snapshots 또는 inputs에 별도 기록"}),
            "created_at": now(),
        }
        if reusable is not None:
            # The candidate was read and its result digest checked above. Persist a new
            # terminal execution in one write; never change the source run or its lineage.
            provenance = json.loads(run_values["provenance_json"])
            provenance["result_hash"] = reusable["provenance"]["result_hash"]
            return self.db.insert("calculation_run", {**run_values, "status": "succeeded",
                "result_json": encode(reusable["result"]), "provenance_json": encode(provenance), "finished_at": now()})
        run = self.db.insert("calculation_run", run_values)
        if blocked_reason:
            return self.db.finish_run(run["id"], "blocked", error={"code": "dependency_failed", "message": blocked_reason})
        if preflight_error is not None:
            return self.db.finish_run(run["id"], "failed", error=preflight_error)
        try:
            result = calculate(slug, effective_inputs)
        except DesignError as exc:
            return self.db.finish_run(run["id"], "failed", error=exc.as_dict())
        except Exception:
            LOG.exception("Calculation failed: %s", run["id"])
            return self.db.finish_run(run["id"], "failed", error={"code": "internal_error", "message": "계산 처리 중 내부 오류가 발생했습니다."})
        return self.db.finish_run(run["id"], "succeeded", result=result)
