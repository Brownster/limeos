import type {
  ErrorEnvelope,
  Login,
  SessionView,
  Overview,
  ResourcePage,
  ResourceKind,
  MetricHistory,
  HistoryRange,
  PlannedRestart,
  PlanApproval,
  RestartJob,
  JobProgress,
  ContainerAction,
  ContainerLogs,
  PlannedStackAction,
  StackJob,
  StackJobProgress,
  NeedsAttentionJob,
} from "../../contracts/generated/types";
export class ApiError extends Error {
  readonly detail: ErrorEnvelope;
  constructor(detail: ErrorEnvelope) {
    super(detail.message);
    this.detail = detail;
  }
}
function isErrorEnvelope(value: unknown): value is ErrorEnvelope {
  if (!value || typeof value !== "object") return false;
  const error = value as Record<string, unknown>;
  return (
    typeof error.code === "string" &&
    error.code.length <= 64 &&
    typeof error.message === "string" &&
    error.message.length > 0 &&
    error.message.length <= 512 &&
    typeof error.retry === "boolean" &&
    typeof error.audit_id === "string" &&
    error.audit_id.length <= 128
  );
}
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const timeout = AbortSignal.timeout(12_000);
  const response = await fetch(`/api/v1${path}`, {
    ...init,
    credentials: "same-origin",
    // A caller's signal (a superseded read) and the timeout both cancel.
    signal: init?.signal ? AbortSignal.any([init.signal, timeout]) : timeout,
  });
  if (!response.ok) {
    const error: unknown = await response.json().catch(() => null);
    if (isErrorEnvelope(error)) throw new ApiError(error);
    throw new ApiError({
      code: "unavailable",
      message: "The host could not complete the request. Try again.",
      retry: true,
      audit_id: `http-${response.status}`,
    });
  }
  return response.status === 204
    ? (undefined as T)
    : ((await response.json()) as T);
}
export const api = {
  planContainer: (resource: string, operation: ContainerAction, csrf: string) =>
    request<PlannedRestart>("/container/plans", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ resource, operation }),
    }),
  planRestart: (resource: string, csrf: string) =>
    request<PlannedRestart>("/container/restart/plans", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ resource }),
    }),
  approveRestart: (proposal: PlannedRestart, csrf: string) =>
    request<PlanApproval>(`/container/plans/${proposal.plan.id}/approval`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ digest: proposal.digest }),
    }),
  queueRestart: (
    proposal: PlannedRestart,
    approval: string,
    key: string,
    csrf: string,
  ) =>
    request<RestartJob>("/container/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ proposal, approval, idempotency_key: key }),
    }),
  restartJobs: () => request<RestartJob[]>("/container/jobs"),
  restartProgress: (id: string, after = 0) =>
    request<JobProgress>(`/container/jobs/${id}?after=${after}`),
  cancelRestart: (id: string, csrf: string, plan = false) =>
    request<void>(`/container/${plan ? "plans" : "jobs"}/${id}/cancel`, {
      method: "POST",
      headers: { "X-CSRF-Token": csrf },
    }),
  planStack: (project: string, operation: ContainerAction, csrf: string) =>
    request<PlannedStackAction>("/stack/plans", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ project, operation }),
    }),
  approveStack: (proposal: PlannedStackAction, csrf: string) =>
    request<PlanApproval>(`/stack/plans/${proposal.plan.id}/approval`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ digest: proposal.digest }),
    }),
  queueStack: (
    proposal: PlannedStackAction,
    approval: string,
    key: string,
    csrf: string,
  ) =>
    request<StackJob>("/stack/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ proposal, approval, idempotency_key: key }),
    }),
  stackJobs: () => request<StackJob[]>("/stack/jobs"),
  /** Administrators only: every principal's stuck container and stack jobs. */
  needsAttention: () => request<NeedsAttentionJob[]>("/jobs/needs-attention"),
  stackProgress: (id: string, after = 0) =>
    request<StackJobProgress>(`/stack/jobs/${id}?after=${after}`),
  cancelStack: (id: string, csrf: string, plan = false) =>
    request<void>(`/stack/${plan ? "plans" : "jobs"}/${id}/cancel`, {
      method: "POST",
      headers: { "X-CSRF-Token": csrf },
    }),
  containerLogs: (resource: string, tail = 100) =>
    request<ContainerLogs>(
      `/containers/${encodeURIComponent(resource.slice(10))}/logs?tail=${tail}`,
    ),
  /** Unknown until decoded: the overview provider passes it through app/overview-decoder.ts. */
  overview: () => request<unknown>("/overview"),
  resources: (kind?: ResourceKind, offset = 0, revision?: number) =>
    request<ResourcePage>(
      `/resources?limit=20&offset=${offset}${kind ? `&kind=${kind}` : ""}${revision === undefined ? "" : `&revision=${revision}`}`,
    ),
  history: (range: HistoryRange) =>
    request<MetricHistory>(`/system/history?range=${range}`),
  session: () => request<SessionView>("/auth/session"),
  login: (input: Login) =>
    request<SessionView>("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }),
  logout: (csrf: string) =>
    request<void>("/auth/logout", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf },
    }),
};
