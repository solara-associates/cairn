import { api, ApiError } from "../api";
import { setHtml, showError } from "../dom";
import { Router } from "../router";
import { getSession } from "../state";

/** Renders ``proposal`` as a plain key/value listing. Design §8.2 asks
 * for a per-agent-type rendering (the assessment narrative's per-
 * disposition explanations, the design proposal's wave table, the
 * transformation proposal's diff hunks) -- not built here, documented
 * as the same judgement call R6-16's ``routes_agents.py`` already
 * names: wiring a run's completion to the three agents' own
 * application services (each with its own validated output shape) is
 * not built by this unit, R6-16 or R6-15. This renders whatever the
 * generic ``AgentLoopPort``/``AgentSpec`` pipeline actually validated
 * and persisted, honestly, rather than guessing at a richer shape that
 * is not there yet. */
function proposalHtml(proposal: Record<string, unknown>): string {
  const rows = Object.entries(proposal)
    .map(([key, value]) => `<li><strong>${key}</strong>: ${JSON.stringify(value)}</li>`)
    .join("");
  return `<ul data-slot="proposal-fields">${rows}</ul>`;
}

/** R6-17's proposal screen (design §8.2's ``agent-proposal.ts``). Every
 * screen states, above the content, that this is a model-drafted
 * proposal validated against the domain contract and approved by
 * nobody (design §8.2's own acceptance text, verbatim). Approve/Reject
 * link to the existing approval surface for the artefact this
 * proposal became, when one exists -- this screen never submits an
 * approval of its own. */
export async function renderAgentProposal(container: HTMLElement, router: Router): Promise<void> {
  const runId = getSession().agentRunId;
  if (!runId) {
    void router.go("agent-start");
    return;
  }

  setHtml(
    container,
    `
    <section>
      <h1>Agent proposal</h1>
      <p role="status"><strong>Model-drafted proposal.</strong> Validated against this agent's
        own domain contract. Not yet approved by anyone.</p>
      <div data-slot="proposal"><p>Loading...</p></div>
      <div data-slot="approval"></div>
      <p data-slot="error" role="alert" hidden></p>
    </section>
    `,
  );

  try {
    const result = await api.getAgentRunProposal(runId);
    const proposalSlot = container.querySelector<HTMLElement>("[data-slot='proposal']");
    if (proposalSlot) proposalSlot.innerHTML = proposalHtml(result.proposal);

    const approvalSlot = container.querySelector<HTMLElement>("[data-slot='approval']");
    if (approvalSlot) {
      approvalSlot.innerHTML = result.approval_endpoint
        ? `<p>Approve or reject: <code>${result.approval_endpoint}</code></p>`
        : `<p>No approval endpoint is wired for this agent yet -- nothing here can approve it.</p>`;
    }
  } catch (error) {
    showError(container, error instanceof ApiError ? error.message : "could not load the proposal");
  }
}
