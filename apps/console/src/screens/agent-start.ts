import { api, ApiError } from "../api";
import { onSubmit, setHtml, showError, formValue } from "../dom";
import { Router } from "../router";
import { getSession, setAgentRunId } from "../state";

/** The three launch agents (design §3.1-3.3, ADR-019 §1), named so the
 * console never has to ask a backend "which agents exist" -- the same
 * closed-list discipline ``AgentSpec.toolset`` already applies: a
 * console that could start an unregistered agent would just get a 404
 * from the start route, but naming the three here lets this screen
 * state, honestly and specifically, what each one reads and proposes
 * and that none of them can change anything. */
const AGENTS: { agent_id: string; name: string; reads: string; proposes: string }[] = [
  {
    agent_id: "assessment-explainer",
    name: "Assessment explainer",
    reads: "the stored disposition, cost and posture findings for this project",
    proposes: "a narrative explaining each disposition, marked model-drafted",
  },
  {
    agent_id: "design-proposer",
    name: "Design proposer",
    reads: "the pattern catalogue, mapping release and workload dispositions",
    proposes: "a candidate target-model and wave plan revision",
  },
  {
    agent_id: "modernize-proposer",
    name: "Modernize proposer",
    reads: "a transformation run's manifest and mapping resolutions",
    proposes: "explanations posted as comments on the existing review thread",
  },
];

function agentCard(agent: (typeof AGENTS)[number]): string {
  return `
    <li>
      <label>
        <input type="radio" name="agent_id" value="${agent.agent_id}" />
        <strong>${agent.name}</strong>
      </label>
      <p>Reads: ${agent.reads}</p>
      <p>Proposes: ${agent.proposes}</p>
      <p><em>It cannot change anything -- every proposal is reviewed and approved by a person before anything happens.</em></p>
    </li>
  `;
}

/** R6-17's start screen (design §8.2's ``agent-start.ts``): pick an
 * agent and start it, one button. Judgement call: the design also asks
 * this screen to "show the budget it will run under" -- there is no
 * route that returns an agent's registered budget before a run exists
 * (R6-16 added no such read), so the budget is shown on the next
 * screen (``agent-run.ts``, which the started run's own header
 * carries) instead of here. */
export async function renderAgentStart(container: HTMLElement, router: Router): Promise<void> {
  const projectId = getSession().projectId;
  if (!projectId) {
    void router.go("projects");
    return;
  }

  setHtml(
    container,
    `
    <section>
      <h1>Start an agent run</h1>
      <p>Project: ${projectId}</p>
      <form data-action="start-agent-run">
        <ul data-slot="agents">${AGENTS.map(agentCard).join("")}</ul>
        <button type="submit">Start</button>
      </form>
      <p data-slot="error" role="alert" hidden></p>
    </section>
    `,
  );

  onSubmit(container, "start-agent-run", async (_event, form) => {
    const agentId = formValue(form, "agent_id");
    if (!agentId) {
      showError(container, "Pick an agent to start.");
      return;
    }
    try {
      const idempotencyKey =
        typeof crypto !== "undefined" && "randomUUID" in crypto
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random()}`;
      const started = await api.startAgentRun(projectId, { agent_id: agentId }, idempotencyKey);
      setAgentRunId(started.run_id);
      void router.go("agent-run");
    } catch (error) {
      showError(container, error instanceof ApiError ? error.message : "could not start the agent run");
    }
  });
}
