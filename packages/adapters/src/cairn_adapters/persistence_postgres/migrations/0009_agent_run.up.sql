-- R6-15: persisting one agent run and its append-only steps (ADR-019
-- §1, §5). ``agent_run`` mirrors ``cairn_kits.loop.contract.AgentRun``'s
-- state machine and its proposal/state biconditional; ``agent_step``
-- mirrors ``AgentStep``, one row per step, never mutated once written --
-- the same append-only discipline migration 0003's ``ledger_entry`` and
-- migration 0005's ``subject_revision`` already apply, for the same
-- reason: a step, once recorded, is a fact about what the run actually
-- did.
--
-- Classified PROJECT-scoped (``cairn_kernel.tenancy.classification``):
-- ADR-019 §1 says a run is "scoped to one tenant and one project".
--
-- The ``proposal``/``proposal_schema`` columns and the biconditional CHECK
-- below are the shape proposed in ``~/solara/reports/s916/REPORT-s916.md``
-- ("Wave 5: the migration now needs a proposal column"), carried over
-- unchanged: ``content_hash`` is ``AgentRun.content_hash``, which already
-- covers the proposal and the step list in one projection, so the tamper
-- check this migration's own test performs is a column comparison, not a
-- recomputation from a reassembled run.
CREATE TABLE agent_run (
  run_id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id         uuid NOT NULL,
  project_id        uuid NOT NULL,
  agent_id          text NOT NULL,
  agent_version     integer NOT NULL CHECK (agent_version >= 1),
  actor             text NOT NULL,
  correlation_id    text NOT NULL,
  state             text NOT NULL CHECK (state IN (
                        'PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'BUDGET_EXCEEDED'
                      )),
  terminal_reason   text,
  proposal          jsonb,
  proposal_schema   text,
  content_hash      text NOT NULL CHECK (length(content_hash) > 0),
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (tenant_id, project_id) REFERENCES project(tenant_id, project_id),
  UNIQUE (tenant_id, project_id, run_id),
  -- Mirrors AgentRun.__post_init__'s own biconditional: COMPLETED iff a
  -- validated proposal is attached. The database cannot hold a row the
  -- domain type would refuse to construct.
  CONSTRAINT agent_run_proposal_matches_state CHECK (
    (state = 'COMPLETED' AND proposal IS NOT NULL AND proposal_schema IS NOT NULL)
    OR (state <> 'COMPLETED' AND proposal IS NULL AND proposal_schema IS NULL)
  )
);

-- Mirrors cairn_kits.loop.contract.ALLOWED_AGENT_RUN_TRANSITIONS at the
-- database too, the same "neither side can silently drift" discipline
-- migration 0005's approval_enforce_transition already applies.
CREATE FUNCTION agent_run_enforce_transition() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  allowed text[];
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.state <> 'PENDING' THEN
      RAISE EXCEPTION 'a new agent_run must start PENDING, got %', NEW.state
        USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
  END IF;

  IF NEW.state = OLD.state THEN
    RAISE EXCEPTION 'agent_run % is already %', OLD.run_id, OLD.state
      USING ERRCODE = '23514';
  END IF;

  allowed := CASE OLD.state
    WHEN 'PENDING' THEN ARRAY['RUNNING']
    WHEN 'RUNNING' THEN ARRAY['COMPLETED', 'FAILED', 'BUDGET_EXCEEDED']
    ELSE ARRAY[]::text[]
  END;

  IF NOT (NEW.state = ANY(allowed)) THEN
    RAISE EXCEPTION 'agent_run cannot move from % to %', OLD.state, NEW.state
      USING ERRCODE = '23514';
  END IF;

  RETURN NEW;
END;
$$;

CREATE TRIGGER agent_run_transition
  BEFORE INSERT OR UPDATE ON agent_run
  FOR EACH ROW EXECUTE FUNCTION agent_run_enforce_transition();

