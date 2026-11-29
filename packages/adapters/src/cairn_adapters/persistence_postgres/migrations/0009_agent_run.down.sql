DROP TRIGGER IF EXISTS agent_step_no_truncate ON agent_step;
DROP TRIGGER IF EXISTS agent_step_append_only ON agent_step;
DROP FUNCTION IF EXISTS agent_step_reject_mutation();
DROP TRIGGER IF EXISTS agent_step_monotonic ON agent_step;
DROP FUNCTION IF EXISTS agent_step_check_monotonic();
DROP TRIGGER IF EXISTS agent_step_run_scope ON agent_step;
DROP FUNCTION IF EXISTS agent_step_check_run_scope();
DROP TABLE IF EXISTS agent_step;

DROP TRIGGER IF EXISTS agent_run_seal_terminal ON agent_run;
DROP FUNCTION IF EXISTS agent_run_reject_mutation_after_terminal();
DROP TRIGGER IF EXISTS agent_run_transition ON agent_run;
DROP FUNCTION IF EXISTS agent_run_enforce_transition();
DROP TABLE IF EXISTS agent_run;
