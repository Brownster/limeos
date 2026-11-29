/**
 * A strict decoder for the overview (GET /overview and every stream
 * snapshot), as the other endpoints have. Every field the contract defines
 * must be present with its type and within bounds; fields the contract does
 * not define are ignored (a newer core may add some). A failure names the
 * field, so the page can say what could not be read. Pure; unit tested.
 */
import type { Freshness, HostMetrics, MetricHistory, MetricPoint, Overview, Resource } from "../../../contracts/generated/types";

export class OverviewDecodeError extends Error {
  readonly field: string;
  constructor(field: string, problem: string) {
    super(`${field}: ${problem}`);
    this.field = field;
    this.name = "OverviewDecodeError";
  }
}

const SOURCES = new Set(["host", "storage", "pools", "docker", "history"]);
const STATES = new Set(["loading", "fresh", "stale", "unavailable"]);
const KINDS = new Set(["disk", "partition", "pool", "container", "stack"]);
const MAX_RESOURCES = 4096;

type Obj = Record<string, unknown>;
const fail = (field: string, problem: string): never => { throw new OverviewDecodeError(field, problem); };
const object = (v: unknown, field: string): Obj => (v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : fail(field, "expected an object"));
const has = (o: Obj, key: string, field: string) => (Object.hasOwn(o, key) ? o[key] : fail(`${field}.${key}`, "missing"));
const finite = (v: unknown, field: string, min = -Infinity): number =>
  typeof v === "number" && Number.isFinite(v) && v >= min ? v : fail(field, "expected a finite number");
const maybeNumber = (v: unknown, field: string, min = -Infinity): number | null => (v === null ? null : finite(v, field, min));
const text = (v: unknown, field: string, max: number): string =>
  typeof v === "string" && v.length <= max ? v : fail(field, `expected text of at most ${max} characters`);
const maybeText = (v: unknown, field: string, max: number): string | null => (v === null ? null : text(v, field, max));
const oneOf = <T extends string>(v: unknown, set: Set<string>, field: string): T => (typeof v === "string" && set.has(v) ? (v as T) : fail(field, "unexpected value"));

function host(v: unknown, field: string): HostMetrics | null {
  if (v === null) return null;
  const o = object(v, field);
  const n = (key: string, min = -Infinity) => maybeNumber(has(o, key, field), `${field}.${key}`, min);
  return {
    cpu_percent: n("cpu_percent"), memory_percent: n("memory_percent"), temperature_celsius: n("temperature_celsius"),
    disk_percent: n("disk_percent"), load_one: n("load_one", 0), uptime_seconds: n("uptime_seconds", 0),
  };
}

function source(v: unknown, field: string): Freshness {
  const o = object(v, field);
  const warnings = has(o, "warnings", field);
  if (!Array.isArray(warnings) || warnings.length > 64) fail(`${field}.warnings`, "expected a list of at most 64");
  return {
    source: oneOf(has(o, "source", field), SOURCES, `${field}.source`),
    state: oneOf(has(o, "state", field), STATES, `${field}.state`),
    sampled_at: maybeNumber(has(o, "sampled_at", field), `${field}.sampled_at`, 0),
    max_age_seconds: finite(has(o, "max_age_seconds", field), `${field}.max_age_seconds`, 0),
    warnings: (warnings as unknown[]).map((w, i) => text(w, `${field}.warnings[${i}]`, 1024)),
  };
}

function resource(v: unknown, field: string): Resource {
  const o = object(v, field);
  const t = (key: string, max = 512) => text(has(o, key, field), `${field}.${key}`, max);
  const mt = (key: string, max = 1024) => maybeText(has(o, key, field), `${field}.${key}`, max);
  return {
    id: t("id"), kind: oneOf(has(o, "kind", field), KINDS, `${field}.kind`), name: t("name"), status: t("status", 64),
    source: oneOf(has(o, "source", field), SOURCES, `${field}.source`), parent: mt("parent", 512), identity: mt("identity", 512),
    filesystem: mt("filesystem", 64), mountpoint: mt("mountpoint", 4096), size_bytes: maybeNumber(has(o, "size_bytes", field), `${field}.size_bytes`, 0),
    image: mt("image"), health: mt("health", 64), cpu_percent: maybeNumber(has(o, "cpu_percent", field), `${field}.cpu_percent`),
    memory_percent: maybeNumber(has(o, "memory_percent", field), `${field}.memory_percent`),
  };
}

export function decodeOverview(value: unknown): Overview {
  const o = object(value, "overview");
  const revision = finite(has(o, "revision", "overview"), "overview.revision", 0);
  if (!Number.isSafeInteger(revision)) fail("overview.revision", "expected a whole number");
  const sources = has(o, "sources", "overview");
  const resources = has(o, "resources", "overview");
  if (!Array.isArray(sources) || sources.length > 16) fail("overview.sources", "expected a list of at most 16");
  if (!Array.isArray(resources) || resources.length > MAX_RESOURCES) fail("overview.resources", `expected a list of at most ${MAX_RESOURCES}`);
  return {
    revision,
    generated_at: finite(has(o, "generated_at", "overview"), "overview.generated_at", 0),
    host: host(has(o, "host", "overview"), "overview.host"),
    sources: (sources as unknown[]).map((s, i) => source(s, `overview.sources[${i}]`)),
    resources: (resources as unknown[]).map((r, i) => resource(r, `overview.resources[${i}]`)),
  };
}

const RANGES = new Set(["24h", "7d", "30d"]);
const MAX_POINTS = 10_000;

/**
 * GET /system/history, strictly: the chart and its table read every field.
 * With `asked`, an answer for a different range is refused too.
 */
export function decodeHistory(value: unknown, asked?: MetricHistory["range"]): MetricHistory {
  const o = object(value, "history");
  const points = has(o, "points", "history");
  if (!Array.isArray(points) || points.length > MAX_POINTS) fail("history.points", `expected a list of at most ${MAX_POINTS}`);
  const range = oneOf<MetricHistory["range"]>(has(o, "range", "history"), RANGES, "history.range");
  if (asked !== undefined && range !== asked) fail("history.range", `asked for ${asked}, got ${range}`);
  return {
    range,
    from: finite(has(o, "from", "history"), "history.from", 0),
    to: finite(has(o, "to", "history"), "history.to", 0),
    bucket_seconds: finite(has(o, "bucket_seconds", "history"), "history.bucket_seconds", 1),
    legacy_history: text(has(o, "legacy_history", "history"), "history.legacy_history", 4096),
    points: (points as unknown[]).map((p, i): MetricPoint => {
      const field = `history.points[${i}]`;
      const q = object(p, field);
      const n = (key: string) => maybeNumber(has(q, key, field), `${field}.${key}`);
      return { at: finite(has(q, "at", field), `${field}.at`, 0), cpu_percent: n("cpu_percent"), memory_percent: n("memory_percent"), temperature_celsius: n("temperature_celsius"), disk_percent: n("disk_percent") };
    }),
  };
}
