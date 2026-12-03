# ADR 0003: A timed-out write is reported as an unknown outcome and is not retried

Status: accepted.

Context. A timeout does not say whether the remote side acted. Retrying a write that did succeed duplicates
its effect.

Decision. Reads share one total deadline and may retry within it. Writes get one attempt. A write timeout
returns unknown_remote_outcome with retryable false, and the audit event records outcome unknown_outcome.
The operator reconciles by reading before any retry. Creates that the client can retry use an
Idempotency-Key, which replays the stored response instead of creating a second resource.

Consequences. Callers must handle an explicit unknown state. The policy is demonstrated by the dependency
probe, and it is covered by unit and API tests.
