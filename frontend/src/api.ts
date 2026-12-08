/** Small JSON client for the app's own records API. */
export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T = unknown>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: init.method ?? "GET",
    credentials: "same-origin",
    headers: {
      "X-Requested-With": "fetch",
      ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}),
    },
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { loc: string[]; msg: string }) => `${d.loc.at(-1)}: ${d.msg}`).join("; ");
      else if (body.detail?.message) message = body.detail.message;
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, message);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export interface Enquiry {
  id: number;
  customer_name: string;
  email: string;
  phone: string;
  subject: string;
  description: string;
  status: string;
  created_at: string;
  updated_at: string;
}
export interface Note { id: number; body: string; created_at: string }
export interface Interaction { id: number; channel: string; summary: string; outcome: string; occurred_at: string }
export interface Task { id: number; title: string; description: string; due_date: string | null; status: string }
export interface Meeting {
  id: number; title: string; attendees: string; meeting_date: string | null;
  notes: string; summary: string; action_items: string; updated_at: string;
}
export interface Message { id: number; to_address: string; subject: string; body: string; status: string; updated_at: string }
export interface ChatMessage { id: number; role: "user" | "assistant"; content: string; created_at: string }
