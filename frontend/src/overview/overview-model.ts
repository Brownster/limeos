/**
 * Derivations for the Overview, from the overview payload alone. Pure and
 * unit tested. Rules:
 * - thresholds and colours follow the previous app's home page;
 * - "healthy" is claimed only when every source is fresh, the observation
 *   itself is current, host metrics are present and nothing needs attention;
 * - unknown is said, never rendered as zero.
 */
import type { Freshness, Overview, Resource } from "../../../contracts/generated/types";
import { containerHref, stackHref } from "../app/links.ts";
import { attentionReason, buildRows, counts as containerCounts, engineTruncation, withoutSuperseded } from "../containers/container-model.ts";

export type MetricTone = "success" | "warning" | "danger" | "neutral";
export type MetricKey = "cpu" | "memory" | "disk" | "temperature";

/** Warning and danger thresholds (inclusive), as in pi-health's dashboard. */
export const thresholds: Record<MetricKey, { warning: number; danger: number }> = {
  cpu: { warning: 60, danger: 85 },
  memory: { warning: 70, danger: 90 },
  disk: { warning: 75, danger: 90 },
  temperature: { warning: 65, danger: 80 },
};
/** Temperature bars are drawn against 90 °C (the Pi throttles from 85 °C). */
export const TEMPERATURE_SCALE = 90;

const finite = (value: number | null | undefined): value is number => typeof value === "number" && Number.isFinite(value);

export function metricTone(key: MetricKey, value: number | null | undefined): MetricTone {
  if (!finite(value)) return "neutral";
  const t = thresholds[key];
  return value >= t.danger ? "danger" : value >= t.warning ? "warning" : "success";
}

/** The bar fill (0–100) for a metric; temperature is scaled to 90 °C. */
export function metricBarValue(key: MetricKey, value: number | null | undefined): number | null {
  if (!finite(value)) return null;
  const percent = key === "temperature" ? (value / TEMPERATURE_SCALE) * 100 : value;
  return Math.min(100, Math.max(0, percent));
}

export const toneWord: Record<MetricTone, string> = { success: "normal", warning: "high", danger: "very high", neutral: "unknown" };

/** Seconds after which the overview itself (not just a source) counts as old. */
export const OBSERVATION_MAX_AGE = 120;

export function sourceStale(source: Freshness, now: number): boolean {
  return source.state !== "fresh" || source.sampled_at === null || now - source.sampled_at > source.max_age_seconds;
}

/** The sources the host observer always reports; one that is absent counts as unavailable. */
export const EXPECTED_SOURCES = ["host", "storage", "pools", "docker"] as const;

export interface SourceReading {
  state: "fresh" | "stale" | "unavailable" | "loading" | "missing";
  sampledAt: number | null;
  warnings: string[];
}

/** One source's reading; "stale" when fresh but older than its own limit, "missing" when not listed. */
export function sourceReading(sources: readonly Freshness[], name: string, now: number): SourceReading {
  const source = sources.find((s) => s.source === name);
  if (!source) return { state: "missing", sampledAt: null, warnings: [] };
  const old = source.sampled_at === null || now - source.sampled_at > source.max_age_seconds;
  return { state: source.state === "fresh" ? (old ? "stale" : "fresh") : source.state, sampledAt: source.sampled_at, warnings: source.warnings };
}

/**
 * Source warnings that describe what was read rather than a gap in it (the
 * storage reader's "sdx1 is mounted at 3 paths; the shortest is shown").
 * They are shown where they belong (Storage, the sources list) but do not make
 * the health summary partial; every other warning does. Worded as
 * crates/observations/src/probes.rs writes them.
 */
const INFORMATIONAL = [/ is mounted at \d+ paths; the shortest is shown$/, /^\d+ more devices are mounted at several paths$/];
export function informationalWarning(warning: string): boolean {
  return INFORMATIONAL.some((pattern) => pattern.test(warning));
}

