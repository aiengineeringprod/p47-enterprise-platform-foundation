export class ApiFailure extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | undefined;

  constructor(status: number, code: string, message: string, requestId?: string) {
    super(message);
    this.name = "ApiFailure";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export interface RequestOptions {
  apiKey?: string;
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  idempotencyKey?: string;
  purpose?: string;
}

/** Calls the API through the same-origin proxy. Errors arrive as the {error:{code,message}} envelope. */
export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.apiKey) headers["X-API-Key"] = options.apiKey;
  if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
  if (options.purpose) headers["X-Purpose"] = options.purpose;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const method = options.method ?? (options.body === undefined ? "GET" : "POST");
  const response = await fetch(path, {
    method,
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  if (response.status === 204) return undefined as T;
  const data = (await response.json().catch(() => ({}))) as {
    error?: { code?: string; message?: string };
    request_id?: string;
  };
  if (!response.ok) {
    throw new ApiFailure(
      response.status,
      data.error?.code ?? "internal_error",
      data.error?.message ?? `The API returned HTTP ${response.status}`,
      data.request_id,
    );
  }
  return data as T;
}
