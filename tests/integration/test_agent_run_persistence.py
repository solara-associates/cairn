"""R6-15/R6-16: migration 0009's (and 0010's CANCELLED-state addition)
own triggers actually firing for ``agent_run``/``agent_step`` -- the
transition table mirroring
``cairn_kits.loop.contract.ALLOWED_AGENT_RUN_TRANSITIONS``, the
proposal/state biconditional, step monotonicity, step append-only-ness,
and a step's tenant/project matching its run.

No ``AgentRunRepository`` adapter is written against this table yet
(R6-15's own in-memory scope, see ``cairn_modules.agents.runs``'s module
docstring) -- this proves the schema itself, the same way
``test_transformation_run_persistence.py`` proves migration 0008's
triggers independently of which adapter will eventually sit on top.
"""

from __future__ import annotations

import uuid

import psycopg
import pytest


def _seed_project(dsn: str) -> dict[str, uuid.UUID]:
    ids = {"tenant": uuid.uuid4(), "project": uuid.uuid4()}
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO tenant (tenant_id, name) VALUES (%s, 'Tenant')", (ids["tenant"],)
        )
        connection.execute(
            "INSERT INTO project (project_id, tenant_id, customer_name, name)"
            " VALUES (%s, %s, 'Customer', 'Project')",
            (ids["project"], ids["tenant"]),
        )
    return ids


def _insert_run(
    connection: psycopg.Connection, ids: dict[str, uuid.UUID], **overrides: object
) -> uuid.UUID:
    row = {
        "agent_id": "assessment-explainer",
        "agent_version": 1,
        "actor": "alice",
        "correlation_id": "corr-1",
        "content_hash": "sha256:abc",
        **overrides,
    }
    result = connection.execute(
        "INSERT INTO agent_run"
        " (tenant_id, project_id, agent_id, agent_version, actor, correlation_id,"
        "  state, content_hash)"
        " VALUES (%(tenant)s, %(project)s, %(agent_id)s, %(agent_version)s, %(actor)s,"
        "  %(correlation_id)s, 'PENDING', %(content_hash)s)"
        " RETURNING run_id",
        {"tenant": ids["tenant"], "project": ids["project"], **row},
    ).fetchone()
    return result[0]


def test_agent_run_must_start_pending(migrated_database: str) -> None:
    ids = _seed_project(migrated_database)
    with (
        pytest.raises(psycopg.errors.CheckViolation, match="must start PENDING"),
        psycopg.connect(migrated_database, autocommit=True) as connection,
    ):
        connection.execute(
            "INSERT INTO agent_run"
            " (tenant_id, project_id, agent_id, agent_version, actor, correlation_id,"
            "  state, content_hash)"
            " VALUES (%s, %s, 'assessment-explainer', 1, 'alice', 'corr-1', 'RUNNING', 'sha256:abc')",
            (ids["tenant"], ids["project"]),
        )


def test_agent_run_transition_table_matches_the_domain_state_machine(
    migrated_database: str,
) -> None:
    ids = _seed_project(migrated_database)
    with psycopg.connect(migrated_database, autocommit=True) as connection:
        run_id = _insert_run(connection, ids)

        with pytest.raises(psycopg.errors.CheckViolation, match="cannot move"):
            connection.execute(
                "UPDATE agent_run SET state = 'COMPLETED', proposal = '{}'::jsonb,"
                " proposal_schema = 'x.v1' WHERE run_id = %s",
                (run_id,),
            )

        connection.execute("UPDATE agent_run SET state = 'RUNNING' WHERE run_id = %s", (run_id,))

        with pytest.raises(psycopg.errors.CheckViolation, match="already"):
            connection.execute(
                "UPDATE agent_run SET state = 'RUNNING' WHERE run_id = %s", (run_id,)
            )


def test_agent_run_proposal_biconditional(migrated_database: str) -> None:
    ids = _seed_project(migrated_database)
    with psycopg.connect(migrated_database, autocommit=True) as connection:
        run_id = _insert_run(connection, ids)
        connection.execute("UPDATE agent_run SET state = 'RUNNING' WHERE run_id = %s", (run_id,))

        with pytest.raises(psycopg.errors.CheckViolation, match="agent_run_proposal_matches_state"):
            connection.execute(
                "UPDATE agent_run SET state = 'COMPLETED' WHERE run_id = %s", (run_id,)
            )

        connection.execute(
            "UPDATE agent_run SET state = 'COMPLETED', proposal = '{\"a\": 1}'::jsonb,"
            " proposal_schema = 'x.v1' WHERE run_id = %s",
            (run_id,),
        )


