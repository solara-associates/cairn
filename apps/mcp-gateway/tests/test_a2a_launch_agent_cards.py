"""R6-18: the three launch agents' own A2A cards (design §6).

Every published card carries ``propose_only: true`` and a resolvable
``approval_endpoint``; no published skill's name or declared capability
is a mutation, an approval or an execution, asserted over every card
this unit's bridge publishes (the three launch-agent cards -- the
seven per-server cards are untouched, proven unchanged by
``test_a2a_bridge.py``/``test_a2a_bridge_conformance.py``, since a
per-server card's own skills may legitimately include a mutating tool
registered for human/API callers, never for an agent's toolset).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from cairn_kernel.errors import MissingDependencyError
from cairn_kernel.model.ports import StructuredOutputExpectation
from cairn_kernel.security import Role
from cairn_kits.loop import AgentSpec, PromptRegistry, RunBudget
from cairn_kits.mcp import BoundedContextServer, McpRegistry, ToolCapability
from cairn_mcp_gateway.a2a_bridge import (
    LAUNCH_AGENT_APPROVAL_ENDPOINTS,
    A2ABridge,
    launch_agent_card_for,
    launch_agent_cards_for,
)
from cairn_mcp_gateway.gateway import McpGateway

_OUTPUT_SCHEMA = StructuredOutputExpectation(
    schema_name="demo_proposal.v1",
    schema={"type": "object", "required": ["summary"], "properties": {"summary": {"type": "string"}}},
)


def _budget() -> RunBudget:
    return RunBudget(
        max_steps=10,
        max_model_calls=10,
        max_wall_clock_seconds=300,
        max_total_tokens=100_000,
        max_cost_micro_usd=500_000,
    )


def _prompt_registry(tmp_path: Path, agent_id: str) -> PromptRegistry:
    agent_dir = tmp_path / agent_id
    agent_dir.mkdir()
    (agent_dir / "system.v1.md").write_text(
        f"---\nid: {agent_id}/system\nversion: 1\n---\n\nbody\n", encoding="utf-8"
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


def _spec(tmp_path: Path, agent_id: str, **overrides: object) -> AgentSpec:
    kwargs: dict[str, object] = {
        "agent_id": agent_id,
        "version": 1,
        "toolset": ("estate.read_estate",),
        "required_role": Role.ENGINEER,
        "prompt_references": ((f"{agent_id}/system", 1),),
        "budget": _budget(),
        "output_schema": _OUTPUT_SCHEMA,
        "prompt_registry": _prompt_registry(tmp_path, agent_id),
        "mcp_registry": _mcp_registry(),
        "tool_roles": {"estate.read_estate": Role.ENGINEER},
    }
    kwargs.update(overrides)
    return AgentSpec.build(**kwargs)  # type: ignore[arg-type]


def test_launch_agent_card_carries_schema_budget_role_and_approval_endpoint(
    tmp_path: Path,
) -> None:
    spec = _spec(tmp_path, "assessment-explainer")

    card = launch_agent_card_for(spec)

    assert card.agent_id == "assessment-explainer"
    assert card.skills == ("estate.read_estate",)
    assert card.schema_name == "demo_proposal.v1"
    assert card.budget == {
        "max_steps": 10,
        "max_model_calls": 10,
        "max_wall_clock_seconds": 300,
        "max_total_tokens": 100_000,
        "max_cost_micro_usd": 500_000,
    }
    assert card.required_role == "ENGINEER"
    assert card.propose_only is True
    assert card.approval_endpoint == LAUNCH_AGENT_APPROVAL_ENDPOINTS["assessment-explainer"]


def test_an_agent_id_with_no_registered_approval_endpoint_is_refused(tmp_path: Path) -> None:
    spec = _spec(tmp_path, "not-a-launch-agent")

    with pytest.raises(MissingDependencyError):
        launch_agent_card_for(spec)


def test_every_published_launch_agent_card_is_propose_only_with_no_mutating_skill(
    tmp_path: Path,
) -> None:
    specs = tuple(
        _spec(tmp_path, agent_id)
        for agent_id in ("assessment-explainer", "design-proposer", "modernize-proposer")
    )

    cards = launch_agent_cards_for(specs)

    assert len(cards) == 3
    registry = _mcp_registry()
    for card in cards:
        assert card.propose_only is True
        assert card.approval_endpoint is not None
        for skill in card.skills:
            capability = registry.capability_of(skill)
            assert capability in (ToolCapability.READ, ToolCapability.PROPOSE)


def test_bridge_publishes_launch_agent_cards_alongside_per_server_cards(tmp_path: Path) -> None:
    from cairn_adapters.auth_oidc import JwtAuthenticator, OidcSettings

    registry = _mcp_registry()
    authenticator = JwtAuthenticator(
        OidcSettings(
            issuer="https://issuer.example.test",
            audience="cairn-mcp-gateway",
            algorithms=("HS256",),
            secret="unit-test-secret-does-not-leave-this-process",
        )
    )
    gateway = McpGateway(authenticator=authenticator, registry=registry)
    spec = _spec(tmp_path, "assessment-explainer")
    bridge = A2ABridge(gateway=gateway, launch_agents=(spec,))

    agent_ids = {card.agent_id for card in bridge.agent_cards()}

    assert "fixture" in agent_ids  # the per-server card, unaffected
    assert "assessment-explainer" in agent_ids


def test_with_no_launch_agents_the_bridge_behaves_exactly_as_before(tmp_path: Path) -> None:
    """A bridge built with the default ``launch_agents=()`` publishes
    only per-server cards -- the "existing per-server card tests still
    pass unchanged" acceptance line, proved here too."""
    from cairn_adapters.auth_oidc import JwtAuthenticator, OidcSettings

    registry = _mcp_registry()
    authenticator = JwtAuthenticator(
        OidcSettings(
            issuer="https://issuer.example.test",
            audience="cairn-mcp-gateway",
            algorithms=("HS256",),
            secret="unit-test-secret-does-not-leave-this-process",
        )
    )
    gateway = McpGateway(authenticator=authenticator, registry=registry)
    bridge = A2ABridge(gateway=gateway)

    cards = bridge.agent_cards()

    assert len(cards) == 1
    assert cards[0].agent_id == "fixture"
    assert cards[0].propose_only is None
