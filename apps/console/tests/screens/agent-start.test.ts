import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Router } from "../../src/router";
import { renderAgentStart } from "../../src/screens/agent-start";
import { getSession, resetSession, setProjectId, setToken } from "../../src/state";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("renderAgentStart", () => {
  beforeEach(() => {
    resetSession();
    setToken("test-token");
    setProjectId("p-1");
  });
  afterEach(() => vi.restoreAllMocks());

  it("redirects to projects when no project is selected", () => {
    resetSession();
    setToken("test-token");
    document.body.innerHTML = '<div id="app"></div>';
    const container = document.querySelector<HTMLElement>("#app")!;
    const router = new Router(container, "agent-start");
    router.register({ name: "projects", render: (c) => { c.textContent = "projects screen"; } });

    renderAgentStart(container, router);

    expect(container.textContent).toBe("projects screen");
  });

  it("names all three agents and what each reads and proposes, with no agent able to change anything", () => {
    document.body.innerHTML = '<div id="app"></div>';
    const container = document.querySelector<HTMLElement>("#app")!;
    const router = new Router(container, "agent-start");

    renderAgentStart(container, router);

    const text = container.textContent ?? "";
    expect(text).toContain("Assessment explainer");
    expect(text).toContain("Design proposer");
    expect(text).toContain("Modernize proposer");
    expect(container.querySelectorAll("[data-slot='agents'] li")).toHaveLength(3);
    expect(text.toLowerCase()).toContain("cannot change anything");
  });

  it("starts the selected agent and advances to the run screen", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(jsonResponse({ run_id: "run-1", state: "PENDING" }));
    vi.stubGlobal("fetch", fetchMock);

    document.body.innerHTML = '<div id="app"></div>';
    const container = document.querySelector<HTMLElement>("#app")!;
    const router = new Router(container, "agent-start");
    router.register({ name: "agent-start", render: (c) => renderAgentStart(c, router) });
    router.register({ name: "agent-run", render: (c) => { c.textContent = "run screen"; } });

    renderAgentStart(container, router);
    container.querySelector<HTMLInputElement>("input[name='agent_id']")!.checked = true;
    container.querySelector("[data-action='start-agent-run']")!.dispatchEvent(
      new Event("submit", { bubbles: true, cancelable: true }),
    );

    await vi.waitFor(() => expect(container.textContent).toBe("run screen"));

    expect(getSession().agentRunId).toBe("run-1");
    const [, init] = fetchMock.mock.calls[0]!;
    expect((init.headers as Record<string, string>)["Idempotency-Key"]).toBeTruthy();
  });

  it("shows an error when no agent is picked", () => {
    document.body.innerHTML = '<div id="app"></div>';
    const container = document.querySelector<HTMLElement>("#app")!;
    const router = new Router(container, "agent-start");

    renderAgentStart(container, router);
    container.querySelector("[data-action='start-agent-run']")!.dispatchEvent(
      new Event("submit", { bubbles: true, cancelable: true }),
    );

    expect(container.querySelector("[data-slot='error']")!.textContent).toMatch(/pick an agent/i);
  });
});
