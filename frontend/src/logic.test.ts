import { describe, expect, it } from "vitest";
import { accentFor, bucketLine, canMutate, filterAudit, nextIndex, outcomeTone, probeExplanation, scoreAnswers, summarizeVisibility } from "./logic";
import type { AuditEvent, Bucket, Flag, Resource } from "./types";

const resource = (kind: string, id: string): Resource => ({ id, tenant_id: "acme", kind, name: id, labels: {}, created_at: "2026-12-03T00:00:00Z" });
const flag = (key: string, enabled: boolean, source: string): Flag => ({ key, enabled, default: false, source });
const event = (action: string, outcome: AuditEvent["outcome"]): AuditEvent => ({
  id: action, occurred_at: "2026-12-03T00:00:00Z", actor: "acme-admin", role: "admin", action,
  resource_type: "resource", resource_id: "r", outcome, reason_code: "", policy_version: "v", request_id: "q", purpose: "", detail: {},
});

describe("tenant switch helpers", () => {
  it("wraps the selection in both directions", () => {
    expect(nextIndex(2, 1, 3)).toBe(0);
    expect(nextIndex(0, -1, 3)).toBe(2);
    expect(nextIndex(0, 1, 0)).toBe(0);
  });

  it("gives each tenant a stable accent and wraps past the palette", () => {
    expect(accentFor(0)).toBe(accentFor(3));
    expect(accentFor(1)).not.toBe(accentFor(0));
  });
});

describe("what a tenant can see", () => {
  it("summarises resources, enabled flags, overrides and audit volume", () => {
    const summary = summarizeVisibility(
      [resource("service", "a"), resource("policy", "b"), resource("service", "c")],
      [flag("audit_export", true, "tenant override"), flag("dependency_probe", false, "platform default")],
      [event("resource.create", "allow")],
    );
    expect(summary).toEqual({
      resourceCount: 3, kinds: ["policy", "service"], enabledFlags: 1,
      overriddenFlags: ["audit_export"], auditCount: 1,
    });
  });

  it("reports an empty tenant as empty rather than inventing rows", () => {
    expect(summarizeVisibility([], [], [])).toEqual({
      resourceCount: 0, kinds: [], enabledFlags: 0, overriddenFlags: [], auditCount: 0,
    });
  });
});

describe("audit and outcome presentation", () => {
  it("keeps only events whose action starts with the prefix", () => {
    const events = [event("resource.create", "allow"), event("flag.set", "allow"), event("resource.read", "deny")];
    expect(filterAudit(events, "resource.").map((e) => e.action)).toEqual(["resource.create", "resource.read"]);
    expect(filterAudit(events, "")).toHaveLength(3);
  });

  it("maps outcomes to tones consistently", () => {
    expect(outcomeTone("allow")).toBe("good");
    expect(outcomeTone("replayed")).toBe("warn");
    expect(outcomeTone("unknown_outcome")).toBe("warn");
    expect(outcomeTone("deny")).toBe("bad");
    expect(outcomeTone("error")).toBe("bad");
  });
});

describe("permissions and probe explanations", () => {
  it("only admins may mutate in the UI", () => {
    expect(canMutate("admin")).toBe(true);
    expect(canMutate("viewer")).toBe(false);
  });

  it("explains each probe outcome, and says a write is never retried", () => {
    expect(probeExplanation("unknown_remote_outcome")).toContain("Reconcile");
    expect(probeExplanation("dependency_failure")).toContain("never retried");
    expect(probeExplanation("nonsense")).toBe("Unrecognised outcome.");
  });
});

describe("quiz scoring", () => {
  it("counts only answers that match the correct index", () => {
    const questions = [{ correct: 1 }, { correct: 2 }, { correct: 0 }];
    expect(scoreAnswers(questions, { 0: 1, 1: 0, 2: 0 })).toBe(2);
    expect(scoreAnswers(questions, {})).toBe(0);
  });
});

describe("rate-limit display", () => {
  const bucket = (available: number, retry_after: number): Bucket => ({ scope: "caller", capacity: 60, refill_per_second: 10, available, retry_after });

  it("says a request passes now when a whole token is left", () => {
    expect(bucketLine(bucket(42.7, 0))).toBe("42 of 60 caller tokens, refilled 10 per s; a request passes now");
  });

  it("says when the next request passes when the bucket is empty", () => {
    expect(bucketLine(bucket(0.2, 1))).toContain("throttled, retry in 1 s");
  });
});
