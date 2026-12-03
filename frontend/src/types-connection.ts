import type { Role, SessionInfo } from "./types";

/** The in-memory connection. The API key lives here only; it is never written to storage. */
export interface Connection {
  apiKey: string;
  tenant: string;
  role: Role;
  session: SessionInfo;
}