export interface WorkloadCounts {
  /** By the Containers page's rules (containers/container-model.ts): attention may overlap running. */
  containers: { total: number; running: number; stopped: number; attention: number; other: number };
  stacks: { total: number; running: number; partial: number; stopped: number };
}

/** Restarting or dead containers, or a failing healthcheck: a problem now. */
export function containerUnhealthy(r: Resource): boolean {
  return r.health === "unhealthy" || r.status === "restarting" || r.status === "dead";
}

/** Containers needing attention, with the reason: the one rule (attentionReason). */
export function containersNeedingAttention(resources: Resource[]): { resource: Resource; reason: string }[] {
  return withoutSuperseded(resources)
    .filter((r) => r.kind === "container")
    .map((resource) => ({ resource, reason: attentionReason(resource) }))
    .filter((row): row is { resource: Resource; reason: string } => row.reason !== null);
}

export function workloadCounts(resources: Resource[]): WorkloadCounts {
  const stacks = resources.filter((r) => r.kind === "stack");
  const c = containerCounts(buildRows(resources, [], true, false));
  return {
    containers: { total: c.all, running: c.running, stopped: c.stopped, attention: c.attention, other: c.other },
    stacks: {
      total: stacks.length,
      running: stacks.filter((r) => r.status === "running").length,
      partial: stacks.filter((r) => r.status !== "running" && r.status !== "stopped").length,
      stopped: stacks.filter((r) => r.status === "stopped").length,
    },
  };
}

export type HealthState = "healthy" | "attention" | "critical" | "unknown";

export interface Issue {
  id: string;
  label: string;
  tone: "warning" | "danger" | "neutral";
  /** Where to look: a route path. */
  path: string;
}

export interface HealthSummary {
  state: HealthState;
  title: string;
  detail: string;
  issues: Issue[];
}

const metricLabels: Record<MetricKey, string> = { cpu: "CPU", memory: "Memory", disk: "Root disk", temperature: "Temperature" };

