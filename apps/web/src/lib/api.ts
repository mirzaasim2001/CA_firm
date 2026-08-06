/**
 * Server-side client for the workbench API.
 *
 * The browser never calls the API directly - it goes through /api/* on this
 * origin, which forwards the session cookie. One origin means no CORS in the
 * browser and no token handling in client components.
 *
 * When the UI is rebuilt, this file and `src/app/api/[...path]/route.ts` are the
 * only things that need to survive. The types below mirror the FastAPI models.
 */

import { cookies } from "next/headers";

export const API_URL = (
  process.env.API_URL ?? "http://localhost:8000"
).replace(/\/$/, "");

export const SESSION_COOKIE = "ca_session";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const store = await cookies();
  const token = store.get(SESSION_COOKIE)?.value;

  const res = await fetch(`${API_URL}/${path.replace(/^\//, "")}`, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Cookie: `${SESSION_COOKIE}=${token}` } : {}),
      ...(init.headers as Record<string, string> | undefined),
    },
    cache: "no-store",
  });

  const text = await res.text();
  const body = text ? safeJson(text) : null;

  if (!res.ok) {
    throw new ApiError(detail(body) ?? `Request failed: ${path}`, res.status);
  }
  return body as T;
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

function detail(body: unknown): string | null {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    // FastAPI validation errors arrive as an array of issues.
    if (Array.isArray(d) && d.length) {
      const first = d[0] as { msg?: string };
      return first.msg ?? "Validation failed";
    }
  }
  return null;
}

export const api = {
  get: <T,>(path: string) => request<T>(path),
  post: <T,>(path: string, body: unknown) =>
    request<T>(path, { method: "POST", body: JSON.stringify(body) }),
  patch: <T,>(path: string, body: unknown) =>
    request<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
};

// ------------------------------------------------------------------ types

export interface User {
  id: string;
  email: string;
  full_name: string;
  membership_no: string | null;
}

export type Category = "gst" | "tds" | "income_tax" | "roc" | "payroll";

export interface Filing {
  id: string;
  client_id: string;
  client_name: string | null;
  obligation_code: string;
  obligation_name: string | null;
  category: Category | null;
  form: string | null;
  period_key: string;
  period_label: string;
  statutory_due_date: string;
  due_date: string;
  status: "pending" | "in_progress" | "filed" | "not_applicable";
  filed_on: string | null;
  acknowledgement_no: string | null;
  notes: string | null;
  days_to_due: number | null;
  overdue: boolean;
}

export interface Dashboard {
  counts: {
    overdue: number;
    due_this_week: number;
    due_this_month: number;
    active_clients: number;
    unreviewed_statements: number;
  };
  overdue: Filing[];
  upcoming: Filing[];
  generated_at: string;
}

export interface ClientSummary {
  id: string;
  name: string;
  entity: string;
  gst_registered: boolean;
  gst_scheme: string;
  overdue: number;
  due_soon: number;
  next_due_date: string | null;
  next_due_label: string | null;
}

export interface ToolsStatus {
  ai_enabled: boolean;
  provider: "ollama" | "anthropic";
  model: string | null;
  provider_detail?: { reason?: string | null };
  ocr: { available: boolean; reason: string | null };
  tools: Record<
    string,
    {
      available: boolean;
      requires?: string;
      explanations_available?: boolean;
      scanned_documents?: boolean;
    }
  >;
}

export const CATEGORY_LABEL: Record<Category, string> = {
  gst: "GST",
  tds: "TDS",
  income_tax: "Income tax",
  roc: "ROC",
  payroll: "Payroll",
};

export const ENTITY_LABEL: Record<string, string> = {
  individual: "Individual",
  huf: "HUF",
  partnership: "Partnership",
  llp: "LLP",
  private_limited: "Pvt Ltd",
  public_limited: "Public Ltd",
  trust: "Trust",
  society: "Society",
  aop_boi: "AOP/BOI",
};
