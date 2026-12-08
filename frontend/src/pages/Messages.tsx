import { useState } from "react";
import { api, type Message } from "../api";
import { formatDate, useResource } from "../hooks";
import { DictationInput, DictationTextarea } from "../stt";

const EMPTY = { to_address: "", subject: "", body: "" };

export default function Messages() {
  const messages = useResource<Message[]>("/messages");
  const [form, setForm] = useState(EMPTY);
  const [editing, setEditing] = useState<number | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  const save = async (target: "draft" | "outbox") => {
    const body = { ...form, status: target };
    try {
      if (editing) await api(`/messages/${editing}`, { method: "PUT", body });
      else await api("/messages", { method: "POST", body });
      setForm(EMPTY);
      setEditing(null);
      setStatus(target === "draft" ? "Draft saved." : "Message moved to the outbox.");
      await messages.reload();
    } catch (err) {
      setStatus((err as Error).message);
    }
  };

  return (
    <section>
      <h1>Compose message</h1>
      <form className="card" onSubmit={(e) => { e.preventDefault(); void save("outbox"); }} aria-label="Compose message">
        <DictationInput label="To" required type="text" inputMode="email" value={form.to_address} onValueChange={(v) => setForm((f) => ({ ...f, to_address: v }))} context="message.to" placeholder="name@example.com" />
        <DictationInput label="Subject" value={form.subject} onValueChange={(v) => setForm((f) => ({ ...f, subject: v }))} context="message.subject" />
        <DictationTextarea label="Message" rows={8} value={form.body} onValueChange={(v) => setForm((f) => ({ ...f, body: v }))} context="message.body" />
        <div className="form-actions">
          {status && <span className="muted" role="status">{status}</span>}
          <button type="button" className="btn btn-ghost" onClick={() => void save("draft")}>Save draft</button>
          <button className="btn btn-primary">Send to outbox</button>
        </div>
      </form>
      <h2>Drafts &amp; outbox</h2>
      <ul className="list">
        {messages.data?.map((m) => (
          <li key={m.id} className="list-row">
            <span><span className={`pill pill--${m.status}`}>{m.status}</span> <span dir="auto">{m.subject || "(no subject)"}</span></span>
            <span className="muted">{m.to_address}</span>
            <small className="muted">{formatDate(m.updated_at)}</small>
            <button className="btn btn-small btn-ghost" onClick={() => { setEditing(m.id); setForm({ to_address: m.to_address, subject: m.subject, body: m.body }); }}>Open</button>
          </li>
        ))}
        {messages.data?.length === 0 && <li className="empty">No messages yet.</li>}
      </ul>
    </section>
  );
}
