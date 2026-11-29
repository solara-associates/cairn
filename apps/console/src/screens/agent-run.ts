import {
  api,
  AgentBudget,
  AgentBudgetConsumption,
  AgentRunHeader,
  AgentStep,
  ApiError,
} from "../api";
import { onClick, setHtml, showError } from "../dom";
import { Router } from "../router";
import { getSession } from "../state";

const TERMINAL_STATES = new Set(["COMPLETED", "FAILED", "BUDGET_EXCEEDED", "CANCELLED"]);

/** Plain-language names for each budget dimension -- never the bare
 * ``BudgetDimension`` enum value on screen (demo-readiness: a
 * BUDGET_EXCEEDED run should name what stopped it in words a
 * non-engineer reads, per design §8.2's own acceptance text). */
const CONSUMPTION_LABEL: Record<keyof AgentBudgetConsumption, string> = {
  STEPS: "Steps",
  MODEL_CALLS: "Model calls",
  TOTAL_TOKENS: "Tokens",
  COST_MICRO_USD: "Cost (micro-USD)",
};

const BUDGET_FIELD_BY_CONSUMPTION_KEY: Record<keyof AgentBudgetConsumption, keyof AgentBudget> = {
  STEPS: "max_steps",
  MODEL_CALLS: "max_model_calls",
  TOTAL_TOKENS: "max_total_tokens",
  COST_MICRO_USD: "max_cost_micro_usd",
};

const TERMINAL_REASON_LABEL: Record<string, string> = {
  COMPLETED: "Completed: the agent produced a validated proposal.",
  FAILED: "Failed: the agent did not produce a valid proposal.",
  BUDGET_EXCEEDED: "Stopped: it ran out of budget before finishing.",
  CANCELLED: "Cancelled.",
};

function budgetHtml(header: AgentRunHeader): string {
  const rows = (Object.keys(header.consumption) as (keyof AgentBudgetConsumption)[])
    .map((key) => {
      const limitField = BUDGET_FIELD_BY_CONSUMPTION_KEY[key];
      return `<li>${CONSUMPTION_LABEL[key]}: ${header.consumption[key]} / ${header.budget[limitField]}</li>`;
    })
    .join("");
  return `<ul data-slot="budget">${rows}</ul>`;
}

function stepRow(step: AgentStep): string {
  const toolName = typeof step.detail.tool_name === "string" ? step.detail.tool_name : null;
  const modelId = typeof step.detail.model === "string" ? step.detail.model : null;
  return `
    <tr data-step-index="${step.index}">
      <td>${step.index}</td>
      <td>${step.kind}</td>
      <td>${toolName ?? modelId ?? ""}</td>
    </tr>
  `;
}

function headerHtml(header: AgentRunHeader): string {
  const terminal = TERMINAL_STATES.has(header.state);
  return `
    <p>Agent: ${header.agent_id} (version ${header.agent_version})</p>
    <p>State: ${header.state}</p>
    ${terminal ? `<p>${TERMINAL_REASON_LABEL[header.state] ?? header.state}</p>` : ""}
    ${header.terminal_reason ? `<p>Reason: ${header.terminal_reason}</p>` : ""}
    ${budgetHtml(header)}
  `;
}

/** Polls a run's header and new steps until it reaches a terminal
 * state or ``maxAttempts`` is exhausted -- the same pure, directly
 * unit-testable shape ``run.ts``'s own ``pollRun`` already uses, so
 * this has no real timer or DOM dependency a test would need to fake
 * out past a bound. */
export async function pollAgentRun(
  getHeader: () => Promise<AgentRunHeader>,
  getSteps: (after?: number) => Promise<{ steps: AgentStep[] }>,
  options: {
    intervalMs?: number;
    maxAttempts?: number;
    onHeader?: (header: AgentRunHeader) => void;
    onSteps?: (steps: AgentStep[]) => void;
  } = {},
): Promise<AgentRunHeader> {
  const intervalMs = options.intervalMs ?? 500;
  const maxAttempts = options.maxAttempts ?? 120;
  let afterIndex: number | undefined;

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    const header = await getHeader();
    options.onHeader?.(header);
    const page = await getSteps(afterIndex);
    if (page.steps.length) {
      options.onSteps?.(page.steps);
      afterIndex = page.steps[page.steps.length - 1]!.index;
    }
    if (TERMINAL_STATES.has(header.state)) {
      return header;
    }
    if (attempt < maxAttempts) {
      await new Promise((resolve) => setTimeout(resolve, intervalMs));
    }
  }
  throw new Error(`agent run did not reach a terminal state after ${maxAttempts} polls`);
}

/** R6-17's run screen (design §8.2's ``agent-run.ts``): the step list,
 * polled on ``GET .../steps?after=``, plus the run header's budget
 * consumption and terminal state in plain words. */
export async function renderAgentRun(container: HTMLElement, router: Router): Promise<void> {
  const runId = getSession().agentRunId;
  if (!runId) {
    void router.go("agent-start");
    return;
  }

  setHtml(
    container,
    `
    <section>
      <h1>Agent run</h1>
      <div data-slot="header"><p>Loading...</p></div>
      <table data-slot="steps-table">
        <thead><tr><th>Index</th><th>Kind</th><th>Tool / model</th></tr></thead>
        <tbody data-slot="steps"></tbody>
      </table>
      <button type="button" data-action="cancel-run">Cancel</button>
      <button type="button" data-action="view-proposal" hidden>View proposal</button>
      <p data-slot="error" role="alert" hidden></p>
    </section>
    `,
  );

  const headerSlot = container.querySelector<HTMLElement>("[data-slot='header']");
  const stepsSlot = container.querySelector<HTMLElement>("[data-slot='steps']");
  const proposalButton = container.querySelector<HTMLButtonElement>("[data-action='view-proposal']");
  const cancelButton = container.querySelector<HTMLButtonElement>("[data-action='cancel-run']");

  onClick(container, "cancel-run", async () => {
    try {
      await api.cancelAgentRun(runId!);
    } catch (error) {
      showError(container, error instanceof ApiError ? error.message : "could not cancel the run");
    }
  });

  onClick(container, "view-proposal", () => {
    void router.go("agent-proposal");
  });

  try {
    const header = await pollAgentRun(
      () => api.getAgentRun(runId!),
      (after) => api.getAgentRunSteps(runId!, after),
      {
        onHeader: (update) => {
          if (headerSlot) headerSlot.innerHTML = headerHtml(update);
        },
        onSteps: (steps) => {
          if (stepsSlot) stepsSlot.insertAdjacentHTML("beforeend", steps.map(stepRow).join(""));
        },
      },
    );
    if (cancelButton) cancelButton.hidden = true;
    if (header.state === "COMPLETED" && proposalButton) proposalButton.hidden = false;
  } catch (error) {
    showError(container, error instanceof Error ? error.message : "could not load the run");
  }
}
