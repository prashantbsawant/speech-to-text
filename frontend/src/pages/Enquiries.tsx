import { useState } from "react";
import { Link } from "react-router-dom";
import { api, type Enquiry } from "../api";
import { formatDate, useResource } from "../hooks";
import { DictationInput, DictationTextarea } from "../stt";

export const EMPTY_ENQUIRY = { customer_name: "", email: "", phone: "", subject: "", description: "", status: "open" };

export function EnquiryFields({ form, set }: { form: typeof EMPTY_ENQUIRY; set: (k: keyof typeof EMPTY_ENQUIRY, v: string) => void }) {
  return (
    <div className="grid-2">
      <DictationInput label="Customer name" required value={form.customer_name} onValueChange={(v) => set("customer_name", v)} context="crm.enquiry.customer_name" autoComplete="off" />
      <DictationInput label="Email" type="text" inputMode="email" value={form.email} onValueChange={(v) => set("email", v)} context="crm.enquiry.email" autoComplete="off" />
      <DictationInput label="Phone" type="text" inputMode="tel" value={form.phone} onValueChange={(v) => set("phone", v)} context="crm.enquiry.phone" />
      <label>Status
        <select value={form.status} onChange={(e) => set("status", e.target.value)}>
          <option value="open">Open</option><option value="in_progress">In progress</option>
          <option value="won">Won</option><option value="lost">Lost</option><option value="closed">Closed</option>
        </select>
      </label>
      <DictationInput label="Subject" wrapperClassName="span-2" required value={form.subject} onValueChange={(v) => set("subject", v)} context="crm.enquiry.subject" />
      <DictationTextarea label="Description" wrapperClassName="span-2" rows={5} value={form.description} onValueChange={(v) => set("description", v)} context="crm.enquiry.description" placeholder="What does the customer need?" />
    </div>
  );
}

export default function Enquiries() {
  const [q, setQ] = useState("");
  const list = useResource<Enquiry[]>(`/enquiries${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`);
  const [form, setForm] = useState(EMPTY_ENQUIRY);
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await api("/enquiries", { method: "POST", body: form });
      setForm(EMPTY_ENQUIRY);
      setOpen(false);
      setError(null);
      await list.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <section>
      <div className="page-head">
        <h1>CRM enquiries</h1>
        <button className="btn btn-primary" onClick={() => setOpen((o) => !o)}>{open ? "Close" : "New enquiry"}</button>
      </div>
      {open && (
        <form className="card" onSubmit={submit} aria-label="New enquiry">
          <EnquiryFields form={form} set={(k, v) => setForm((f) => ({ ...f, [k]: v }))} />
          {error && <p className="error">{error}</p>}
          <div className="form-actions"><button className="btn btn-primary" disabled={saving}>{saving ? "Saving…" : "Save enquiry"}</button></div>
        </form>
      )}
      <div className="toolbar">
        <DictationInput type="search" aria-label="Search enquiries" placeholder="Search enquiries…" value={q} onValueChange={setQ} context="crm.enquiry.search" compact />
      </div>
      {list.error && <p className="error">{list.error}</p>}
      <ul className="list">
        {list.data?.map((e) => (
          <li key={e.id}>
            <Link to={`/enquiries/${e.id}`} className="list-row">
              <span><strong dir="auto">{e.customer_name}</strong> <span className={`pill pill--${e.status}`}>{e.status.replace("_", " ")}</span></span>
              <span dir="auto" className="muted">{e.subject}</span>
              <small className="muted">{formatDate(e.updated_at)}</small>
            </Link>
          </li>
        ))}
        {list.data?.length === 0 && <li className="empty">No enquiries yet.</li>}
      </ul>
    </section>
  );
}
