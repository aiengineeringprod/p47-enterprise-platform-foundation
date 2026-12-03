export type Role = "viewer" | "admin";
export type Outcome = "allow" | "deny" | "replayed" | "unknown_outcome" | "error";

export interface TenantInfo {
  id: string;
  display_name: string;
  roles: Role[];
  sample_resource_id: string | null;
  present: boolean;
}

export interface SessionInfo {
  tenant_id: string;
  caller: string;
  role: Role;
  policy_version: string;
  request_id: string;
}

export interface Resource {
  id: string;
  tenant_id: string;
  kind: string;
  name: string;
  labels: Record<string, string>;
  created_at: string;
}

export interface Flag {
  key: string;
  enabled: boolean;
  default: boolean;
  source: string;
}

export interface AuditEvent {
  id: string;
  occurred_at: string;
  actor: string;
  role: string;
  action: string;
  resource_type: string;
  resource_id: string;
  outcome: Outcome;
  reason_code: string;
  policy_version: string;
  request_id: string;
  purpose: string;
  detail: Record<string, unknown>;
}

export interface Bucket {
  scope: "tenant" | "caller";
  capacity: number;
  refill_per_second: number;
  available: number;
  retry_after: number;
}

export interface RateLimitState {
  tenant: Bucket;
  caller: Bucket;
}

export interface PurposeList {
  tenant_id: string;
  header: string;
  purposes: string[];
}

export interface ConfigItem {
  path: string;
  value: unknown;
  source: string;
  secret: boolean;
}

export interface ProbeResult {
  status: string;
  operation: string;
  attempts: number;
  elapsed_ms: number;
  code: string;
  retryable: boolean;
  next_step: string;
}

export interface ReadyView {
  ready: boolean;
  checks: Record<string, string>;
  environment: string;
  version: string;
}
