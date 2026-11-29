import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Router } from "../../src/router";
import { renderAgentProposal } from "../../src/screens/agent-proposal";
import { resetSession, setAgentRunId, setToken } from "../../src/state";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("renderAgentProposal", () => {
  beforeEach(() => {
    resetSession();
    setToken("test-token");
  });
  afterEach(() => vi.restoreAllMocks());

  it("redirects to agent-start when no run is selected", () => {
    document.body.innerHTML = '<div id="app"></div>';
    const container = document.querySelector<HTMLElement>("#app")!;
    const router = new Router(container, "agent-proposal");
    router.register({ name: "agent-start", render: (c) => { c.textContent = "start screen"; } });

    renderAgentProposal(container, router);

    expect(container.textContent).toBe("start screen");
  });

  it("shows the model-drafted-and-unapproved banner above the proposal content", async () => {
    setAgentRunId("run-1");
    const fetchMock = vi.fn().mockResolvedValueOnce(
      jsonResponse({
        run_id: "run-1",
        agent_id: "demo-agent",
        proposal: { summary: "a proposal" },
        approval_endpoint: null,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    document.body.innerHTML = '<div id="app"></div>';
    const container = document.querySelector<HTMLElement>("#app")!;
    const router = new Router(container, "agent-proposal");

    await renderAgentProposal(container, router);

    const banner = container.querySelector("[role='status']")!;
    expect(banner.textContent).toContain("Model-drafted proposal");
    expect(banner.textContent).toContain("Not yet approved");
    expect(container.querySelector("[data-slot='proposal']")!.textContent).toContain("a proposal");
    expect(container.querySelector("[data-slot='approval']")!.textContent).toContain(
      "No approval endpoint",
    );
  });

  it("shows the approval endpoint when one is carried", async () => {
    setAgentRunId("run-1");
    const fetchMock = vi.fn().mockResolvedValueOnce(
      jsonResponse({
        run_id: "run-1",
        agent_id: "modernize-proposer",
        proposal: { summary: "a proposal" },
        approval_endpoint: "/v1/transformations/run-9/review-comments",
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    document.body.innerHTML = '<div id="app"></div>';
    const container = document.querySelector<HTMLElement>("#app")!;
    const router = new Router(container, "agent-proposal");

    await renderAgentProposal(container, router);

    expect(container.querySelector("[data-slot='approval']")!.textContent).toContain(
      "/v1/transformations/run-9/review-comments",
    );
  });
});
