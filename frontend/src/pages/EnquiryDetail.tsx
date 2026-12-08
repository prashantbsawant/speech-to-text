import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type Enquiry, type Interaction, type Note } from "../api";
import { formatDate, useResource } from "../hooks";
import { DictationInput, DictationTextarea } from "../stt";
import { EMPTY_ENQUIRY, EnquiryFields } from "./Enquiries";

export default function EnquiryDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const enquiry = useResource<Enquiry>(`/enquiries/${id}`);
  const notes = useResource<Note[]>(`/enquiries/${id}/notes`);
  const interactions = useResource<Interaction[]>(`/enquiries/${id}/interactions`);
  const [form, setForm] = useState(EMPTY_ENQUIRY);
  const [status, setStatus] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [ix, setIx] = useState({ channel: "call", summary: "", outcome: "" });

  useEffect(() => {
    if (enquiry.data) {
      const { customer_name, email, phone, subject, description, status } = enquiry.data;
      setForm({ customer_name, email, phone, subject, description, status });
    }
  }, [enquiry.data]);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api(`/enquiries/${id}`, { method: "PUT", body: form });
      setStatus("Saved");
      await enquiry.reload();
    } catch (err) {
      setStatus((err as Error).message);
    }
  };
  const addNote = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!note.trim()) return;
    await api(`/enquiries/${id}/notes`, { method: "POST", body: { body: note } });
    setNote("");
    await notes.reload();
  };
  const addInteraction = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ix.summary.trim()) return;
    await api(`/enquiries/${id}/interactions`, { method: "POST", body: ix });
    setIx({ channel: "call", summary: "", outcome: "" });
    await interactions.reload();
  };
  const remove = async () => {
    if (!confirm("Delete this enquiry and its notes?")) return;
    await api(`/enquiries/${id}`, { method: "DELETE" });
    navigate("/enquiries");
  };

  if (enquiry.error) return <p className="error">{enquiry.error}</p>;
  if (!enquiry.data) return <p className="muted">Loading…</p>;

  return (
    <section>
      <div className="page-head">
        <h1 dir="auto">{enquiry.data.customer_name}</h1>
        <button className="btn btn-ghost" onClick={remove}>Delete</button>
      </div>
      <form className="card" onSubmit={save} aria-label="Edit enquiry">
        <EnquiryFields form={form} set={(k, v) => { setStatus(null); setForm((f) => ({ ...f, [k]: v })); }} />
        <div className="form-actions">
          {status && <span className="muted" role="status">{status}</span>}
          <button className="btn btn-primary">Save changes</button>
        </div>
      </form>

      <div className="grid-2 wide-gap">
        <div>
          <h2>Notes &amp; comments</h2>
          <form className="card" onSubmit={addNote} aria-label="Add note">
            <DictationTextarea rows={3} value={note} onValueChange={setNote} context="crm.enquiry.note" placeholder="Add a note…" aria-label="Note" />
            <div className="form-actions"><button className="btn btn-primary" disabled={!note.trim()}>Add note</button></div>
          </form>
          <ul className="timeline">
            {notes.data?.map((n) => (
              <li key={n.id}><p dir="auto" className="prewrap">{n.body}</p><small className="muted">{formatDate(n.created_at)}</small></li>
            ))}
          </ul>
        </div>
        <div>
          <h2>Customer interactions</h2>
          <form className="card" onSubmit={addInteraction} aria-label="Log interaction">
            <label>Channel
              <select value={ix.channel} onChange={(e) => setIx({ ...ix, channel: e.target.value })}>
                <option value="call">Phone call</option><option value="meeting">Meeting</option>
                <option value="email">Email</option><option value="visit">Visit</option><option value="chat">Chat</option>
              </select>
            </label>
            <DictationTextarea label="What was discussed" rows={3} value={ix.summary} onValueChange={(v) => setIx((s) => ({ ...s, summary: v }))} context="crm.interaction.summary" defaultMode="verbatim" />
            <DictationInput label="Outcome" value={ix.outcome} onValueChange={(v) => setIx((s) => ({ ...s, outcome: v }))} context="crm.interaction.outcome" />
            <div className="form-actions"><button className="btn btn-primary" disabled={!ix.summary.trim()}>Log interaction</button></div>
          </form>
          <ul className="timeline">
            {interactions.data?.map((i) => (
              <li key={i.id}>
                <strong>{i.channel}</strong> <small className="muted">{formatDate(i.occurred_at)}</small>
                <p dir="auto" className="prewrap">{i.summary}</p>
                {i.outcome && <p dir="auto" className="muted">Outcome: {i.outcome}</p>}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