def test_terminal_agent_run_cannot_be_modified_or_deleted(migrated_database: str) -> None:
    ids = _seed_project(migrated_database)
    with psycopg.connect(migrated_database, autocommit=True) as connection:
        run_id = _insert_run(connection, ids)
        connection.execute("UPDATE agent_run SET state = 'RUNNING' WHERE run_id = %s", (run_id,))
        connection.execute(
            "UPDATE agent_run SET state = 'FAILED', terminal_reason = 'budget' WHERE run_id = %s",
            (run_id,),
        )

        with pytest.raises(psycopg.errors.CheckViolation, match="terminal"):
            connection.execute(
                "UPDATE agent_run SET terminal_reason = 'edited' WHERE run_id = %s",
                (run_id,),
            )
        with pytest.raises(psycopg.errors.CheckViolation, match="terminal"):
            connection.execute("DELETE FROM agent_run WHERE run_id = %s", (run_id,))


def test_agent_run_can_be_cancelled_from_pending_or_running(migrated_database: str) -> None:
    """R6-16 (migration 0010): CANCELLED is reachable from PENDING
    (cancelling a run no worker ever claimed) and from RUNNING, and is
    terminal -- sealed the same way COMPLETED/FAILED/BUDGET_EXCEEDED
    already are."""

    ids = _seed_project(migrated_database)
    with psycopg.connect(migrated_database, autocommit=True) as connection:
        pending_run_id = _insert_run(connection, ids)
        connection.execute(
            "UPDATE agent_run SET state = 'CANCELLED' WHERE run_id = %s", (pending_run_id,)
        )
        with pytest.raises(psycopg.errors.CheckViolation, match="terminal"):
            connection.execute(
                "UPDATE agent_run SET terminal_reason = 'nope' WHERE run_id = %s",
                (pending_run_id,),
            )

        running_run_id = _insert_run(connection, ids)
        connection.execute(
            "UPDATE agent_run SET state = 'RUNNING' WHERE run_id = %s", (running_run_id,)
        )
        connection.execute(
            "UPDATE agent_run SET state = 'CANCELLED' WHERE run_id = %s", (running_run_id,)
        )
        with pytest.raises(psycopg.errors.CheckViolation, match="terminal"):
            connection.execute("DELETE FROM agent_run WHERE run_id = %s", (running_run_id,))


def test_agent_step_is_monotonic_append_only_and_scoped_to_its_run(
    migrated_database: str,
) -> None:
    ids = _seed_project(migrated_database)
    with psycopg.connect(migrated_database, autocommit=True) as connection:
        run_id = _insert_run(connection, ids)

        with pytest.raises(psycopg.errors.CheckViolation, match="sequential from 0"):
            connection.execute(
                "INSERT INTO agent_step (run_id, tenant_id, project_id, step_index, kind, detail)"
                " VALUES (%s, %s, %s, 1, 'MODEL_CALL', '{}'::jsonb)",
                (run_id, ids["tenant"], ids["project"]),
            )

        connection.execute(
            "INSERT INTO agent_step (run_id, tenant_id, project_id, step_index, kind, detail)"
            " VALUES (%s, %s, %s, 0, 'MODEL_CALL', '{\"model\": \"fake-model-v1\"}'::jsonb)",
            (run_id, ids["tenant"], ids["project"]),
        )

        other_tenant = uuid.uuid4()
        with pytest.raises(psycopg.errors.CheckViolation, match="must match its agent_run"):
            connection.execute(
                "INSERT INTO agent_step (run_id, tenant_id, project_id, step_index, kind, detail)"
                " VALUES (%s, %s, %s, 1, 'TOOL_CALL', '{}'::jsonb)",
                (run_id, other_tenant, ids["project"]),
            )

        with pytest.raises(psycopg.errors.CheckViolation, match="append-only"):
            connection.execute(
                "UPDATE agent_step SET detail = '{}'::jsonb WHERE run_id = %s AND step_index = 0",
                (run_id,),
            )
        with pytest.raises(psycopg.errors.CheckViolation, match="append-only"):
            connection.execute("DELETE FROM agent_step WHERE run_id = %s", (run_id,))
