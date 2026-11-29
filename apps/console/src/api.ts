import { loadConfig } from "./config";
import { refreshAccessToken } from "./oidc";
import { getSession } from "./state";

let apiBase = "";

/** Override the API's origin -- used by the end-to-end test, which spawns
 * a real backend on an ephemeral port; the browser build leaves this at
 * "" and relies on same-origin/reverse-proxy routing instead. */
export function setApiBase(base: string): void {
  apiBase = base;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly detail: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// Refresh a little ahead of actual expiry so a request doesn't race the
// token dying mid-flight.
const REFRESH_SKEW_MS = 30_000;

async function ensureFreshToken(): Promise<void> {
  const session = getSession();
  if (
    !session.token ||
    !session.refreshToken ||
    !session.expiresAt ||
    Date.now() < session.expiresAt - REFRESH_SKEW_MS
  ) {
    return;
  }
  const config = await loadConfig();
  await refreshAccessToken(config.oidc, session.refreshToken);
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  extraHeaders?: Record<string, string>,
): Promise<T> {
  await ensureFreshToken();
  const headers: Record<string, string> = { Accept: "application/json", ...extraHeaders };
  const token = getSession().token;
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  const response = await fetch(`${apiBase}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (!response.ok) {
    let detail: unknown;
    try {
      detail = await response.json();
    } catch {
      detail = await response.text();
    }
    const message =
      (typeof detail === "object" && detail !== null && "title" in detail
        ? String((detail as { title?: unknown }).title)
        : null) ?? `${method} ${path} failed with ${response.status}`;
    throw new ApiError(message, response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export type Project = {
  project_id: string;
  tenant_id: string;
  name: string;
  customer_name: string | null;
  created_at: string;
  updated_at: string;
};

export type Connection = {
  connection_id: string;
  tenant_id: string;
  project_id: string;
  provider: string;
  account_id: string;
  scope: string;
  status: string;
  created_at: string;
  last_validated_at: string | null;
  revoked_at: string | null;
};

export type AssessmentRunFile = { source_format: string; content: string };

export type AssessmentRunSummary = {
  run_id: string;
  state: string;
  coverage: number;
  completed_stages: string[];
  pending_stages: string[];
  failures: { stage: string; error: string }[];
};

export type AssessmentRunResults = {
  run_id: string;
  coverage: AssessmentRunSummary;
  resources: unknown[] | null;
  workloads: Workload[] | null;
  dependencies: unknown[] | null;
  posture_assessment: unknown | null;
  cost_baseline: CostBaseline | null;
  tco_result: TcoResult | null;
  disposition_decisions: DispositionDecision[] | null;
};

export type Workload = {
  workload_id: string;
  name: string;
  environment: string;
  disposition: string | null;
};

export type CostBaseline = {
  currency: string;
  total_amount_minor: number;
  attributable_amount_minor: number;
  unallocated_amount_minor: number;
};

export type TcoResult = {
  scenario_id: string;
  currency: string;
  projected_total_minor: number;
  price_list_version: string;
};

export type DispositionDecision = {
  decision_id: string;
  workload_id: string;
  disposition: string;
  rationale: string;
  confidence: number;
  status: string;
  decided_by: string | null;
  decided_at: string | null;
};

export type AssessmentReport = {
  run_id: string;
  run_coverage: { state: string; coverage: number };
  rendered_text: string;
  evidence_package_hash: string | null;
};

export type EvidencePackageResponse = {
  envelope: {
    package_id: string;
    payload_hash: string;
    previous_hash: string | null;
    signature: { key_id: string; algorithm: string; value: string };
  };
  report: AssessmentReport;
};

// --- R2-09: design console (pattern select -> parameterize -> generate ->
// regenerate -> inspect caveats -> export) ---

export type PatternParameter = {
  name: string;
  type: "string" | "integer" | "boolean" | "enum" | "string_list";
  description: string;
  required: boolean;
  default: unknown;
  allowed_values: string[] | null;
};

export type Pattern = {
  id: string;
  name: string;
  category: string;
  description: string;
  parameters: PatternParameter[];
};

export type ResourceInput = {
  resource_id: string;
  provider: string;
  service: string;
  account_id?: string;
  region?: string;
  resource_type?: string;
  native_id?: string | null;
  name?: string | null;
};

export type WorkloadInput = {
  workload_id: string;
  name: string;
  environment?: string;
  resource_ids: string[];
};

export type DecisionInput = {
  workload_id: string;
  disposition: string;
  rationale?: string;
  confidence?: number;
};

export type CreateDesignRequest = {
  pattern_id: string;
  target_provider: string;
  parameters: Record<string, unknown>;
  resources: ResourceInput[];
  workloads: WorkloadInput[];
  decisions: DecisionInput[];
};

/** A target-model resource's resolution outcome, visibly distinguished:
 * ``marker`` is always exactly one of ``EXACT``/``APPROXIMATE``/
 * ``UNAVAILABLE``/``UNRESOLVED`` (704's own distinct-marker rule) --
 * never collapsed into a single generic "not exact" state. */
export type ResourceMarker = "EXACT" | "APPROXIMATE" | "UNAVAILABLE" | "UNRESOLVED";

export type ResourceResolution = {
  shape_id: string;
  source_provider: string;
  source_service: string;
  target_provider: string;
  target_service: string | null;
  marker: ResourceMarker;
  detail: string | null;
};

export type DesignSummary = {
  design_id: string;
  plan_id: string;
  revision_number: number;
  content_hash: string;
  pattern_id: string;
  target_provider: string;
  parameters: Record<string, unknown>;
  resources: ResourceResolution[];
  wave_count: number;
  blocked_workload_ids: string[];
};

export type DesignRevisionSummary = {
  revision_id: string;
  revision_number: number;
  content_hash: string;
  created_at: string;
  parameters: Record<string, unknown>;
};

export type VersionStamp = {
  pattern_catalogue_version: string;
  mapping_release_version: string;
  target_provider: string;
};

export type DesignExportBundle = {
  tenant_id: string;
  project_id: string;
  design_id: string;
  design: {
    design_id: string;
    revision_id: string;
    revision_number: number;
    content_hash: string;
    pattern_id: string;
    parameters: [string, unknown][];
    versions: VersionStamp;
  };
  diagram: {
    artefact_id: string;
    revision_number: number;
    content_hash: string;
    shape_count: number;
    unresolved_shape_ids: string[];
    versions: VersionStamp;
  };
  plan: {
    plan_id: string;
    revision_number: number;
    content_hash: string;
    wave_count: number;
    workload_count: number;
    blocked_workload_ids: string[];
    versions: VersionStamp;
  };
  iac: {
    artefact_id: string;
    revision_number: number;
    content_hash: string;
    gap_resource_ids: string[];
    versions: VersionStamp;
  };
  version_stamps_consistent: boolean;
};

export type DiagramResponse = {
  artefact_id: string;
  kind: string;
  revision_number: number;
  content_hash: string;
  rendered_content: string;
  shapes: ResourceResolution[];
};

export type IacResourcePlan = {
  resource_id: string;
  source_provider: string;
  source_service: string;
  target_provider: string;
  target_service: string | null;
  status: "PLANNED" | "GAP";
  approximate: boolean;
  detail: string | null;
};

export type IacPreview = {
  artefact_id: string;
  revision_number: number;
  content_hash: string;
  disclaimer: string;
  rendered_content: string;
  gap_resource_ids: string[];
  resources: IacResourcePlan[];
};

export type PlanRevision = {
  plan_id: string;
  revision_id: string;
  revision_number: number;
  content_hash: string;
  wave_count: number;
  waves: {
    wave_number: number;
    workloads: {
      workload_id: string;
      disposition: string | null;
      constraints: { kind: string; detail: string }[];
    }[];
  }[];
  blocked_workload_ids: string[];
};

// --- R3-07: diff review and validation console (trigger transformation
// -> inspect diff/manifest -> run validation -> leave a review comment)
// ---

export type RepositoryRef =
  | { kind: "GIT"; url: string; ref: string }
  | { kind: "UPLOAD"; archive_id: string };

/** A manifest entry's own outcome -- visibly distinguished, never
 * collapsed into a single generic "changed"/"not changed" state (same
 * discipline R2-09's `ResourceMarker` already uses for its own four
 * distinct markers). */
export type ManifestOutcome = "APPLIED" | "SKIPPED" | "UNSUPPORTED";

export type ManifestEdit = {
  start_byte: number;
  end_byte: number;
  start_line: number;
  end_line: number;
  replacement: string;
};

export type ManifestEntry = {
  rule_id: string;
  outcome: ManifestOutcome;
  reason: string | null;
  edits: ManifestEdit[];
  detector_version: string;
  pattern_version: string;
  patcher_version: string;
  mapping_release_version: string | null;
};

export type ValidationResult = {
  check_id: string;
  passed: boolean;
  reason: string | null;
};

export type ValidationSummary = {
  run_id: string;
  approved: boolean;
  results: ValidationResult[];
};

export type ReviewDecision = "COMMENT" | "REQUEST_CHANGES" | "APPROVE";

export type ReviewComment = {
  reviewer_actor_id: string;
  decision: ReviewDecision;
  body: string;
  created_at: string;
};

export type ReviewThread = {
  run_id: string;
  blocked: boolean;
  reviewed: boolean;
  comments: ReviewComment[];
};

export type TransformationRunSummary = {
  run_id: string;
  project_id: string;
  run_number: number;
  source_file_ids: string[];
  applied_count: number;
  skipped_count: number;
  unsupported_count: number;
  created_by: string;
  created_at: string;
  validation: ValidationSummary | null;
  review: ReviewThread | null;
};

export type FileDiff = {
  source_file_id: string;
  changed: boolean;
  unified_diff: string;
  original_content: string;
  rendered_content: string;
  applied_count: number;
  skipped_count: number;
  unsupported_count: number;
  entries: ManifestEntry[];
};

export type TransformationDiff = {
  run_id: string;
  source_file_ids: string[];
  applied_count: number;
  skipped_count: number;
  unsupported_count: number;
  files: FileDiff[];
};

export type TransformationEvidencePackageResponse = {
  envelope: {
    package_id: string;
    payload_hash: string;
    previous_hash: string | null;
    outcome: string;
    outputs: { kind: string; ref: string; hash: string }[];
    signature: { key_id: string; algorithm: string; value: string };
  };
  report: TransformationRunSummary;
};

// --- 792/R4-05: approval and execution console (propose a design's
// Terraform plan revision for approval -> inspect the exact revision,
// diff, mutation class, recovery plan and evidence -> approve/comment/
// request changes). "No cloud" -- orchestrated server-side against
// 787's fake provider adapter only. ---

export type MutationClass =
  | "READ_ONLY"
  | "INTERNAL_MUTATION"
  | "REVERSIBLE_EXTERNAL_MUTATION"
  | "COMPENSATABLE_EXTERNAL_MUTATION"
  | "IRREVERSIBLE_EXTERNAL_MUTATION";

export type RecoveryStrategy = "ROLLBACK" | "COMPENSATE" | "ACCEPT_IRREVERSIBLE";

export type RiskTier = "TIER_1" | "TIER_2" | "TIER_3";

/** Mirrors ``IaCResourceStatus``/``ManifestOutcome``'s own discipline --
 * a plan diff entry's action is always one of these two distinct
 * markers, never a bare "changed". */
export type PlanDiffAction = "CREATE" | "GAP";

export type PlanDiffEntry = {
  resource_id: string;
  action: PlanDiffAction;
  source_provider: string;
  source_service: string;
  target_provider: string;
  target_service: string | null;
  approximate: boolean;
  detail: string | null;
};

export type PlanRevisionView = {
  revision_id: string;
  tenant_id: string;
  project_id: string;
  design_id: string;
  revision_number: number;
  content_hash: string;
  mutation_class: MutationClass;
  created_by: string;
  created_at: string;
  diff: PlanDiffEntry[];
  resource_list: string[];
  reversible: boolean;
  provider_preview: Record<string, unknown>;
};

/** ADR-010's recovery plan -- a rollback or compensation contract, named
 * by spec §2.4 as one of the four things the approver must see before
 * approving. */
export type RecoveryPlan = {
  strategy: RecoveryStrategy;
  plan_ref: string;
  preconditions: string;
  authority: string;
  evidence: string;
  failure_handling: string;
};

/** Reuses ``ReviewComment``/``ReviewDecision`` (R3-07) directly -- see
 * ``PlanApprovalThread``'s own ``revision_id`` for the one field that
 * had to change (a Terraform plan revision, not a transformation run). */
export type PlanApprovalThread = {
  revision_id: string;
  blocked: boolean;
  reviewed: boolean;
  comments: ReviewComment[];
};

export type PlanApprovalView = {
  revision: PlanRevisionView;
  risk_tier: RiskTier | null;
  recovery_plan: RecoveryPlan | null;
  evidence_to_capture: string;
  approval: PlanApprovalThread;
};

// --- R6-17: agent console (design §8.2) ---

/** The five ``RunBudget`` dimensions, by their domain field names. */
export type AgentBudget = {
  max_steps: number;
  max_model_calls: number;
  max_wall_clock_seconds: number;
  max_total_tokens: number;
  max_cost_micro_usd: number;
};

/** Consumption keyed by ``BudgetDimension``'s own value names -- not
 * the ``RunBudget`` field names, since this is what was actually
 * spent, not a limit. */
export type AgentBudgetConsumption = {
  STEPS: number;
  MODEL_CALLS: number;
  TOTAL_TOKENS: number;
  COST_MICRO_USD: number;
};

export type AgentRunState = "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | "BUDGET_EXCEEDED" | "CANCELLED";

export type StartAgentRunResponse = {
  run_id: string;
  state: AgentRunState;
};

export type AgentRunHeader = {
  run_id: string;
  agent_id: string;
  agent_version: number;
  actor: string;
  state: AgentRunState;
  terminal_reason: string | null;
  created_at: string;
  budget: AgentBudget;
  consumption: AgentBudgetConsumption;
};

export type AgentStepKind = "MODEL_CALL" | "TOOL_CALL";

export type AgentStep = {
  index: number;
  kind: AgentStepKind;
  detail: Record<string, unknown>;
};

export type AgentRunSteps = {
  run_id: string;
  steps: AgentStep[];
};

export type AgentRunProposal = {
  run_id: string;
  agent_id: string;
  proposal: Record<string, unknown>;
  approval_endpoint: string | null;
};

export const api = {
  createProject(input: { name: string; customer_name?: string }): Promise<Project> {
    return request("POST", "/v1/projects", input);
  },
  listProjects(): Promise<Project[]> {
    return request("GET", "/v1/projects");
  },
  createConnection(
    projectId: string,
    input: { provider: string; account_id: string; secret: string },
  ): Promise<Connection> {
    return request("POST", `/v1/projects/${projectId}/connections`, input);
  },
  validateConnection(projectId: string, connectionId: string): Promise<Connection> {
    return request(
      "POST",
      `/v1/projects/${projectId}/connections/${connectionId}/validate`,
    );
  },
  queueAssessmentRun(
    projectId: string,
    files: AssessmentRunFile[],
  ): Promise<AssessmentRunSummary> {
    return request("POST", `/v1/projects/${projectId}/assessment-runs`, { files });
  },
  getAssessmentRun(projectId: string, runId: string): Promise<AssessmentRunSummary> {
    return request("GET", `/v1/projects/${projectId}/assessment-runs/${runId}`);
  },
  getAssessmentRunResults(projectId: string, runId: string): Promise<AssessmentRunResults> {
    return request("GET", `/v1/projects/${projectId}/assessment-runs/${runId}/results`);
  },
  getAssessmentReport(projectId: string, runId: string): Promise<AssessmentReport> {
    return request("GET", `/v1/projects/${projectId}/assessment-runs/${runId}/report`);
  },
  acceptDecision(
    projectId: string,
    runId: string,
    decisionId: string,
  ): Promise<DispositionDecision> {
    return request(
      "POST",
      `/v1/projects/${projectId}/assessment-runs/${runId}/decisions/${decisionId}/accept`,
    );
  },
  rejectDecision(
    projectId: string,
    runId: string,
    decisionId: string,
    reason: string,
  ): Promise<DispositionDecision> {
    return request(
      "POST",
      `/v1/projects/${projectId}/assessment-runs/${runId}/decisions/${decisionId}/reject`,
      { reason },
    );
  },
  amendDecision(
    projectId: string,
    runId: string,
    decisionId: string,
    input: { disposition: string; rationale: string; confidence: number },
  ): Promise<DispositionDecision> {
    return request(
      "POST",
      `/v1/projects/${projectId}/assessment-runs/${runId}/decisions/${decisionId}/amend`,
      input,
    );
  },
  buildEvidencePackage(projectId: string, runId: string): Promise<EvidencePackageResponse> {
    return request(
      "POST",
      `/v1/projects/${projectId}/assessment-runs/${runId}/evidence-package`,
    );
  },
  listPatterns(): Promise<Pattern[]> {
    return request("GET", "/v1/patterns");
  },
  createDesign(projectId: string, input: CreateDesignRequest): Promise<DesignSummary> {
    return request("POST", `/v1/projects/${projectId}/designs`, input);
  },
  regenerateDesign(
    designId: string,
    parameters: Record<string, unknown>,
  ): Promise<DesignSummary> {
    return request("POST", `/v1/designs/${designId}/regenerate`, { parameters });
  },
  listDesignRevisions(designId: string): Promise<DesignRevisionSummary[]> {
    return request("GET", `/v1/designs/${designId}/revisions`);
  },
  getDesignRevision(designId: string, revisionNumber: number): Promise<DesignExportBundle> {
    return request("GET", `/v1/designs/${designId}/revisions/${revisionNumber}`);
  },
  getDesign(designId: string): Promise<DesignExportBundle> {
    return request("GET", `/v1/designs/${designId}`);
  },
  getDesignDiagram(designId: string): Promise<DiagramResponse> {
    return request("GET", `/v1/designs/${designId}/diagram`);
  },
  getDesignIac(designId: string): Promise<IacPreview> {
    return request("GET", `/v1/designs/${designId}/iac`);
  },
  getPlanRevision(planId: string, revisionNumber: number): Promise<PlanRevision> {
    return request("GET", `/v1/plans/${planId}/revisions/${revisionNumber}`);
  },
  createTransformation(
    projectId: string,
    repositoryRef: RepositoryRef,
  ): Promise<TransformationRunSummary> {
    return request("POST", `/v1/projects/${projectId}/transformations`, {
      repository_ref: repositoryRef,
    });
  },
  getTransformation(runId: string): Promise<TransformationRunSummary> {
    return request("GET", `/v1/transformations/${runId}`);
  },
  getTransformationDiff(runId: string): Promise<TransformationDiff> {
    return request("GET", `/v1/transformations/${runId}/diff`);
  },
  validateTransformation(runId: string): Promise<ValidationSummary> {
    return request("POST", `/v1/transformations/${runId}:validate`);
  },
  buildTransformationEvidencePackage(
    runId: string,
  ): Promise<TransformationEvidencePackageResponse> {
    return request("POST", `/v1/transformations/${runId}/evidence-package`);
  },
  listReviewComments(runId: string): Promise<ReviewThread> {
    return request("GET", `/v1/transformations/${runId}/review-comments`);
  },
  createReviewComment(
    runId: string,
    input: { decision: ReviewDecision; body: string },
  ): Promise<ReviewThread> {
    return request("POST", `/v1/transformations/${runId}/review-comments`, input);
  },
  createPlanApproval(
    designId: string,
    input: { mutation_class: MutationClass; compensation?: RecoveryPlan },
  ): Promise<PlanApprovalView> {
    return request("POST", `/v1/designs/${designId}/approval`, input);
  },
  getPlanApproval(revisionId: string): Promise<PlanApprovalView> {
    return request("GET", `/v1/plans/${revisionId}/approval`);
  },
  createApprovalDecision(
    revisionId: string,
    input: { decision: ReviewDecision; body: string },
  ): Promise<PlanApprovalThread> {
    return request("POST", `/v1/plans/${revisionId}/approval-comments`, input);
  },
  listApprovalDecisions(revisionId: string): Promise<PlanApprovalThread> {
    return request("GET", `/v1/plans/${revisionId}/approval-comments`);
  },
  startAgentRun(
    projectId: string,
    input: { agent_id: string; inputs?: Record<string, unknown>; budget_override?: Partial<AgentBudget> },
    idempotencyKey: string,
  ): Promise<StartAgentRunResponse> {
    return request("POST", `/v1/projects/${projectId}/agent-runs`, input, {
      "Idempotency-Key": idempotencyKey,
    });
  },
  getAgentRun(runId: string): Promise<AgentRunHeader> {
    return request("GET", `/v1/agent-runs/${runId}`);
  },
  getAgentRunSteps(runId: string, after?: number): Promise<AgentRunSteps> {
    const suffix = after === undefined ? "" : `?after=${after}`;
    return request("GET", `/v1/agent-runs/${runId}/steps${suffix}`);
  },
  getAgentRunProposal(runId: string): Promise<AgentRunProposal> {
    return request("GET", `/v1/agent-runs/${runId}/proposal`);
  },
  cancelAgentRun(runId: string): Promise<AgentRunHeader & { evidence_payload_hash: string }> {
    return request("POST", `/v1/agent-runs/${runId}:cancel`);
  },
};
