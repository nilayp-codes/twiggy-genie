// Calls to the backend, directly from the browser. Errors become one ApiError type.

import { getToken, signOut } from "./session";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

export type FieldProblem = { field: string; message: string };

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

const NETWORK_TEXT = "Could not reach the server. Check your connection and try again.";

/** Turns an error response body into an ApiError. The backend sends {code, message, details}. */
export function errorFrom(status: number, body: unknown): ApiError {
  const data = (body ?? {}) as { code?: unknown; message?: unknown; details?: unknown };
  return new ApiError(
    typeof data.code === "string" ? data.code : "ERROR",
    typeof data.message === "string" ? data.message : "Something went wrong. Please try again.",
    status,
    (data.details ?? {}) as Record<string, unknown>,
  );
}

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** Messages to show next to form fields. */
export function fieldProblems(error: ApiError): FieldProblem[] {
  if (error.code === "EMAIL_TAKEN") return [{ field: "email", message: error.message }];
  if (error.code === "INVALID_CREDENTIALS") return [{ field: "password", message: error.message }];
  const problems = error.details.problems;
  if (!Array.isArray(problems)) return [];
  return (problems as { field: string; problem: string }[]).map((p) => ({
    field: p.field.split(".")[0] ?? "",
    message: sentence(p.problem.replace(/^Value error, /, "")),
  }));
}

export type RequestOptions = {
  method?: string;
  body?: unknown;
  auth?: boolean; // false for signup, login and the demo token
  signal?: AbortSignal;
};

export async function send(path: string, options: RequestOptions = {}): Promise<Response> {
  const { method = "GET", body, auth = true, signal } = options;
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const token = auth ? getToken() : null;
  if (token) headers.Authorization = `Bearer ${token}`;

  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method, headers, signal, body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("NETWORK", NETWORK_TEXT, 0);
  }
  if (response.ok) return response;
  const error = errorFrom(response.status, await response.json().catch(() => null));
  // A token that stopped working (expired, or the database was reset): log in again.
  if (response.status === 401 && auth) signOut("/login?expired=1");
  throw error;
}

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await send(path, options);
  return (await response.json()) as T;
}

/** Wakes the free server early, so it is up by the time the visitor clicks. */
export function wakeServer(): void {
  fetch(`${API_URL}/health`).catch(() => undefined);
}
