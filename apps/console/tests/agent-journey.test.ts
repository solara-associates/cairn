/**
 * R6-17: the full console journey for an agent run -- start -> watch
 * steps to completion -> view the proposal -- driven through the
 * router exactly the way ``tests/e2e/*.test.ts`` drive their own
 * journeys.
 *
 * Not spawned against the real backend, unlike those: ``cairn_api.
 * create_app()`` defaults ``agent_catalog`` to ``{}`` (R6-16's own
 * documented scope -- building a real ``AgentSpec`` catalog needs a
 * live ``PromptRegistry``/``McpRegistry``, which no composition root
 * wires yet). A real-backend journey would only ever prove a 404, not
 * a journey, so this mocks ``fetch`` across all three screens instead
 * -- an honest substitute, not a shortcut past the real thing, and
 * named here as the judgement call it is.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Router } from "../src/router";
import { renderAgentStart } from "../src/screens/agent-start";
import { renderAgentRun } from "../src/screens/agent-run";
import { renderAgentProposal } from "../src/screens/agent-proposal";
import { resetSession, setProjectId, setToken } from "../src/state";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

async function waitFor(predicate: () => boolean, timeoutMs = 5_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      if (predicate()) return;
    } catch {
      // not ready yet
    }
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error("condition not met before timeout");
}

describe("the full agent-start -> agent-run -> agent-proposal journey", () => {
  beforeEach(() => {
    resetSession();
    setToken("test-token");
    setProjectId("p-1");
  });
  afterEach(() => vi.restoreAllMocks());

  it("starts an agent, watches it to completion, and views the validated proposal", async () => {
    const header = {
      run_id: "run-1",
      agent_id: "assessment-explainer",
      agent_version: 1,
      actor: "user-1",
      state: "COMPLETED",
      terminal_reason: null,
      created_at: "2026-01-01T00:00:00Z",
      budget: {
        max_steps: 10,
        max_model_calls: 10,
        max_wall_clock_seconds: 300,
        max_total_tokens: 100_000,
        max_cost_micro_usd: 500_000,
      },
      consumption: { STEPS: 1, MODEL_CALLS: 1, TOTAL_TOKENS: 50, COST_MICRO_USD: 100 },
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ run_id: "run-1", state: "PENDING" })) // start
      .mockResolvedValueOnce(jsonResponse(header)) // get header
      .mockResolvedValueOnce(
        jsonResponse({
          run_id: "run-1",
          steps: [{ index: 0, kind: "MODEL_CALL", detail: { model: "fake-model-v1" } }],
        }),
      ) // get steps
      .mockResolvedValueOnce(
        jsonResponse({
          run_id: "run-1",
          agent_id: "assessment-explainer",
          proposal: { summary: "every disposition explained" },
          approval_endpoint: null,
        }),
      ); // get proposal
    vi.stubGlobal("fetch", fetchMock);

    const container = document.createElement("div");
    document.body.innerHTML = "";
    document.body.appendChild(container);
    const router = new Router(container, "agent-start");
    router.register({ name: "agent-start", render: (c) => renderAgentStart(c, router) });
    router.register({ name: "agent-run", render: (c) => renderAgentRun(c, router) });
    router.register({ name: "agent-proposal", render: (c) => renderAgentProposal(c, router) });

    await router.go("agent-start");
    container.querySelector<HTMLInputElement>("input[name='agent_id']")!.checked = true;
    container.querySelector("[data-action='start-agent-run']")!.dispatchEvent(
      new Event("submit", { bubbles: true, cancelable: true }),
    );

    await waitFor(() => !!document.querySelector("[data-action='view-proposal']"));
    expect(
      document.querySelector<HTMLButtonElement>("[data-action='view-proposal']")!.hidden,
    ).toBe(false);
    expect(document.querySelector("[data-slot='header']")!.textContent).toContain("COMPLETED");

    document.querySelector<HTMLElement>("[data-action='view-proposal']")!.click();

    await waitFor(() =>
      (document.querySelector("[data-slot='proposal']")!.textContent ?? "").includes(
        "every disposition explained",
      ),
    );
    expect(document.querySelector("[role='status']")!.textContent).toContain("Model-drafted");
  });
});
