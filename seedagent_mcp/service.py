from __future__ import annotations

import os
import time
import uuid
from typing import Any, Callable

from mcp_client.seedops_api import SeedOpsAPI, SeedOpsError
from task_engine.orchestrator import TaskOrchestrator

from .models import ArtifactsDownloadResponse, CompiledPlanResponse, OpsRunResponse, PolicyCheckResponse, WorkspacePlan
from .planner_fallback import compile_fallback_plan
from .planner_llm import compile_llm_plan
from .policy import check_playbook_policy, evaluate_command_policy, resolve_policy_profile


_TERMINAL_JOB_STATUSES = {"succeeded", "succeeded_with_errors", "failed", "canceled", "interrupted"}
_RISKY_REQUEST_HINTS = (
    "inject_fault",
    "fault",
    "kill process",
    "pkill",
    "route add",
    "route del",
    "ip link down",
    "disconnect interface",
    "断网",
    "注入故障",
)


class SeedAgentService:
    """High-level orchestration service used by SeedAgent MCP tools."""

    _DEPRECATION_NOTICE = (
        "Legacy seedagent_* tool names are deprecated and will be removed in the next milestone. "
        "Use canonical seed_agent_* names instead."
    )

    def __init__(
        self,
        *,
        api_factory: Callable[[], SeedOpsAPI] | None = None,
        llm_planner: Callable[..., Any] = compile_llm_plan,
        fallback_planner: Callable[..., CompiledPlanResponse] = compile_fallback_plan,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self._api_factory = api_factory or SeedOpsAPI
        self._llm_planner = llm_planner
        self._fallback_planner = fallback_planner
        self._sleep = sleep_fn
        self._task_orchestrator: TaskOrchestrator | None = None

    def _response_meta(self, *, canonical_tool: str, invoked_tool: str | None = None) -> dict[str, Any]:
        invoked = str(invoked_tool or canonical_tool)
        alias_used = invoked != canonical_tool
        return {
            "canonical_tool": canonical_tool,
            "deprecated_alias_used": alias_used,
            "deprecations": [self._DEPRECATION_NOTICE] if alias_used else [],
        }

    def _task_error_payload(self, *, canonical_tool: str, invoked_tool: str | None, error: Exception) -> dict[str, Any]:
        response_meta = self._response_meta(canonical_tool=canonical_tool, invoked_tool=invoked_tool)
        return {
            "request_id": str(uuid.uuid4()),
            "status": "error",
            "warnings": [],
            "errors": [str(error)],
            "api_version": "seed_agent.v2",
            "service_surface": "seed_agent_mcp",
            "agent_core": "seed-agent",
            **response_meta,
            "session": None,
            "questions": [],
            "proposed_plan": {},
            "execution": {},
            "report_summary": {},
        }

    def _get_task_orchestrator(self) -> TaskOrchestrator:
        if self._task_orchestrator is None:
            self._task_orchestrator = TaskOrchestrator(run_ops_callable=self.run_ops)
        return self._task_orchestrator

    def _build_fallback_plan(
        self,
        *,
        request_id: str,
        request: str,
        workspace_name: str,
        attach_output_dir: str | None,
        attach_name_regex: str | None,
        policy_profile: str,
        follow_job: bool,
        download_artifacts: bool,
        artifacts_dir: str,
        fallback_reason: str,
        inherited_warnings: list[str] | None = None,
        response_meta: dict[str, Any] | None = None,
    ) -> CompiledPlanResponse:
        fallback = self._fallback_planner(
            request_id=request_id,
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            fallback_reason=fallback_reason,
        )
        fallback.follow_job = bool(follow_job)
        fallback.download_artifacts = bool(download_artifacts)
        fallback.artifacts_dir = str(artifacts_dir or fallback.artifacts_dir)
        fallback.warnings.extend(list(inherited_warnings or []))
        fallback.policy = {**fallback.policy, **check_playbook_policy(fallback.playbook_yaml or "", policy_profile)}

        if response_meta is not None:
            fallback.canonical_tool = str(response_meta.get("canonical_tool") or fallback.canonical_tool)
            fallback.deprecated_alias_used = bool(response_meta.get("deprecated_alias_used"))
            fallback.deprecations = list(response_meta.get("deprecations") or [])
        return fallback

    def policy_check(
        self,
        *,
        command: str,
        policy_profile: str = "read_only",
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        profile = resolve_policy_profile(policy_profile)
        allowed, reason, requires_confirmation = evaluate_command_policy(command, profile)
        response_meta = self._response_meta(canonical_tool="seed_agent_policy_check", invoked_tool=invoked_tool)
        payload = PolicyCheckResponse(
            request_id=str(uuid.uuid4()),
            status="ok" if allowed else "blocked",
            warnings=[],
            errors=[] if allowed else [reason],
            **response_meta,
            command=str(command or ""),
            policy_profile=profile,
            allowed=allowed,
            reason=reason,
            requires_confirmation=requires_confirmation,
        )
        return payload.model_dump()

    def compile_playbook(
        self,
        *,
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        request_id: str | None = None,
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str = "./seedops_artifacts",
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        rid = request_id or str(uuid.uuid4())
        profile = resolve_policy_profile(policy_profile)
        warnings: list[str] = []
        response_meta = self._response_meta(canonical_tool="seed_agent_plan", invoked_tool=invoked_tool)

        if profile == "read_only" and any(hint in request.lower() for hint in _RISKY_REQUEST_HINTS):
            blocked = CompiledPlanResponse(
                request_id=rid,
                status="blocked",
                warnings=[],
                errors=["Request contains risky intent that is blocked by read_only policy."],
                **response_meta,
                planner_mode="template_fallback",
                workspace=WorkspacePlan(name=workspace_name),
                policy={
                    "policy_profile": profile,
                    "allowed": False,
                    "blocked_reasons": ["risky intent in request"],
                    "actions_checked": [],
                    "requires_confirmation": False,
                },
                fallback_used=False,
                follow_job=bool(follow_job),
                download_artifacts=bool(download_artifacts),
                artifacts_dir=str(artifacts_dir),
                notes=[],
            )
            return blocked.model_dump()

        capabilities: dict[str, Any] = {}
        try:
            api_for_caps = self._api_factory()
            capabilities = api_for_caps.seedops_capabilities()
        except Exception as exc:
            warnings.append(f"Unable to fetch seedops capabilities: {exc}")

        llm_error: Exception | None = None
        try:
            llm_plan = self._llm_planner(
                request=request,
                workspace_name=workspace_name,
                attach_output_dir=attach_output_dir,
                attach_name_regex=attach_name_regex,
                policy_profile=profile,
                capabilities=capabilities,
            )
            compiled = CompiledPlanResponse(
                request_id=rid,
                status="ok",
                warnings=list(warnings),
                errors=[],
                **response_meta,
                planner_mode="llm_primary",
                playbook_yaml=llm_plan.playbook_yaml,
                workspace=llm_plan.workspace,
                policy={"policy_profile": profile},
                fallback_used=False,
                follow_job=bool(follow_job),
                download_artifacts=bool(download_artifacts),
                artifacts_dir=str(artifacts_dir or llm_plan.artifacts_dir),
                notes=list(llm_plan.notes or []),
            )
        except Exception as exc:
            llm_error = exc
            compiled = self._build_fallback_plan(
                request_id=rid,
                request=request,
                workspace_name=workspace_name,
                attach_output_dir=attach_output_dir,
                attach_name_regex=attach_name_regex,
                policy_profile=profile,
                follow_job=follow_job,
                download_artifacts=download_artifacts,
                artifacts_dir=str(artifacts_dir),
                fallback_reason=str(exc),
                inherited_warnings=warnings,
                response_meta=response_meta,
            )

        policy_eval = check_playbook_policy(compiled.playbook_yaml or "", profile)
        compiled.policy = {**compiled.policy, **policy_eval}

        if not bool(policy_eval.get("allowed", False)) and compiled.planner_mode == "llm_primary":
            # Deterministic downgrade when LLM plan violates read-only policy.
            fallback = self._build_fallback_plan(
                request_id=rid,
                request=request,
                workspace_name=workspace_name,
                attach_output_dir=attach_output_dir,
                attach_name_regex=attach_name_regex,
                policy_profile=profile,
                follow_job=follow_job,
                download_artifacts=download_artifacts,
                artifacts_dir=str(artifacts_dir),
                fallback_reason="LLM plan violated policy",
                inherited_warnings=compiled.warnings,
                response_meta=response_meta,
            )
            fallback.warnings.append("LLM plan violated policy; switched to template fallback.")
            compiled = fallback

        if llm_error is not None and compiled.planner_mode == "template_fallback":
            compiled.warnings.append(f"LLM planner unavailable: {llm_error}")

        if compiled.status == "ok" and not bool(compiled.policy.get("allowed", False)):
            compiled.status = "blocked"
            blocked_reasons = list(compiled.policy.get("blocked_reasons") or [])
            compiled.errors.extend(blocked_reasons or ["policy blocked generated playbook"]) 

        if compiled.status == "ok" and compiled.workspace is None:
            compiled.status = "error"
            compiled.errors.append("compiled workspace is missing")

        return compiled.model_dump()

    def run_ops(
        self,
        *,
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str = "./seedops_artifacts",
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        rid = str(uuid.uuid4())
        response_meta = self._response_meta(canonical_tool="seed_agent_run", invoked_tool=invoked_tool)
        compiled_dict = self.compile_playbook(
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            request_id=rid,
            follow_job=follow_job,
            download_artifacts=download_artifacts,
            artifacts_dir=artifacts_dir,
        )
        compiled = CompiledPlanResponse.model_validate(compiled_dict)

        if compiled.status != "ok":
            resp = OpsRunResponse(
                request_id=rid,
                status=compiled.status,
                warnings=list(compiled.warnings),
                errors=list(compiled.errors),
                **response_meta,
                compiled_plan=compiled,
                job={},
                artifacts={},
                summary={"message": "Execution skipped due to plan status."},
            )
            return resp.model_dump()

        try:
            api = self._api_factory()
        except Exception as exc:
            resp = OpsRunResponse(
                request_id=rid,
                status="upstream_error",
                warnings=list(compiled.warnings),
                errors=[f"failed to initialize SeedOps API: {exc}"],
                **response_meta,
                compiled_plan=compiled,
            )
            return resp.model_dump()

        try:
            workspace = compiled.workspace or WorkspacePlan(name=workspace_name)
            workspace_id = self._ensure_workspace(api, workspace.name)
            if workspace.attach is not None:
                if workspace.attach.type == "compose":
                    api.workspace_attach_compose(workspace_id, workspace.attach.output_dir or "")
                else:
                    api.workspace_attach_labels(
                        workspace_id,
                        workspace.attach.name_regex or "",
                        label_prefix=workspace.attach.label_prefix,
                    )

            validation = api.playbook_validate(compiled.playbook_yaml or "")
            if not bool(validation.get("valid", False)):
                validation_error = str(validation.get("error") or "invalid playbook")
                if compiled.planner_mode == "llm_primary":
                    fallback = self._build_fallback_plan(
                        request_id=rid,
                        request=request,
                        workspace_name=workspace_name,
                        attach_output_dir=attach_output_dir,
                        attach_name_regex=attach_name_regex,
                        policy_profile=resolve_policy_profile(policy_profile),
                        follow_job=compiled.follow_job,
                        download_artifacts=compiled.download_artifacts,
                        artifacts_dir=compiled.artifacts_dir,
                        fallback_reason=f"LLM playbook validation failed: {validation_error}",
                        inherited_warnings=compiled.warnings,
                    )
                    fallback.canonical_tool = compiled.canonical_tool
                    fallback.deprecated_alias_used = compiled.deprecated_alias_used
                    fallback.deprecations = list(compiled.deprecations)
                    fallback.warnings.append(
                        f"LLM playbook failed SeedOps validation ({validation_error}); switched to template fallback."
                    )
                    if fallback.status == "ok" and not bool(fallback.policy.get("allowed", False)):
                        fallback.status = "blocked"
                        blocked_reasons = list(fallback.policy.get("blocked_reasons") or [])
                        fallback.errors.extend(blocked_reasons or ["policy blocked generated playbook"])

                    if fallback.status != "ok":
                        resp = OpsRunResponse(
                            request_id=rid,
                            status=fallback.status,
                            warnings=list(fallback.warnings),
                            errors=list(fallback.errors),
                            **response_meta,
                            compiled_plan=fallback,
                            job={},
                            artifacts={},
                            summary={"validation": validation, "message": "Execution skipped due to fallback plan status."},
                        )
                        return resp.model_dump()

                    fallback_validation = api.playbook_validate(fallback.playbook_yaml or "")
                    if not bool(fallback_validation.get("valid", False)):
                        resp = OpsRunResponse(
                            request_id=rid,
                            status="error",
                            warnings=list(fallback.warnings),
                            errors=[
                                "playbook validation failed after fallback: "
                                f"{fallback_validation.get('error') or 'invalid fallback playbook'}"
                            ],
                            **response_meta,
                            compiled_plan=fallback,
                            summary={"validation": validation, "fallback_validation": fallback_validation},
                        )
                        return resp.model_dump()
                    compiled = fallback
                    validation = fallback_validation
                else:
                    resp = OpsRunResponse(
                        request_id=rid,
                        status="error",
                        warnings=list(compiled.warnings),
                        errors=[f"playbook validation failed: {validation_error}"],
                        **response_meta,
                        compiled_plan=compiled,
                        summary={"validation": validation},
                    )
                    return resp.model_dump()

            run_result = api.playbook_run(workspace_id, compiled.playbook_yaml or "")
            job_id = str(run_result.get("job_id") or "")
            if not job_id:
                raise SeedOpsError("playbook_run did not return job_id")

            final_job: dict[str, Any] = {}
            job_steps: dict[str, Any] = {}
            terminal_status = "queued"
            if compiled.follow_job:
                terminal_status, final_job, job_steps = self._follow_job(api, job_id)
            else:
                terminal_status = str((run_result.get("status") or "queued"))

            artifacts = api.artifacts_list(job_id, limit=200)
            downloaded: list[dict[str, Any]] = []
            if compiled.download_artifacts:
                downloaded = self._download_artifacts(
                    api,
                    artifacts=artifacts,
                    out_dir=compiled.artifacts_dir,
                    chunk_bytes=65536,
                )

            status = "ok"
            errors: list[str] = []
            if compiled.follow_job and terminal_status not in {"succeeded", "succeeded_with_errors"}:
                status = "error"
                errors.append(f"job finished with status: {terminal_status}")

            summary = {
                "workspace_id": workspace_id,
                "job_id": job_id,
                "job_status": terminal_status,
                "artifact_count": len(artifacts.get("artifacts") or []),
                "downloaded_count": len(downloaded),
            }

            resp = OpsRunResponse(
                request_id=rid,
                status=status,
                warnings=list(compiled.warnings),
                errors=errors,
                **response_meta,
                compiled_plan=compiled,
                job={
                    "run": run_result,
                    "final": final_job,
                    "steps": job_steps,
                },
                artifacts={
                    "list": artifacts,
                    "downloaded": downloaded,
                },
                summary=summary,
            )
            return resp.model_dump()
        except TimeoutError as exc:
            resp = OpsRunResponse(
                request_id=rid,
                status="timeout",
                warnings=list(compiled.warnings),
                errors=[str(exc)],
                **response_meta,
                compiled_plan=compiled,
            )
            return resp.model_dump()
        except SeedOpsError as exc:
            resp = OpsRunResponse(
                request_id=rid,
                status="upstream_error",
                warnings=list(compiled.warnings),
                errors=[str(exc)],
                **response_meta,
                compiled_plan=compiled,
            )
            return resp.model_dump()
        except Exception as exc:
            resp = OpsRunResponse(
                request_id=rid,
                status="error",
                warnings=list(compiled.warnings),
                errors=[str(exc)],
                **response_meta,
                compiled_plan=compiled,
            )
            return resp.model_dump()

    def download_artifacts(
        self,
        *,
        job_id: str,
        out_dir: str = "./seedops_artifacts",
        limit: int = 200,
        chunk_bytes: int = 65536,
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        rid = str(uuid.uuid4())
        response_meta = self._response_meta(canonical_tool="seed_agent_artifacts_download", invoked_tool=invoked_tool)
        try:
            api = self._api_factory()
            artifacts = api.artifacts_list(job_id, limit=int(limit))
            downloaded = self._download_artifacts(
                api,
                artifacts=artifacts,
                out_dir=out_dir,
                chunk_bytes=int(chunk_bytes),
            )
            payload = ArtifactsDownloadResponse(
                request_id=rid,
                status="ok",
                warnings=[],
                errors=[],
                **response_meta,
                job_id=job_id,
                out_dir=str(out_dir),
                downloaded=downloaded,
            )
            return payload.model_dump()
        except SeedOpsError as exc:
            payload = ArtifactsDownloadResponse(
                request_id=rid,
                status="upstream_error",
                warnings=[],
                errors=[str(exc)],
                **response_meta,
                job_id=job_id,
                out_dir=str(out_dir),
                downloaded=[],
            )
            return payload.model_dump()
        except Exception as exc:
            payload = ArtifactsDownloadResponse(
                request_id=rid,
                status="error",
                warnings=[],
                errors=[str(exc)],
                **response_meta,
                job_id=job_id,
                out_dir=str(out_dir),
                downloaded=[],
            )
            return payload.model_dump()

    def task_catalog(
        self,
        *,
        track: str = "all",
        baseline: str = "all",
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        try:
            response_meta = self._response_meta(
                canonical_tool="seed_agent_task_catalog",
                invoked_tool=invoked_tool,
            )
            return self._get_task_orchestrator().task_catalog(
                track=track,
                baseline=baseline,
                response_meta=response_meta,
            )
        except Exception as exc:
            return self._task_error_payload(
                canonical_tool="seed_agent_task_catalog",
                invoked_tool=invoked_tool,
                error=exc,
            )

    def task_begin(
        self,
        *,
        task_id: str,
        objective: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        context_json: str = "{}",
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        try:
            response_meta = self._response_meta(
                canonical_tool="seed_agent_task_begin",
                invoked_tool=invoked_tool,
            )
            return self._get_task_orchestrator().task_begin(
                task_id=task_id,
                objective=objective,
                workspace_name=workspace_name,
                attach_output_dir=attach_output_dir,
                attach_name_regex=attach_name_regex,
                context_json=context_json,
                response_meta=response_meta,
            )
        except Exception as exc:
            return self._task_error_payload(
                canonical_tool="seed_agent_task_begin",
                invoked_tool=invoked_tool,
                error=exc,
            )

    def task_reply(
        self,
        *,
        session_id: str,
        answers_json: str,
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        try:
            response_meta = self._response_meta(
                canonical_tool="seed_agent_task_reply",
                invoked_tool=invoked_tool,
            )
            return self._get_task_orchestrator().task_reply(
                session_id=session_id,
                answers_json=answers_json,
                response_meta=response_meta,
            )
        except Exception as exc:
            return self._task_error_payload(
                canonical_tool="seed_agent_task_reply",
                invoked_tool=invoked_tool,
                error=exc,
            )

    def task_execute(
        self,
        *,
        session_id: str,
        approval_token: str | None = None,
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str = "./seedops_artifacts",
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        try:
            response_meta = self._response_meta(
                canonical_tool="seed_agent_task_execute",
                invoked_tool=invoked_tool,
            )
            return self._get_task_orchestrator().task_execute(
                session_id=session_id,
                approval_token=approval_token,
                follow_job=follow_job,
                download_artifacts=download_artifacts,
                artifacts_dir=artifacts_dir,
                response_meta=response_meta,
            )
        except Exception as exc:
            return self._task_error_payload(
                canonical_tool="seed_agent_task_execute",
                invoked_tool=invoked_tool,
                error=exc,
            )

    def task_status(
        self,
        *,
        session_id: str,
        invoked_tool: str | None = None,
    ) -> dict[str, Any]:
        try:
            response_meta = self._response_meta(
                canonical_tool="seed_agent_task_status",
                invoked_tool=invoked_tool,
            )
            return self._get_task_orchestrator().task_status(
                session_id=session_id,
                response_meta=response_meta,
            )
        except Exception as exc:
            return self._task_error_payload(
                canonical_tool="seed_agent_task_status",
                invoked_tool=invoked_tool,
                error=exc,
            )

    def _ensure_workspace(self, api: SeedOpsAPI, workspace_name: str) -> str:
        rows = api.workspace_list().get("workspaces", []) or []
        for row in rows:
            if isinstance(row, dict) and row.get("name") == workspace_name:
                return str(row.get("workspace_id"))

        created = api.workspace_create(workspace_name)
        workspace_id = str(created.get("workspace_id") or "")
        if not workspace_id:
            raise SeedOpsError("workspace_create did not return workspace_id")
        return workspace_id

    def _follow_job(
        self,
        api: SeedOpsAPI,
        job_id: str,
        *,
        poll_interval_seconds: float = 0.5,
        timeout_seconds: float = 300.0,
    ) -> tuple[str, dict[str, Any], dict[str, Any]]:
        deadline = time.monotonic() + max(1.0, float(timeout_seconds))
        while True:
            current = api.job_get(job_id)
            job = current.get("job") if isinstance(current, dict) else {}
            status = str((job or {}).get("status") or "")
            if status in _TERMINAL_JOB_STATUSES:
                steps = api.job_steps_list(job_id, since_step_id=0, limit=200)
                return status, current, steps
            if time.monotonic() > deadline:
                raise TimeoutError(f"job follow timed out for job_id={job_id}, status={status}")
            self._sleep(max(0.1, float(poll_interval_seconds)))

    def _download_artifacts(
        self,
        api: SeedOpsAPI,
        *,
        artifacts: dict[str, Any],
        out_dir: str,
        chunk_bytes: int,
    ) -> list[dict[str, Any]]:
        rows = artifacts.get("artifacts", []) if isinstance(artifacts, dict) else []
        out_dir_abs = os.path.abspath(str(out_dir or "./seedops_artifacts"))
        os.makedirs(out_dir_abs, exist_ok=True)

        downloaded: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            artifact_id = str(row.get("artifact_id") or "")
            name = str(row.get("name") or "artifact").replace("/", "_")
            if not artifact_id:
                continue
            out_path = os.path.join(out_dir_abs, name)
            dl = api.download_artifact(artifact_id, out_path=out_path, chunk_bytes=int(chunk_bytes))
            downloaded.append(dl)
        return downloaded
