"""한 설계 입력 파일을 프로젝트·자료·계획으로 원자적으로 등록합니다."""

from .errors import DesignError
from .inputs import Inputs


def import_blueprint(integration, data):
    service, db = integration.service, integration.db
    r = Inputs(data)
    resources = r.mapping("resources", {})
    plan_data = r.mapping("plan")
    existing_case = r.text("case_id") if r.has("case_id") else None
    if existing_case:
        project_data = project_id = case_data = None
    else:
        if r.has("project_id") and r.has("project"):
            raise DesignError("project 또는 project_id 중 하나를 지정하세요.")
        project_id = r.text("project_id") if r.has("project_id") else None
        project_data = None if project_id else r.mapping("project")
        case_data = r.mapping("case")
    r.finish()
    allowed = {"chemicals", "properties", "references", "equipment", "streams", "connections"}
    if set(resources)-allowed or any(not isinstance(value, list) or len(value) > 1000 for value in resources.values()):
        raise DesignError("resources는 지원하는 종류별 1000개 이하의 배열이어야 합니다.")
    identities = {key: {} for key in allowed}

    def alias(value):
        if isinstance(value, list):
            return [alias(item) for item in value]
        if not isinstance(value, dict):
            return value
        for marker, category, target in (("$property_alias", "properties", "$property"), ("$reference_alias", "references", "$reference")):
            if marker in value:
                if set(value)-{marker, "pointer", "quantity"} or not isinstance(value[marker], str):
                    raise DesignError("자료 별칭 참조가 잘못됐습니다.")
                if value[marker] not in identities[category]:
                    raise DesignError(f"등록되지 않은 자료 별칭: {value[marker]}")
                return {target: identities[category][value[marker]], **{key: item for key, item in value.items() if key != marker}}
        return {key: alias(item) for key, item in value.items()}

    def keyed(raw, category):
        if not isinstance(raw, dict):
            raise DesignError("자료 등록 항목은 객체여야 합니다.")
        item = dict(raw)
        key = Inputs({"key": item.pop("key", None)}).text("key")
        if key in identities[category]:
            raise DesignError(f"자료 별칭이 중복됩니다: {key}")
        return key, item

    with db.transaction():
        if existing_case:
            case = db.get("design_case", existing_case)
            project = db.get("project", case["project_id"])
        else:
            project = db.get("project", project_id) if project_id else service.create_resource("projects", project_data)
            case = None
        for raw in resources.get("chemicals", []):
            key, item = keyed(raw, "chemicals")
            if "existing_id" in item:
                if set(item) != {"existing_id"} or not isinstance(item["existing_id"], str):
                    raise DesignError("기존 물질 참조는 key·existing_id만 지정하세요.")
                record = db.get("chemical", item["existing_id"])
            else:
                record = service.create_resource("chemicals", item)
            identities["chemicals"][key] = record["id"]
        for raw in resources.get("properties", []):
            key, item = keyed(raw, "properties")
            chemical_key = item.pop("chemical_key", None)
            if not isinstance(chemical_key, str) or chemical_key not in identities["chemicals"] or "chemical_id" in item:
                raise DesignError("물성에는 등록된 chemical_key가 필요합니다.")
            record = service.create_resource("properties", {**item, "chemical_id": identities["chemicals"][chemical_key]})
            identities["properties"][key] = record["id"]
        for raw in resources.get("references", []):
            key, item = keyed(raw, "references")
            record = service.create_resource("reference-data", alias(item))
            identities["references"][key] = record["id"]
        if case is None:
            if "project_id" in case_data:
                raise DesignError("case의 project_id는 상위 프로젝트에서 결정합니다.")
            case = service.create_resource("cases", {**alias(case_data), "project_id": project["id"]})
        for category in ("equipment", "streams"):
            for raw in resources.get(category, []):
                if not isinstance(raw, dict) or "case_id" in raw:
                    raise DesignError("장치·스트림의 case_id는 상위 케이스에서 결정합니다.")
                record = service.create_resource(category, {**alias(raw), "case_id": case["id"]})
                if record["tag"] in identities[category]:
                    raise DesignError("장치·스트림 태그가 중복됩니다.")
                identities[category][record["tag"]] = record["id"]
        for raw in resources.get("connections", []):
            item = Inputs(raw)
            stream = item.text("stream_tag")
            source, target = item.raw("from_equipment_tag", None), item.raw("to_equipment_tag", None)
            metadata = item.mapping("metadata", {})
            item.finish()
            if stream not in identities["streams"] or any(tag is not None and (not isinstance(tag, str) or tag not in identities["equipment"]) for tag in (source, target)):
                raise DesignError("연결에서 등록되지 않은 장치·스트림 태그를 참조합니다.")
            record = service.create_resource("connections", dict(case_id=case["id"], stream_id=identities["streams"][stream],
                         from_equipment_id=identities["equipment"].get(source), to_equipment_id=identities["equipment"].get(target), metadata=metadata))
            identities["connections"][stream] = record["id"]
        if "case_id" in plan_data and plan_data["case_id"] != case["id"]:
            raise DesignError("plan의 case_id가 상위 케이스와 다릅니다.")
        plan = integration.create_plan({**alias(plan_data), "case_id": case["id"]})
    return {"project_id": project["id"], "case_id": case["id"], "plan_id": plan["id"], "plan": plan, "resource_ids": identities}
