from __future__ import annotations

import json
import uuid
from typing import Any, Callable

from .hitl import APPROVAL_TOKEN_DYNAMIC, evaluate_hitl
from .models import TaskDefinition, TaskResponse, TaskSession
from .registry import TaskRegistry
from .reporter import build_report_summary
from .session_store import TaskSessionStore


_TASK_STATUSES = {
    "ok",
    "needs_input",
    "awaiting_confirmation",
    "blocked",
    "upstream_error",
    "timeout",
    "error",
}


class _SafeFormatDict(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


class TaskOrchestrator:
    def __init__(
        self,
        *,
        registry: TaskRegistry | None = None,
        store: TaskSessionStore | None = None,
        run_ops_callable: Callable[..., dict[str, Any]] | None = None,
    ):
        self._registry = registry or TaskRegistry()
        self._store = store or TaskSessionStore()
        self._run_ops = run_ops_callable

    def _response(
        self,
        *,
        response_meta: dict[str, Any],
        status: str,
        warnings: list[str] | None = None,
        errors: list[str] | None = None,
        session: TaskSession | None = None,
        questions: list[Any] | None = None,
        proposed_plan: dict[str, Any] | None = None,
        execution: dict[str, Any] | None = None,
        report_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = TaskResponse(
            request_id=str(uuid.uuid4()),
            status=status if status in _TASK_STATUSES else "error",
            warnings=list(warnings or []),
            errors=list(errors or []),
            **response_meta,
            session=session,
            questions=list(questions or []),
            proposed_plan=dict(proposed_plan or {}),
            execution=dict(execution or {}),
            report_summary=dict(report_summary or {}),
        )
        return payload.model_dump()

    @staticmethod
    def _parse_json_object(raw: str, field_name: str) -> tuple[dict[str, Any], str | None]:
        text = (raw or "").strip()
        if not text:
            return {}, None
        try:
            parsed = json.loads(text)
        except Exception as exc:
            return {}, f"{field_name} is not valid JSON: {exc}"
        if not isinstance(parsed, dict):
            return {}, f"{field_name} must be a JSON object"
        return parsed, None

    @staticmethod
    def _status_from_session(session: TaskSession) -> str:
        if session.stage == "needs_input":
            return "needs_input"
        if session.stage == "awaiting_confirmation":
            return "awaiting_confirmation"
        if session.stage == "error":
            return "error"
        return "ok"

    @staticmethod
    def _build_template_context(task: TaskDefinition, session: TaskSession) -> dict[str, Any]:
        ctx = {
            "task_id": task.task_id,
            "title": task.title,
            "track": task.track,
            "baseline": task.baseline,
            "scenario_class": task.scenario_class,
            "objective": session.objective,
            "workspace_name": str(session.workspace.get("name") or "lab1"),
            "attach_output_dir": str(session.workspace.get("attach_output_dir") or ""),
            "attach_name_regex": str(session.workspace.get("attach_name_regex") or ""),
            "visibility_mode": str(session.workspace.get("visibility_mode") or "runtime_full"),
        }
        for key, value in session.collected_inputs.items():
            ctx[str(key)] = value
        return ctx

    def _render_request(self, task: TaskDefinition, session: TaskSession) -> str:
        template = (
            task.canonical_request_templates[0]
            if task.canonical_request_templates
            else task.objective_template
        )
        context = _SafeFormatDict(self._build_template_context(task, session))
        rendered = template.format_map(context).strip()

        supplemental_inputs: list[str] = []
        for key, value in session.collected_inputs.items():
            if value in {None, ""}:
                continue
            if key in {"attach_output_dir", "attach_name_regex"}:
                continue
            value_text = str(value).strip()
            if not value_text:
                continue
            if value_text in rendered:
                continue
            supplemental_inputs.append(f"{key}={value_text}")

        if supplemental_inputs:
            rendered = f"{rendered} Structured inputs: {'; '.join(supplemental_inputs)}."

        return rendered

    def _build_proposed_plan(self, task: TaskDefinition, session: TaskSession) -> dict[str, Any]:
        request_preview = self._render_request(task, session)
        return {
            "task_id": task.task_id,
            "title": task.title,
            "track": task.track,
            "baseline": task.baseline,
            "scenario_class": task.scenario_class,
            "objective": session.objective,
            "workspace": session.workspace,
            "stages": list(task.stages),
            "policy_by_stage": dict(task.policy_by_stage),
            "scale_hints": list(task.scale_hints),
            "rollback_required": bool(task.rollback_required),
            "evidence_requirements": list(task.evidence_requirements),
            "skill_patterns": list(task.skill_patterns),
            "canonical_request_preview": request_preview,
            "fallback_playbooks": list(task.fallback_playbooks),
            "acceptance_checks": list(task.acceptance_checks),
        }

    def _load_session_and_task(self, session_id: str) -> tuple[TaskSession | None, TaskDefinition | None, str | None]:
        session = self._store.get_session(session_id)
        if session is None:
            return None, None, f"Unknown session_id: {session_id}"
        try:
            task = self._registry.get(session.task_id)
        except Exception as exc:
            return session, None, str(exc)
        return session, task, None

    def task_catalog(self, *, track: str, baseline: str, response_meta: dict[str, Any]) -> dict[str, Any]:
        tasks = self._registry.list_summary(track=track, baseline=baseline)
        return self._response(
            response_meta=response_meta,
            status="ok",
            proposed_plan={"tasks": tasks, "filters": {"track": track, "baseline": baseline}},
            report_summary={"task_count": len(tasks)},
        )

    def task_begin(
        self,
        *,
        task_id: str,
        objective: str,
        workspace_name: str,
        attach_output_dir: str | None,
        attach_name_regex: str | None,
        context_json: str,
        response_meta: dict[str, Any],
        visibility_mode: str = "runtime_full",
    ) -> dict[str, Any]:
        try:
            task = self._registry.resolve(task_id, hint_text=objective)
        except Exception as exc:
            return self._response(response_meta=response_meta, status="error", errors=[str(exc)])

        context, err = self._parse_json_object(context_json, "context_json")
        if err:
            return self._response(response_meta=response_meta, status="error", errors=[err])

        collected_inputs = dict(context)
        if attach_output_dir is not None:
            collected_inputs["attach_output_dir"] = attach_output_dir
        if attach_name_regex is not None:
            collected_inputs["attach_name_regex"] = attach_name_regex

        workspace = {
            "name": str(workspace_name or "lab1"),
            "attach_output_dir": attach_output_dir,
            "attach_name_regex": attach_name_regex,
            "visibility_mode": str(visibility_mode or "runtime_full"),
        }
        hitl = evaluate_hitl(task, collected_inputs=collected_inputs, objective=objective)

        stage = "ready"
        status = "ok"
        if hitl["missing_inputs"]:
            stage = "needs_input"
            status = "needs_input"
        elif hitl["requires_confirmation"]:
            stage = "awaiting_confirmation"
            status = "awaiting_confirmation"

        session = TaskSession(
            session_id=str(uuid.uuid4()),
            task_id=task.task_id,
            objective=str(objective or task.objective_template),
            track=task.track,
            stage=stage,
            collected_inputs=collected_inputs,
            missing_inputs=list(hitl["missing_inputs"]),
            requires_confirmation=bool(hitl["requires_confirmation"]),
            risk_summary=str(hitl["risk_summary"]),
            workspace=workspace,
            policy_profile=str(hitl["policy_profile"]),
            execution_refs={},
        )
        self._store.save_session(session)
        self._store.append_decision(
            session.session_id,
            "begin",
            {
                "task_id": task.task_id,
                "status": status,
                "missing_inputs": list(hitl["missing_inputs"]),
                "policy_profile": hitl["policy_profile"],
            },
        )

        return self._response(
            response_meta=response_meta,
            status=status,
            session=session,
            questions=hitl["questions"],
            proposed_plan=self._build_proposed_plan(task, session),
            report_summary={
                "task_id": task.task_id,
                "scenario_class": task.scenario_class,
                "risk_summary": hitl["risk_summary"],
                "requires_confirmation": bool(hitl["requires_confirmation"]),
                "rollback_required": bool(task.rollback_required),
                "evidence_requirements": list(task.evidence_requirements),
            },
        )

    def task_reply(
        self,
        *,
        session_id: str,
        answers_json: str,
        response_meta: dict[str, Any],
    ) -> dict[str, Any]:
        session, task, err = self._load_session_and_task(session_id)
        if err or session is None or task is None:
            return self._response(response_meta=response_meta, status="error", errors=[err or "session not found"])

        answers, parse_error = self._parse_json_object(answers_json, "answers_json")
        if parse_error:
            return self._response(response_meta=response_meta, status="error", errors=[parse_error], session=session)

        session.collected_inputs = {**session.collected_inputs, **answers}
        if "attach_output_dir" in answers:
            session.workspace["attach_output_dir"] = answers.get("attach_output_dir")
        if "attach_name_regex" in answers:
            session.workspace["attach_name_regex"] = answers.get("attach_name_regex")
        if "visibility_mode" in answers:
            session.workspace["visibility_mode"] = answers.get("visibility_mode")

        hitl = evaluate_hitl(task, collected_inputs=session.collected_inputs, objective=session.objective)
        session.missing_inputs = list(hitl["missing_inputs"])
        session.requires_confirmation = bool(hitl["requires_confirmation"])
        session.risk_summary = str(hitl["risk_summary"])
        session.policy_profile = str(hitl["policy_profile"])

        status = "ok"
        session.stage = "ready"
        if session.missing_inputs:
            status = "needs_input"
            session.stage = "needs_input"
        elif session.requires_confirmation:
            status = "awaiting_confirmation"
            session.stage = "awaiting_confirmation"

        self._store.save_session(session)
        self._store.append_decision(
            session.session_id,
            "reply",
            {
                "status": status,
                "answers_keys": sorted(list(answers.keys())),
                "missing_inputs": list(session.missing_inputs),
            },
        )

        return self._response(
            response_meta=response_meta,
            status=status,
            session=session,
            questions=hitl["questions"],
            proposed_plan=self._build_proposed_plan(task, session),
            report_summary={
                "task_id": task.task_id,
                "scenario_class": task.scenario_class,
                "risk_summary": session.risk_summary,
                "requires_confirmation": session.requires_confirmation,
                "rollback_required": bool(task.rollback_required),
                "evidence_requirements": list(task.evidence_requirements),
            },
        )

    def task_execute(
        self,
        *,
        session_id: str,
        approval_token: str | None,
        follow_job: bool,
        download_artifacts: bool,
        artifacts_dir: str,
        response_meta: dict[str, Any],
    ) -> dict[str, Any]:
        session, task, err = self._load_session_and_task(session_id)
        if err or session is None or task is None:
            return self._response(response_meta=response_meta, status="error", errors=[err or "session not found"])

        if self._run_ops is None:
            return self._response(
                response_meta=response_meta,
                status="error",
                session=session,
                errors=["run_ops callable is not configured"],
            )

        hitl = evaluate_hitl(task, collected_inputs=session.collected_inputs, objective=session.objective)
        session.missing_inputs = list(hitl["missing_inputs"])
        session.requires_confirmation = bool(hitl["requires_confirmation"])
        session.risk_summary = str(hitl["risk_summary"])
        session.policy_profile = str(hitl["policy_profile"])

        if session.missing_inputs:
            session.stage = "needs_input"
            self._store.save_session(session)
            self._store.append_decision(
                session.session_id,
                "execute_blocked_missing_input",
                {"missing_inputs": list(session.missing_inputs)},
            )
            return self._response(
                response_meta=response_meta,
                status="needs_input",
                session=session,
                questions=hitl["questions"],
                proposed_plan=self._build_proposed_plan(task, session),
                errors=["Missing required task inputs before execution."],
            )

        if session.requires_confirmation and (approval_token or "") != APPROVAL_TOKEN_DYNAMIC:
            session.stage = "awaiting_confirmation"
            self._store.save_session(session)
            self._store.append_decision(
                session.session_id,
                "execute_waiting_confirmation",
                {"risk_summary": session.risk_summary},
            )
            return self._response(
                response_meta=response_meta,
                status="awaiting_confirmation",
                session=session,
                proposed_plan=self._build_proposed_plan(task, session),
                errors=["Approval token missing or invalid for risky task execution."],
                report_summary={
                    "required_approval_token": APPROVAL_TOKEN_DYNAMIC,
                    "risk_summary": session.risk_summary,
                },
            )

        session.stage = "executing"
        self._store.save_session(session)
        request_text = self._render_request(task, session)
        self._store.append_decision(
            session.session_id,
            "execute_begin",
            {
                "policy_profile": session.policy_profile,
                "request_preview": request_text[:300],
            },
        )

        try:
            preferred_fallback_playbook = task.fallback_playbooks[0] if task.fallback_playbooks else None
            run_result = self._run_ops(
                request=request_text,
                workspace_name=str(session.workspace.get("name") or "lab1"),
                attach_output_dir=session.workspace.get("attach_output_dir"),
                attach_name_regex=session.workspace.get("attach_name_regex"),
                policy_profile=session.policy_profile,
                visibility_mode=str(session.workspace.get("visibility_mode") or "runtime_full"),
                follow_job=bool(follow_job),
                download_artifacts=bool(download_artifacts),
                artifacts_dir=str(artifacts_dir),
                preferred_fallback_playbook=preferred_fallback_playbook,
                invoked_tool="seed_agent_run",
            )
        except Exception as exc:
            session.stage = "error"
            self._store.save_session(session)
            self._store.append_decision(
                session.session_id,
                "execute_error",
                {"error": str(exc)},
            )
            return self._response(
                response_meta=response_meta,
                status="upstream_error",
                session=session,
                errors=[f"task execution failed: {exc}"],
            )

        run_status = str(run_result.get("status") or "error")
        summary = run_result.get("summary") if isinstance(run_result, dict) else {}
        if not isinstance(summary, dict):
            summary = {}
        compiled_plan = run_result.get("compiled_plan") if isinstance(run_result, dict) else {}
        if not isinstance(compiled_plan, dict):
            compiled_plan = {}

        session.execution_refs = {
            "request_id": run_result.get("request_id"),
            "status": run_status,
            "job_id": summary.get("job_id"),
            "job_status": summary.get("job_status"),
            "planner_mode": compiled_plan.get("planner_mode"),
            "fallback_used": bool(compiled_plan.get("fallback_used", False)),
            "compiled_plan": {
                "planner_mode": compiled_plan.get("planner_mode"),
                "fallback_used": bool(compiled_plan.get("fallback_used", False)),
            },
            "summary": dict(summary),
        }
        session.stage = "done" if run_status == "ok" else "error"
        self._store.save_session(session)
        self._store.append_decision(
            session.session_id,
            "execute_end",
            session.execution_refs,
        )

        decisions = self._store.list_decisions(session.session_id)
        report_summary = build_report_summary(
            task=task,
            session=session,
            execution=run_result,
            decisions=decisions,
        )
        return self._response(
            response_meta=response_meta,
            status=run_status,
            warnings=list(run_result.get("warnings") or []),
            errors=list(run_result.get("errors") or []),
            session=session,
            proposed_plan=self._build_proposed_plan(task, session),
            execution=run_result,
            report_summary=report_summary,
        )

    def task_status(self, *, session_id: str, response_meta: dict[str, Any]) -> dict[str, Any]:
        session, task, err = self._load_session_and_task(session_id)
        if err or session is None or task is None:
            return self._response(response_meta=response_meta, status="error", errors=[err or "session not found"])

        decisions = self._store.list_decisions(session.session_id)
        last_execution = dict(session.execution_refs or {})
        stored_summary = last_execution.get("summary") if isinstance(last_execution.get("summary"), dict) else {}
        stored_compiled_plan = (
            last_execution.get("compiled_plan") if isinstance(last_execution.get("compiled_plan"), dict) else {}
        )
        report_summary = build_report_summary(
            task=task,
            session=session,
            execution={
                "status": last_execution.get("status", "ok"),
                "summary": stored_summary,
                "compiled_plan": stored_compiled_plan,
            },
            decisions=decisions,
        )
        questions: list[Any] = []
        if session.stage == "needs_input":
            hitl = evaluate_hitl(task, collected_inputs=session.collected_inputs, objective=session.objective)
            questions = hitl["questions"]

        return self._response(
            response_meta=response_meta,
            status=self._status_from_session(session),
            session=session,
            questions=questions,
            proposed_plan=self._build_proposed_plan(task, session),
            execution={"execution_refs": last_execution, "decision_log": decisions},
            report_summary=report_summary,
        )
