import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Router } from "../../src/router";
import { pollAgentRun, renderAgentRun } from "../../src/screens/agent-run";
import { AgentRunHeader, AgentStep } from "../../src/api";
import { getSession, resetSession, setAgentRunId, setToken } from "../../src/state";

function header(state: AgentRunHeader["state"], overrides: Partial<AgentRunHeader> = {}): AgentRunHeader {
  return {
    run_id: "run-1",
    agent_id: "demo-agent",
    agent_version: 1,
    actor: "user-1",
    state,
    terminal_reason: null,
    created_at: "2026-01-01T00:00:00Z",
    budget: {
      max_steps: 10,
      max_model_calls: 10,
      max_wall_clock_seconds: 300,
      max_total_tokens: 100_000,
      max_cost_micro_usd: 500_000,
    },
    consumption: { STEPS: 0, MODEL_CALLS: 0, TOTAL_TOKENS: 0, COST_MICRO_USD: 0 },
    ...overrides,
  };
}

function step(index: number): AgentStep {
  return { index, kind: "TOOL_CALL", detail: { tool_name: "estate.read_estate" } };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("pollAgentRun", () => {
  it("returns as soon as the run reaches a terminal state, collecting new steps", async () => {
    const getHeader = vi
      .fn<[], Promise<AgentRunHeader>>()
      .mockResolvedValueOnce(header("RUNNING"))
      .mockResolvedValueOnce(header("COMPLETED"));
    const getSteps = vi
      .fn<[number | undefined], Promise<{ steps: AgentStep[] }>>()
      .mockResolvedValueOnce({ steps: [step(0)] })
      .mockResolvedValueOnce({ steps: [step(1)] });

    const seenSteps: AgentStep[] = [];
    const result = await pollAgentRun(getHeader, getSteps, {
      intervalMs: 0,
      onSteps: (steps) => seenSteps.push(...steps),
    });

    expect(result.state).toBe("COMPLETED");
    expect(getSteps).toHaveBeenNthCalledWith(1, undefined);
    expect(getSteps).toHaveBeenNthCalledWith(2, 0);
    expect(seenSteps.map((s) => s.index)).toEqual([0, 1]);
  });

  it("raises after maxAttempts if the run never reaches a terminal state", async () => {
    const getHeader = vi.fn().mockResolvedValue(header("RUNNING"));
    const getSteps = vi.fn().mockResolvedValue({ steps: [] });

    await expect(
      pollAgentRun(getHeader, getSteps, { intervalMs: 0, maxAttempts: 3 }),
    ).rejects.toThrow(/did not reach a terminal state/);
    expect(getHeader).toHaveBeenCalledTimes(3);
  });
});

describe("renderAgentRun", () => {
  beforeEach(() => {
    resetSession();
    setToken("test-token");
  });
  afterEach(() => vi.restoreAllMocks());

  it("redirects to agent-start when no run is selected", async () => {
    document.body.innerHTML = '<div id="app"></div>';
    const container = document.querySelector<HTMLElement>("#app")!;
    const router = new Router(container, "agent-run");
    router.register({ name: "agent-start", render: (c) => { c.textContent = "start screen"; } });

    await renderAgentRun(container, router);

    expect(container.textContent).toBe("start screen");
  });

  it("shows the budget-exceeded run's state in plain words and offers no proposal button", async () => {
    setAgentRunId("run-1");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(header("BUDGET_EXCEEDED")))
      .mockResolvedValueOnce(jsonResponse({ run_id: "run-1", steps: [] }));
    vi.stubGlobal("fetch", fetchMock);

    document.body.innerHTML = '<div id="app"></div>';
    const container = document.querySelector<HTMLElement>("#app")!;
    const router = new Router(container, "agent-run");

    await renderAgentRun(container, router);

    expect(container.querySelector("[data-slot='header']")!.textContent).toContain(
      "ran out of budget",
    );
    expect(container.querySelector<HTMLButtonElement>("[data-action='view-proposal']")!.hidden).toBe(
      true,
    );
  });

  it("shows the view-proposal button once a run completes", async () => {
    setAgentRunId("run-1");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(header("COMPLETED")))
      .mockResolvedValueOnce(jsonResponse({ run_id: "run-1", steps: [step(0)] }));
    vi.stubGlobal("fetch", fetchMock);

    document.body.innerHTML = '<div id="app"></div>';
    const container = document.querySelector<HTMLElement>("#app")!;
    const router = new Router(container, "agent-run");

    await renderAgentRun(container, router);

    expect(container.querySelector<HTMLButtonElement>("[data-action='view-proposal']")!.hidden).toBe(
      false,
    );
    expect(container.querySelector<HTMLButtonElement>("[data-action='cancel-run']")!.hidden).toBe(
      true,
    );
    expect(getSession().agentRunId).toBe("run-1");
  });
});
