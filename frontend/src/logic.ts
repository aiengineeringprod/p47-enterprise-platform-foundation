import type { AuditEvent, Bucket, Flag, Outcome, Resource, Role } from "./types";

export const TENANT_ACCENTS = ["#127b70", "#4a5fa0", "#a24d45"] as const;

/** Stable accent colour for a tenant card, wrapping if there are more tenants than colours. */
export function accentFor(index: number): string {
  const size = TENANT_ACCENTS.length;
  return TENANT_ACCENTS[((index % size) + size) % size];
}

/** Moves a selection by delta and wraps around, so arrow keys never leave the tenant list. */
export function nextIndex(current: number, delta: number, count: number): number {
  if (count <= 0) return 0;
  return (((current + delta) % count) + count) % count;
}

export interface VisibilitySummary {
  resourceCount: number;
  kinds: string[];
  enabledFlags: number;
  overriddenFlags: string[];
  auditCount: number;
}

/** What one tenant can see: its resources, its effective flags and its own audit trail. */
export function summarizeVisibility(resources: Resource[], flags: Flag[], audit: AuditEvent[]): VisibilitySummary {
  return {
    resourceCount: resources.length,
    kinds: [...new Set(resources.map((r) => r.kind))].sort(),
    enabledFlags: flags.filter((f) => f.enabled).length,
    overriddenFlags: flags.filter((f) => f.source === "tenant override").map((f) => f.key),
    auditCount: audit.length,
  };
}

export function outcomeTone(outcome: Outcome): "good" | "warn" | "bad" {
  if (outcome === "allow") return "good";
  if (outcome === "replayed" || outcome === "unknown_outcome") return "warn";
  return "bad";
}

/** Prefix filter for the audit trail. An empty prefix keeps every event. */
export function filterAudit(events: AuditEvent[], prefix: string): AuditEvent[] {
  if (!prefix) return events;
  return events.filter((event) => event.action.startsWith(prefix));
}

/** Only the admin role may change state; the UI disables controls for viewers, and the API still refuses. */
export function canMutate(role: Role): boolean {
  return role === "admin";
}

export function probeExplanation(status: string): string {
  switch (status) {
    case "ok":
      return "The call succeeded within its deadline.";
    case "dependency_timeout":
      return "A read ran out of its total deadline. It is safe to retry later.";
    case "unknown_remote_outcome":
      return "A write timed out, so the remote side may have acted. Reconcile by reading before any retry.";
    case "dependency_failure":
      return "The dependency failed. A write is never retried automatically.";
    default:
      return "Unrecognised outcome.";
  }
}

/** Score for a quiz: count of answers that match the question's correct option index. */
export function scoreAnswers(questions: { correct: number }[], answers: Record<number, number>): number {
  return questions.filter((question, index) => answers[index] === question.correct).length;
}

/** One line for a bucket: tokens left of capacity, and when a request would next pass if it is empty. */
export function bucketLine(bucket: Bucket): string {
  const left = Math.floor(bucket.available);
  const state = bucket.available >= 1 ? "a request passes now" : `throttled, retry in ${bucket.retry_after} s`;
  return `${left} of ${bucket.capacity} ${bucket.scope} tokens, refilled ${bucket.refill_per_second} per s; ${state}`;
}

export function roleLabel(role: Role): string {
  return role === "admin" ? "Admin (read and write)" : "Viewer (read only)";
}
