"""R6-16: the five agent API routes (design §8.1)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from cairn_adapters.auth_oidc import JwtAuthenticator, OidcSettings
from cairn_api import create_app
from cairn_kernel.hex import TenantId
from cairn_kernel.model.ports import StructuredOutputExpectation
from cairn_kernel.security import Role
from cairn_kernel.tenancy import TenantContext, tenant_scope
from cairn_kits.loop import AgentSpec, PromptRegistry, RunBudget
from cairn_kits.loop.contract import AgentStep, StepKind, complete_with_proposal
from cairn_kits.mcp import BoundedContextServer, McpRegistry, ToolCapability
from cairn_modules.agents.runs import FakeAgentRunRepository
from fastapi.testclient import TestClient

SECRET = "test-secret-that-is-long-enough-for-hs256"
ISSUER = "https://issuer.example.test"
AUDIENCE = "cairn-api"
TENANT_A = "6f0f0f31-6d0c-4f25-9a45-1d0e1a0f1f6a"
TENANT_B = "1b1b1b1b-2c2c-4d4d-8e8e-3f3f3f3f3f3f"
PROJECT_ID = "22222222-2222-2222-2222-222222222222"

_OUTPUT_SCHEMA = StructuredOutputExpectation(
    schema_name="demo_proposal.v1",
    schema={
        "type": "object",
        "required": ["summary"],
        "properties": {"summary": {"type": "string"}},
    },
)


def _authenticator() -> JwtAuthenticator:
    return JwtAuthenticator(
        OidcSettings(issuer=ISSUER, audience=AUDIENCE, algorithms=("HS256",), secret=SECRET)
    )


def _token(
    *, tenant_id: str = TENANT_A, subject: str = "user-1", roles: list[str] | None = None
) -> str:
    issued = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": subject,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": int(issued.timestamp()),
            "exp": int((issued + timedelta(minutes=5)).timestamp()),
            "tenant_id": tenant_id,
            "roles": roles if roles is not None else ["ENGINEER"],
        },
        SECRET,
        algorithm="HS256",
    )


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _tenant_a_scope():
    """The request path binds a tenant scope itself (``AuthMiddleware``);
    a test driving ``FakeAgentRunRepository`` directly, outside a
    request, needs the same ambient context its own tenant-isolation
    checks require."""

    return tenant_scope(
        TenantContext(
            tenant_id=TenantId(TENANT_A),
            project_id=None,
            actor_id="user-1",
            actor_roles=("ENGINEER",),
            correlation_id="r6-16-agents-api-test",
        )
    )


def _budget(**overrides: object) -> RunBudget:
    kwargs: dict[str, object] = {
        "max_steps": 10,
        "max_model_calls": 10,
        "max_wall_clock_seconds": 300,
        "max_total_tokens": 100_000,
        "max_cost_micro_usd": 500_000,
    }
    kwargs.update(overrides)
    return RunBudget(**kwargs)  # type: ignore[arg-type]


def _prompt_registry(tmp_path: Path) -> PromptRegistry:
    agent_dir = tmp_path / "demo-agent"
    agent_dir.mkdir()
    (agent_dir / "system.v1.md").write_text(
        "---\nid: demo-agent/system\nversion: 1\n---\n\nbody\n", encoding="utf-8"
    )
    return PromptRegistry.load(tmp_path)


def _mcp_registry() -> McpRegistry:
    registry = McpRegistry()
    registry.register(
        BoundedContextServer(
            context_id="fixture",
            name="fixture",
            tools=("estate.read_estate",),
            capabilities={"estate.read_estate": ToolCapability.READ},
            handle=lambda tool_name, arguments: None,
        )
    )
    return registry


def _spec(tmp_path: Path, **overrides: object) -> AgentSpec:
    kwargs: dict[str, object] = {
        "agent_id": "demo-agent",
        "version": 1,
        "toolset": ("estate.read_estate",),
        "required_role": Role.ENGINEER,
        "prompt_references": (("demo-agent/system", 1),),
        "budget": _budget(),
        "output_schema": _OUTPUT_SCHEMA,
        "prompt_registry": _prompt_registry(tmp_path),
        "mcp_registry": _mcp_registry(),
        "tool_roles": {"estate.read_estate": Role.ENGINEER},
    }
    kwargs.update(overrides)
    return AgentSpec.build(**kwargs)  # type: ignore[arg-type]


@pytest.fixture
def repository() -> FakeAgentRunRepository:
    return FakeAgentRunRepository()


@pytest.fixture
def spec(tmp_path: Path) -> AgentSpec:
    return _spec(tmp_path)


@pytest.fixture
def client(repository: FakeAgentRunRepository, spec: AgentSpec) -> TestClient:
    app = create_app(
        authenticator=_authenticator(),
        assertion_secret=b"test-assertion-secret",
        agent_catalog={"demo-agent": spec},
        agent_run_repository=repository,
    )
    return TestClient(app)


def _start(
    client: TestClient,
    *,
    roles: list[str] | None = None,
    idempotency_key: str = "key-1",
    **body: object,
) -> object:
    payload = {"agent_id": "demo-agent", "inputs": {}}
    payload.update(body)
    return client.post(
        f"/v1/projects/{PROJECT_ID}/agent-runs",
        json=payload,
        headers={**_auth(_token(roles=roles)), "Idempotency-Key": idempotency_key},
    )


def test_start_agent_run_enqueues_and_returns_202(
    client: TestClient, repository: FakeAgentRunRepository
) -> None:
    response = _start(client)
    assert response.status_code == 202
    body = response.json()
    assert body["state"] == "PENDING"
    run = repository.load(body["run_id"])
    assert run.state.value == "PENDING"


def test_start_agent_run_requires_the_agents_required_role(client: TestClient) -> None:
    response = _start(client, roles=["VIEWER"])
    assert response.status_code == 403


def test_start_agent_run_unknown_agent_is_not_found(client: TestClient) -> None:
    response = _start(client, agent_id="no-such-agent")
    assert response.status_code == 404


def test_start_agent_run_missing_idempotency_key_is_rejected(client: TestClient) -> None:
    response = client.post(
        f"/v1/projects/{PROJECT_ID}/agent-runs",
        json={"agent_id": "demo-agent", "inputs": {}},
        headers=_auth(_token()),
    )
    assert response.status_code == 422


def test_repeated_start_with_the_same_idempotency_key_creates_one_run(
    client: TestClient, repository: FakeAgentRunRepository
) -> None:
    first = _start(client, idempotency_key="same-key")
    second = _start(client, idempotency_key="same-key")
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["run_id"] == second.json()["run_id"]
    # exactly one run was actually enqueued
    with _tenant_a_scope():
        pending = repository.claim_next_pending(tenant_id=TENANT_A)
        assert pending is not None
        assert repository.claim_next_pending(tenant_id=TENANT_A) is None


def test_same_idempotency_key_with_a_different_body_conflicts(client: TestClient) -> None:
    first = _start(client, idempotency_key="same-key", inputs={"a": 1})
    second = _start(client, idempotency_key="same-key", inputs={"a": 2})
    assert first.status_code == 202
    assert second.status_code == 409


def test_budget_override_may_only_lower_a_budget(
    client: TestClient, repository: FakeAgentRunRepository
) -> None:
    lowered = _start(client, idempotency_key="k-lower", budget_override={"max_steps": 1})
    assert lowered.status_code == 202
    raised = _start(client, idempotency_key="k-raise", budget_override={"max_steps": 1000})
    assert raised.status_code == 422


def test_get_agent_run_returns_the_header(client: TestClient) -> None:
    created = _start(client).json()
    response = client.get(f"/v1/agent-runs/{created['run_id']}", headers=_auth(_token()))
    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == created["run_id"]
    assert body["agent_id"] == "demo-agent"
    assert body["budget"]["max_steps"] == 10
    assert body["consumption"]["STEPS"] == 0


def test_get_agent_run_another_tenant_is_not_found(client: TestClient) -> None:
    created = _start(client).json()
    response = client.get(
        f"/v1/agent-runs/{created['run_id']}", headers=_auth(_token(tenant_id=TENANT_B))
    )
    assert response.status_code == 404


def test_get_agent_run_unknown_run_is_not_found(client: TestClient) -> None:
    response = client.get("/v1/agent-runs/no-such-run", headers=_auth(_token()))
    assert response.status_code == 404


def _complete_with_proposal(
    repository: FakeAgentRunRepository, spec: AgentSpec, run_id: str, proposal: dict[str, object]
) -> None:
    with _tenant_a_scope():
        claimed = repository.claim_next_pending(tenant_id=TENANT_A)
        assert claimed is not None
        step = AgentStep(
            index=0,
            kind=StepKind.MODEL_CALL,
            detail={
                "provider": "fake",
                "model": "fake-model-v1",
                "input_tokens": 1,
                "output_tokens": 1,
            },
        )
        repository.append_step(run_id, step)
        run = claimed.with_step(step)
        terminal = complete_with_proposal(run, spec, proposal)
        repository.complete(terminal)


def test_get_agent_run_steps_supports_after_filter(
    client: TestClient, repository: FakeAgentRunRepository, spec: AgentSpec
) -> None:
    created = _start(client).json()
    _complete_with_proposal(repository, spec, created["run_id"], {"summary": "s"})

    response = client.get(f"/v1/agent-runs/{created['run_id']}/steps", headers=_auth(_token()))
    assert response.status_code == 200
    assert len(response.json()["steps"]) == 1

    after_response = client.get(
        f"/v1/agent-runs/{created['run_id']}/steps?after=0", headers=_auth(_token())
    )
    assert after_response.json()["steps"] == []


def test_get_agent_run_proposal_returns_the_validated_proposal_and_approval_endpoint(
    client: TestClient, repository: FakeAgentRunRepository, spec: AgentSpec
) -> None:
    created = _start(client).json()
    _complete_with_proposal(repository, spec, created["run_id"], {"summary": "s"})

    response = client.get(f"/v1/agent-runs/{created['run_id']}/proposal", headers=_auth(_token()))
    assert response.status_code == 200
    body = response.json()
    assert body["proposal"] == {"summary": "s"}
    assert body["approval_endpoint"] is None  # demo-agent has no template registered


def test_get_agent_run_proposal_before_completion_is_not_found(client: TestClient) -> None:
    created = _start(client).json()
    response = client.get(f"/v1/agent-runs/{created['run_id']}/proposal", headers=_auth(_token()))
    assert response.status_code == 404


def test_cancel_a_running_run_seals_evidence_and_terminates_cancelled(
    client: TestClient, repository: FakeAgentRunRepository
) -> None:
    created = _start(client).json()
    with _tenant_a_scope():
        repository.claim_next_pending(tenant_id=TENANT_A)

    response = client.post(f"/v1/agent-runs/{created['run_id']}:cancel", headers=_auth(_token()))
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "CANCELLED"
    assert "evidence_payload_hash" in body
    assert repository.load(created["run_id"]).state.value == "CANCELLED"


def test_cancel_an_already_terminal_run_is_rejected(
    client: TestClient, repository: FakeAgentRunRepository, spec: AgentSpec
) -> None:
    created = _start(client).json()
    _complete_with_proposal(repository, spec, created["run_id"], {"summary": "s"})

    response = client.post(f"/v1/agent-runs/{created['run_id']}:cancel", headers=_auth(_token()))
    assert response.status_code == 422


def test_cancel_requires_the_agents_required_role(client: TestClient) -> None:
    created = _start(client).json()
    response = client.post(
        f"/v1/agent-runs/{created['run_id']}:cancel", headers=_auth(_token(roles=["VIEWER"]))
    )
    assert response.status_code == 403


def test_there_is_no_approve_or_reject_route_on_an_agent_run(client: TestClient) -> None:
    created = _start(client).json()
    for path in (
        f"/v1/agent-runs/{created['run_id']}:approve",
        f"/v1/agent-runs/{created['run_id']}:reject",
    ):
        response = client.post(path, headers=_auth(_token()))
        # No POST route for either action exists: either genuinely 404,
        # or (since ":approve"/":reject" is absorbed into the {run_id}
        # path parameter of the GET-only run route) 405 Method Not
        # Allowed -- both prove no such route accepts this request.
        assert response.status_code in (404, 405)
