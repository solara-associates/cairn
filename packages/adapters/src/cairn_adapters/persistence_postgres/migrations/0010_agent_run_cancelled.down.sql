CREATE OR REPLACE FUNCTION agent_run_reject_mutation_after_terminal() RETURNS trigger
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

CREATE OR REPLACE FUNCTION agent_run_enforce_transition() RETURNS trigger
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

ALTER TABLE agent_run DROP CONSTRAINT agent_run_state_check;
ALTER TABLE agent_run ADD CONSTRAINT agent_run_state_check CHECK (state IN (
  'PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'BUDGET_EXCEEDED'
));