export function healthSummary(overview: Overview | null, now: number, readFailed = false): HealthSummary {
  if (!overview) {
    return {
      state: "unknown",
      title: readFailed ? "Can't reach the host" : "Checking your host…",
      detail: readFailed ? "LimeOS couldn't read the host's status. It will keep trying." : "Waiting for the first observation.",
      issues: [],
    };
  }
  const issues: Issue[] = [];
  const host = overview.host;
  const hostReading = sourceReading(overview.sources, "host", now);
  const docker = sourceReading(overview.sources, "docker", now);
  const truncation = engineTruncation(docker.warnings);
  // Thresholds are judged only on current readings; a stale value is last known, not a fact now.
  if (hostReading.state === "fresh") {
    const metricValues: Record<MetricKey, number | null | undefined> = {
      cpu: host?.cpu_percent, memory: host?.memory_percent, disk: host?.disk_percent, temperature: host?.temperature_celsius,
    };
    for (const key of ["temperature", "disk", "memory", "cpu"] as MetricKey[]) {
      const tone = metricTone(key, metricValues[key]);
      if (tone === "warning" || tone === "danger") {
        const value = metricValues[key] as number;
        issues.push({
          id: `metric:${key}`, tone, path: "/",
          label: `${metricLabels[key]} is ${toneWord[tone]}: ${key === "temperature" ? `${value.toFixed(1)} °C` : `${value.toFixed(1)}%`}`,
        });
      }
    }
  }
  const dockerCurrent = docker.state === "fresh";
  const attention = new Map(containersNeedingAttention(overview.resources).map((row) => [row.resource.id, row.reason]));
  for (const r of withoutSuperseded(overview.resources)) {
    if (r.status === "missing") {
      const storage = r.kind === "disk" || r.kind === "partition" || r.kind === "pool";
      issues.push({ id: `missing:${r.id}`, tone: storage ? "danger" : "warning", path: storage ? "/storage" : r.kind === "stack" ? stackHref(r.name) : containerHref(r.name), label: `${r.name} (${r.kind}) is missing` });
    } else if (r.kind === "container" && dockerCurrent && attention.has(r.id)) {
      const label = r.health === "unhealthy" ? `${r.name} is unhealthy` : r.status === "restarting" ? `${r.name} keeps restarting` : `${r.name} is ${r.status}`;
      issues.push({ id: `container:${r.id}`, tone: "warning", path: containerHref(r.name), label });
    } else if (r.kind === "stack" && r.status === "degraded" && dockerCurrent && !truncation.truncated) {
      // The observer derives a stack's state from its listed containers: with a
      // truncated list a "degraded" stack may only be missing from the list.
      issues.push({ id: `stack:${r.id}`, tone: "warning", path: stackHref(r.name), label: `${r.name} stack is only partly running` });
    } else if (r.status === "ambiguous") {
      issues.push({ id: `ambiguous:${r.id}`, tone: "warning", path: "/storage", label: `${r.name} can't be identified uniquely` });
    }
  }
  const sourceIssue = (name: string, reading: SourceReading): string | null =>
    reading.state === "fresh" ? null
      : reading.state === "missing" ? `${name} readings are not reported`
      : reading.state === "unavailable" ? `${name} readings are unavailable`
      : reading.state === "loading" ? `${name} readings haven't arrived yet`
      : `${name} readings are out of date`;
  const names = [...new Set([...EXPECTED_SOURCES, ...overview.sources.map((s) => s.source)])];
  for (const name of names) {
    const reading = sourceReading(overview.sources, name, now);
    const label = sourceIssue(name, reading);
    if (label) issues.push({ id: `source:${name}`, tone: "neutral", path: "/", label });
    // A warning that marks a gap makes the picture partial, and is shown as written.
    reading.warnings.forEach((warning, i) => {
      if (name === "docker" && engineTruncation([warning]).truncated) return;
      if (informationalWarning(warning)) return;
      issues.push({ id: `warning:${name}:${i}`, tone: "neutral", path: name === "docker" ? "/containers" : name === "host" ? "/" : "/storage", label: `${name}: ${warning}` });
    });
  }
  if (truncation.truncated) {
    issues.push({
      id: "docker:truncated", tone: "neutral", path: "/containers",
      label: truncation.held === null ? "Docker's container list is incomplete; counts and stack states may be too" : `Docker lists only the first 64 of ${truncation.held} containers; counts and stack states may be incomplete`,
    });
  }
  const old = !Number.isFinite(overview.generated_at) || now - overview.generated_at > OBSERVATION_MAX_AGE;
  if (old) issues.push({ id: "observation:old", tone: "neutral", path: "/", label: "This observation is more than two minutes old" });
  if (!host) issues.push({ id: "host:none", tone: "neutral", path: "/", label: "Host metrics are not available" });

  const danger = issues.some((i) => i.tone === "danger");
  const warning = issues.some((i) => i.tone === "warning");
  const unknown = issues.some((i) => i.tone === "neutral") || readFailed;
  const count = issues.filter((i) => i.tone !== "neutral").length;
  const gaps = unknown ? " Some readings are missing, incomplete or out of date, so there may be more." : "";
  if (danger) return { state: "critical", title: "Needs attention now", detail: `${count} ${count === 1 ? "problem" : "problems"} found.${gaps}`, issues };
  if (warning) return { state: "attention", title: "Something needs attention", detail: `${count} ${count === 1 ? "thing" : "things"} to review.${gaps}`, issues };
  if (unknown) return { state: "unknown", title: "Status partly unknown", detail: "Nothing looks wrong in what LimeOS can see, but some readings are missing, incomplete or out of date.", issues };
  return { state: "healthy", title: "All systems normal", detail: "Every source is current and complete; metrics, containers and storage look fine.", issues };
}