-- A terminal run is sealed: once it reaches COMPLETED, FAILED or
-- BUDGET_EXCEEDED, no further UPDATE or DELETE is possible at all -- not
-- even one that would leave state unchanged. A run never un-terminates.
CREATE FUNCTION agent_run_reject_mutation_after_terminal() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.state IN ('COMPLETED', 'FAILED', 'BUDGET_EXCEEDED') THEN
      RAISE EXCEPTION 'agent_run % is terminal (%) and cannot be deleted', OLD.run_id, OLD.state
        USING ERRCODE = '23514';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.state IN ('COMPLETED', 'FAILED', 'BUDGET_EXCEEDED') THEN
    RAISE EXCEPTION 'agent_run % is terminal (%) and cannot be modified', OLD.run_id, OLD.state
      USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER agent_run_seal_terminal
  BEFORE UPDATE OR DELETE ON agent_run
  FOR EACH ROW EXECUTE FUNCTION agent_run_reject_mutation_after_terminal();

ALTER TABLE agent_run ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_run FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON agent_run
  USING (tenant_id = cairn_current_tenant())
  WITH CHECK (tenant_id = cairn_current_tenant());
CREATE POLICY project_isolation ON agent_run
  AS RESTRICTIVE
  USING (project_id = cairn_current_project())
  WITH CHECK (project_id = cairn_current_project());

-- One row per AgentStep. tenant_id/project_id are denormalized onto the
-- step (rather than resolved through a join to agent_run) the same way
-- migration 0008's transformation_run carries its own tenant_id/project_id
-- directly -- RLS needs the column on the row it is actually filtering.
CREATE TABLE agent_step (
  step_id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id            uuid NOT NULL REFERENCES agent_run(run_id),
  tenant_id         uuid NOT NULL,
  project_id        uuid NOT NULL,
  step_index        integer NOT NULL CHECK (step_index >= 0),
  kind              text NOT NULL CHECK (kind IN ('MODEL_CALL', 'TOOL_CALL')),
  detail            jsonb NOT NULL,
  created_at        timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (tenant_id, project_id) REFERENCES project(tenant_id, project_id),
  UNIQUE (run_id, step_index)
);

-- A step's own tenant/project must be the run's -- catches a bug in the
-- writer loudly rather than letting one run's step land scoped to another
-- tenant purely because the caller mis-set these denormalized columns.
CREATE FUNCTION agent_step_check_run_scope() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  run_tenant uuid;
  run_project uuid;
BEGIN
  SELECT tenant_id, project_id INTO run_tenant, run_project
    FROM agent_run WHERE run_id = NEW.run_id;
  IF run_tenant IS NULL THEN
    RAISE EXCEPTION 'agent_step references unknown agent_run %', NEW.run_id
      USING ERRCODE = '23514';
  END IF;
  IF NEW.tenant_id <> run_tenant OR NEW.project_id <> run_project THEN
    RAISE EXCEPTION 'agent_step tenant/project must match its agent_run'
      USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER agent_step_run_scope
  BEFORE INSERT ON agent_step
  FOR EACH ROW EXECUTE FUNCTION agent_step_check_run_scope();

-- Append-only, monotonic per run -- the same shape migration 0005's
-- subject_revision_check_monotonic already applies, 0-based here because
-- AgentStep.index is 0-based (AgentRun.with_step requires step.index ==
-- len(self.steps)).
CREATE FUNCTION agent_step_check_monotonic() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  expected integer;
BEGIN
  SELECT count(*) INTO expected FROM agent_step WHERE run_id = NEW.run_id;
  IF NEW.step_index <> expected THEN
    RAISE EXCEPTION
      'agent_step.step_index must be sequential from 0 (expected %, got %)',
      expected, NEW.step_index
      USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER agent_step_monotonic
  BEFORE INSERT ON agent_step
  FOR EACH ROW EXECUTE FUNCTION agent_step_check_monotonic();

CREATE FUNCTION agent_step_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'agent_step is append-only' USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER agent_step_append_only
  BEFORE UPDATE OR DELETE ON agent_step
  FOR EACH ROW EXECUTE FUNCTION agent_step_reject_mutation();

CREATE TRIGGER agent_step_no_truncate
  BEFORE TRUNCATE ON agent_step
  FOR EACH STATEMENT EXECUTE FUNCTION agent_step_reject_mutation();

ALTER TABLE agent_step ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_step FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON agent_step
  USING (tenant_id = cairn_current_tenant())
  WITH CHECK (tenant_id = cairn_current_tenant());
CREATE POLICY project_isolation ON agent_step
  AS RESTRICTIVE
  USING (project_id = cairn_current_project())
  WITH CHECK (project_id = cairn_current_project());
