"""케이스별 설계 계획, 자료 고정, 증분 실행, 시나리오와 결과 비교."""

import copy
import math

from .bindings import PlanCompiler
from .database import decode, digest, encode, now
from .errors import Conflict, DesignError
from .inputs import Inputs
from .numeric import product
from .numeric import range_error
from .registry import get_method
from .units import SI_UNITS, UNITS, finite_number, to_si
from .workflow import resolve


class IntegrationService:
    def __init__(self, service):
        self.service, self.db = service, service.db

    def _payload(self, data):
        r = Inputs(data)
        values = dict(case_id=r.text("case_id"), name=r.text("name"), description=r.text("description", "통합 설계 계획"))
        definition = dict(parameters=r.mapping("parameters", {}), parameter_specs=r.mapping("parameter_specs", {}),
                          steps=r.array("steps"), outputs=r.mapping("outputs"))
        r.finish()
        values["definition_json"] = encode(definition)
        return values, definition

    def create_plan(self, data):
        values, definition = self._payload(data)
        with self.db.transaction():
            case = self.db.get("design_case", values["case_id"])
            PlanCompiler(self.db, case, definition).compile()
            stamp = now()
            return self.db.insert("design_plan", {**values, "created_at": stamp, "updated_at": stamp}, audit=True)

    def update_plan(self, plan_id, data):
        if not isinstance(data, dict):
            raise DesignError("설계 계획 수정은 객체여야 합니다.")
        revision = Inputs({"revision": data.get("revision")}).integer("revision", minimum=1)
        with self.db.transaction():
            previous = self.db.get("design_plan", plan_id)
            payload = {key: previous[key] for key in ("case_id", "name", "description")}
            payload.update(previous["definition"])
            payload.update({key: value for key, value in data.items() if key != "revision"})
            if payload["case_id"] != previous["case_id"]:
                raise DesignError("설계 계획의 case_id는 변경할 수 없습니다.")
            values, definition = self._payload(payload)
            case = self.db.get("design_case", values["case_id"])
            PlanCompiler(self.db, case, definition).compile()
            return self.db.revise("design_plan", plan_id, revision, values)

    def _options(self, data, *, run=False):
        r = Inputs({} if data is None else data)
        parameters = r.mapping("parameters", {})
        parent = r.raw("previous_run_id", None)
        if parent is not None and not isinstance(parent, str):
            raise DesignError("previous_run_id는 문자열이어야 합니다.")
        revision = r.integer("expected_revision", minimum=1) if r.has("expected_revision") else None
        force = r.boolean("force", False) if run else False
        r.finish()
        return parameters, parent, revision, force

    def _prior(self, plan, run_id):
        if run_id is not None:
            previous = self.db.get("plan_run", run_id)
            if previous["plan_id"] != plan["id"] or previous["case_id"] != plan["case_id"]:
                raise DesignError("이전 실행은 같은 설계 계획·케이스에 속해야 합니다.")
            if previous["status"] == "running":
                raise Conflict("진행 중인 실행은 재사용 기준으로 지정할 수 없습니다.")
            return previous
        with self.db.connection() as con:
            row = con.execute("SELECT * FROM plan_run WHERE plan_id=? AND status!='running' AND run_kind!='scenario' ORDER BY created_at DESC,id DESC LIMIT 1", (plan["id"],)).fetchone()
        return decode(row)

    def _load(self, plan_id, parameters, parent_id, revision):
        with self.db.transaction(readonly=True):
            plan = self.db.get("design_plan", plan_id)
            if revision is not None and plan["revision"] != revision:
                raise Conflict("설계 계획 리비전이 변경되었습니다.")
            case = self.db.get("design_case", plan["case_id"])
            compiled = PlanCompiler(self.db, case, plan["definition"], parameters).compile()
            previous = self._prior(plan, parent_id)
            previous_runs = self.db.list("calculation_run", {"workflow_id": previous["workflow_id"]}, 1000) if previous else []
        return plan, compiled, previous, {run["step_id"]: run for run in previous_runs}

    @staticmethod
    def _impact(compiled, previous, previous_runs, force=False):
        old = previous["signatures"].get("local", {}) if previous else {}
        direct = {key for key in compiled["order"] if force or compiled["local_signatures"][key] != old.get(key)
                  or previous_runs.get(key, {}).get("status") != "succeeded"}
        affected = set(direct)
        for key in compiled["order"]:
            if set(compiled["steps"][key]["depends_on"]) & affected:
                affected.add(key)
        return dict(direct_changes=[key for key in compiled["order"] if key in direct],
                    affected_steps=[key for key in compiled["order"] if key in affected],
                    reusable_candidates=[key for key in compiled["order"] if key not in affected], removed_steps=sorted(set(old)-set(compiled["steps"])))

    def preview(self, plan_id, options=None):
        parameters, parent_id, revision, _ = self._options(options)
        plan, compiled, previous, previous_runs = self._load(plan_id, parameters, parent_id, revision)
        return dict(plan_id=plan_id, case_id=plan["case_id"], plan_revision=plan["revision"],
                    previous_run_id=previous["id"] if previous else None, parameters=compiled["parameters"],
                    execution_order=compiled["order"], dependency_graph={key: compiled["steps"][key]["depends_on"] for key in compiled["order"]},
                    impact=self._impact(compiled, previous, previous_runs), snapshot=compiled["snapshot"],
                    validation_scope="구조·참조·파라미터 범위 검사; 장치 계산의 물리 조건은 실행 시 검사")

    def get_run(self, run_id):
        run = self.db.get("plan_run", run_id)
        run["workflow"] = self.service.get_resource("workflows", run["workflow_id"])
        return run

    def _finish(self, run_id, status, summary, signatures, error=None):
        with self.db.connection() as con:
            con.execute("UPDATE plan_run SET status=?,summary_json=?,signatures_json=?,error_json=?,finished_at=? WHERE id=? AND status='running'",
                        (status, encode(summary), encode(signatures), encode(error) if error else None, now(), run_id))
        return self.get_run(run_id)

    def run(self, plan_id, options=None, *, run_kind=None):
        overrides, parent_id, revision, force = self._options(options, run=True)
        plan, compiled, previous, previous_runs = self._load(plan_id, overrides, parent_id, revision)
        return self._run_loaded(plan, compiled, previous, previous_runs, overrides, force, run_kind)

    def _run_loaded(self, plan, compiled, previous, previous_runs, overrides, force=False, run_kind=None):
        with self.db.session():
            return self._execute_loaded(plan, compiled, previous, previous_runs, overrides, force, run_kind)

    def _execute_loaded(self, plan, compiled, previous, previous_runs, overrides, force=False, run_kind=None):
        plan_id = plan["id"]
        impact = self._impact(compiled, previous, previous_runs, force)
        frozen = {"plan": plan, "compiled": {"steps": list(compiled["steps"].values()), "outputs": compiled["outputs"], "execution_order": compiled["order"]}}
        with self.db.transaction():
            workflow = self.db.insert("workflow_run", dict(case_id=plan["case_id"], name=plan["name"], status="running", created_at=now(),
                        definition_json=encode({"steps": list(compiled["steps"].values()), "execution_order": compiled["order"], "plan_id": plan_id, "plan_revision": plan["revision"]})))
            record = self.db.insert("plan_run", dict(plan_id=plan_id, case_id=plan["case_id"], plan_revision=plan["revision"],
                        parent_run_id=previous["id"] if previous else None, workflow_id=workflow["id"], run_kind=run_kind or ("manual" if overrides else "baseline"),
                        status="running", parameters_json=encode(compiled["parameters"]), overrides_json=encode(overrides), frozen_definition_json=encode(frozen),
                        snapshot_json=encode(compiled["snapshot"]), signatures_json=encode({"local": compiled["local_signatures"], "effective": {}}), summary_json="{}", created_at=now()))
        context, results, signatures = {}, {}, {}
        try:
            for key in compiled["order"]:
                step = compiled["steps"][key]
                dependencies = step["depends_on"]
                failed = [dep for dep in dependencies if results[dep]["status"] != "succeeded"]
                inputs, preflight_error = step["inputs"], None
                if not failed:
                    try:
                        inputs = resolve(inputs, context)
                    except DesignError as exc:
                        preflight_error = exc.as_dict()
                signatures[key] = digest({"local": compiled["local_signatures"][key], "inputs": inputs,
                                          "upstream": {dep: signatures[dep] for dep in dependencies}, "blocked": bool(failed)})
                candidate = previous_runs.get(key)
                same_signature = previous and previous["signatures"].get("effective", {}).get(key) == signatures[key]
                reuse_id = candidate["id"] if not force and candidate and candidate["status"] == "succeeded" and same_signature else None
                with self.db.transaction():
                    row = self.service.calculate(step["method"], inputs, plan["case_id"], workflow_id=workflow["id"], step_id=key,
                                blocked_reason=f"선행 단계 실패: {', '.join(failed)}" if failed else None, preflight_error=preflight_error,
                                upstream_runs={dep: results[dep]["id"] for dep in dependencies}, snapshot_case=compiled["snapshot"]["case"],
                                context_provenance={"plan_id": plan_id, "step_id": key, "bindings": compiled["bindings"][key]}, reuse_run_id=reuse_id)
                results[key] = row
                if row["status"] == "succeeded":
                    context[key] = row["result"]
            outputs, output_errors = {}, {}
            for name, selector in compiled["outputs"].items():
                try:
                    outputs[name] = resolve(selector, context)
                except DesignError as exc:
                    outputs[name], output_errors[name] = None, exc.as_dict()
            failed_steps = [key for key in compiled["order"] if results[key]["status"] != "succeeded"]
            constraint_failures, warnings = [], []
            for key, row in results.items():
                if row["result"]:
                    constraint_failures.extend({"step_id": key, "check": check} for check, passed in row["result"]["checks"].items() if passed is False)
                    warnings.extend({"step_id": key, "message": message} for message in row["result"]["warnings"])
            reused = sum(bool(row["provenance"].get("reused_from_run_id")) for row in results.values())
            blocked = sum(row["status"] == "blocked" for row in results.values())
            status = "failed" if failed_steps or output_errors else "succeeded"
            summary = dict(outputs=outputs, output_errors=output_errors, step_count=len(results), reused_count=reused, blocked_count=blocked,
                           computed_count=len(results)-reused-blocked, failed_steps=failed_steps, constraint_failures=constraint_failures,
                           warnings=warnings, constraint_status="incomplete" if status == "failed" else "violated" if constraint_failures else "warnings" if warnings else "clear",
                           impact=impact, force=force, review_status="not_reviewed")
            error = {"code": "plan_incomplete", "failed_steps": failed_steps, "output_errors": output_errors} if status == "failed" else None
            self.db.finish_workflow(workflow["id"], "failed" if failed_steps else "succeeded", {"steps": failed_steps} if failed_steps else None)
            return self._finish(record["id"], status, summary, {"local": compiled["local_signatures"], "effective": signatures}, error)
        except BaseException as exc:
            error = exc.as_dict() if isinstance(exc, DesignError) else {"code": "execution_interrupted", "message": str(exc)}
            self.db.finish_workflow(workflow["id"], "failed", error)
            self._finish(record["id"], "failed", {"failed_steps": [], "constraint_status": "incomplete"},
                         {"local": compiled["local_signatures"], "effective": signatures}, error)
            raise

    @staticmethod
    def _numeric_output(value):
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, dict) and set(value) == {"value", "unit"}:
            number, unit = finite_number(value["value"]), value["unit"]
            if not isinstance(unit, str):
                raise DesignError("비교 결과의 단위가 잘못됐습니다.")
            if unit in UNITS:
                dimension = UNITS[unit].dimension
                number, unit = to_si(value, dimension), SI_UNITS[dimension]
            return number, unit
        if isinstance(value, (int, float)):
            return finite_number(value), "1"
        return None

    def compare(self, plan_id, run_ids, metrics=None):
        self.db.get("design_plan", plan_id)
        if not isinstance(run_ids, list) or not 2 <= len(run_ids) <= 21 or any(not isinstance(item, str) for item in run_ids) or len(set(run_ids)) != len(run_ids):
            raise DesignError("비교에는 서로 다른 2~21개의 실행 ID가 필요합니다.")
        runs = [self.db.get("plan_run", run_id) for run_id in run_ids]
        if any(run["plan_id"] != plan_id for run in runs):
            raise DesignError("비교 실행은 같은 설계 계획에 속해야 합니다.")
        if metrics is None:
            metrics = list(runs[0]["summary"].get("outputs", {}))
        if not isinstance(metrics, list) or not metrics or len(metrics) > 50 or any(not isinstance(name, str) for name in metrics):
            raise DesignError("비교할 결과 이름 목록이 필요합니다.")
        available = set().union(*(set(run["summary"].get("outputs", {})) for run in runs))
        if set(metrics)-available or len(metrics) != len(set(metrics)):
            raise DesignError("존재하지 않거나 중복된 비교 결과 이름입니다.")
        rows = []
        for metric in metrics:
            baseline = self._numeric_output(runs[0]["summary"].get("outputs", {}).get(metric))
            values = []
            for run in runs:
                current = self._numeric_output(run["summary"].get("outputs", {}).get(metric))
                if current and baseline and current[1] != baseline[1]:
                    raise DesignError(f"{metric}: 통화·단위가 다른 결과를 직접 비교할 수 없습니다.")
                try:
                    delta = math.fsum((current[0], -baseline[0])) if current and baseline else None
                except OverflowError:
                    raise range_error("comparison difference overflow") from None
                percentage = product(delta, 100, denominators=(abs(baseline[0]),)) if delta is not None and baseline[0] != 0 else None
                values.append(dict(run_id=run["id"], status=run["status"], value=current[0] if current else None,
                                   unit=current[1] if current else None, delta=delta, percentage_change=percentage,
                                   comparable=bool(current and baseline)))
            rows.append({"metric": metric, "values": values})
        return {"plan_id": plan_id, "baseline_run_id": run_ids[0], "metrics": rows, "percentage_basis": "delta / abs(baseline) * 100; zero baseline => null"}

    def scenarios(self, plan_id, data):
        r = Inputs(data)
        parameters = r.mapping("parameters", {})
        raw = r.array("scenarios")
        if len(raw) > 20:
            raise DesignError("시나리오는 20개 이하여야 합니다.")
        parsed, names = [], set()
        for item in raw:
            s = Inputs(item)
            name, overrides = s.text("name"), s.mapping("parameters")
            s.finish()
            if name in names:
                raise DesignError("시나리오 이름이 중복됩니다.")
            names.add(name)
            parsed.append({"name": name, "parameters": overrides})
        r.finish()
        # Compile all scenarios in one read transaction; live edits cannot mix datasets within a batch.
        with self.db.transaction(readonly=True):
            plan, base_compiled, prior, prior_runs = self._load(plan_id, parameters, None, None)
            for item in parsed:
                try:
                    item["compiled"] = PlanCompiler(self.db, base_compiled["snapshot"]["case"], plan["definition"], {**parameters, **item["parameters"]}).compile()
                except DesignError as exc:
                    item["compile_error"] = exc.as_dict()
        baseline = self._run_loaded(plan, base_compiled, prior, prior_runs, parameters, run_kind="batch_baseline")
        batch = self.db.insert("scenario_batch", dict(plan_id=plan_id, case_id=baseline["case_id"], baseline_run_id=baseline["id"],
                    definition_json=encode(data), results_json="{}", status="running", created_at=now()))
        rows, comparable_ids = [], [baseline["id"]]
        try:
            for item in parsed:
                if "compile_error" in item:
                    rows.append({"name": item["name"], "run_id": None, "status": "invalid", "error": item["compile_error"]})
                    continue
                try:
                    run = self._run_loaded(plan, item["compiled"], baseline,
                                           {row["step_id"]: row for row in baseline["workflow"]["runs"]},
                                           {**parameters, **item["parameters"]}, run_kind="scenario")
                    rows.append({"name": item["name"], "run_id": run["id"], "status": run["status"], "summary": run["summary"]})
                    comparable_ids.append(run["id"])
                except DesignError as exc:
                    rows.append({"name": item["name"], "run_id": None, "status": "invalid", "error": exc.as_dict()})
            comparison = self.compare(plan_id, comparable_ids) if len(comparable_ids) > 1 else None
            status = "succeeded" if baseline["status"] == "succeeded" and all(row["status"] == "succeeded" for row in rows) else "partial"
            results = {"baseline": {"run_id": baseline["id"], "status": baseline["status"], "summary": baseline["summary"]}, "scenarios": rows, "comparison": comparison}
        except BaseException:
            with self.db.connection() as con:
                con.execute("UPDATE scenario_batch SET status='failed',results_json=?,finished_at=? WHERE id=?", (encode({"scenarios": rows}), now(), batch["id"]))
            raise
        with self.db.connection() as con:
            con.execute("UPDATE scenario_batch SET status=?,results_json=?,finished_at=? WHERE id=?", (status, encode(results), now(), batch["id"]))
        return self.db.get("scenario_batch", batch["id"])

    def project_status(self, project_id):
        with self.db.transaction(readonly=True):
            project = self.db.get("project", project_id)
            cases = self.db.list("design_case", {"project_id": project_id}, 1000)
            rows = []
            for case in cases:
                for plan in self.db.list("design_plan", {"case_id": case["id"]}, 1000):
                    previous = self._prior(plan, None)
                    options = {"parameters": previous["overrides"], "previous_run_id": previous["id"]} if previous else {}
                    try:
                        preview = self.preview(plan["id"], options)
                        affected = preview["impact"]["affected_steps"]
                        error = None
                    except DesignError as exc:
                        affected, error = None, exc.as_dict()
                    stale_metadata = bool(previous and (previous["plan_revision"] != plan["revision"] or previous["snapshot"]["case"]["revision"] != case["revision"]))
                    rows.append(dict(plan_id=plan["id"], plan_name=plan["name"], case_id=case["id"], plan_revision=plan["revision"],
                                     latest_run_id=previous["id"] if previous else None, status=previous["status"] if previous else "not_run",
                                     needs_recalculation=bool(affected) or error is not None, needs_refresh=stale_metadata or not previous,
                                     affected_steps=affected, error=error, uses_parameter_overrides=bool(previous and previous["overrides"])))
        return {"project": project, "cases": cases, "plans": rows}

    def export_package(self, run_id, output_root=None):
        from .design_packages import export_package
        return export_package(self, run_id, output_root)

    def render_report(self, run_id):
        from .design_packages import overview
        return overview(self.get_run(run_id), packaged=False)

    def import_blueprint(self, data):
        from .blueprints import import_blueprint
        return import_blueprint(self, data)
