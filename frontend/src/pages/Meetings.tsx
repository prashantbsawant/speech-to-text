import { useState } from "react";
import { api, type Meeting } from "../api";
import { formatDate, useResource } from "../hooks";
import { DictationInput, DictationTextarea } from "../stt";

const EMPTY = { title: "", attendees: "", meeting_date: "", notes: "", summary: "", action_items: "" };

export default function Meetings() {
  const meetings = useResource<Meeting[]>("/meetings");
  const [form, setForm] = useState(EMPTY);
  const [editing, setEditing] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof EMPTY) => (v: string) => setForm((f) => ({ ...f, [k]: v }));

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const body = { ...form, meeting_date: form.meeting_date || null };
    try {
      if (editing) await api(`/meetings/${editing}`, { method: "PUT", body });
      else await api("/meetings", { method: "POST", body });
      setForm(EMPTY);
      setEditing(null);
      setError(null);
      await meetings.reload();
    } catch (err) {
      setError((err as Error).message);
    }
  };
  const edit = (m: Meeting) => {
    setEditing(m.id);
    setForm({ title: m.title, attendees: m.attendees, meeting_date: m.meeting_date ?? "", notes: m.notes, summary: m.summary, action_items: m.action_items });
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  return (
    <section>
      <h1>Meeting summaries</h1>
      <form className="card" onSubmit={save} aria-label={editing ? "Edit meeting" : "New meeting"}>
        <div className="grid-2">
          <DictationInput label="Title" required value={form.title} onValueChange={set("title")} context="meeting.title" />
          <label>Date<input type="date" value={form.meeting_date} onChange={(e) => set("meeting_date")(e.target.value)} /></label>
          <DictationInput label="Attendees" wrapperClassName="span-2" value={form.attendees} onValueChange={set("attendees")} context="meeting.attendees" />
          <DictationTextarea label={<>Meeting notes <small className="muted">(verbatim by default; record the whole meeting if you like)</small></>} wrapperClassName="span-2" rows={8} value={form.notes} onValueChange={set("notes")} context="meeting.notes" defaultMode="verbatim" />
          <DictationTextarea label="Summary" wrapperClassName="span-2" rows={4} value={form.summary} onValueChange={set("summary")} context="meeting.summary" />
          <DictationTextarea label="Action items" wrapperClassName="span-2" rows={3} value={form.action_items} onValueChange={set("action_items")} context="meeting.action_items" />
        </div>
        {error && <p className="error">{error}</p>}
        <div className="form-actions">
          {editing && <button type="button" className="btn btn-ghost" onClick={() => { setEditing(null); setForm(EMPTY); }}>Cancel edit</button>}
          <button className="btn btn-primary">{editing ? "Save meeting" : "Add meeting"}</button>
        </div>
      </form>
      <ul className="list">
        {meetings.data?.map((m) => (
          <li key={m.id} className="card">
            <div className="list-row">
              <strong dir="auto">{m.title}</strong>
              <small className="muted">{formatDate(m.meeting_date ?? m.updated_at)}</small>
              <button className="btn btn-small btn-ghost" onClick={() => edit(m)}>Edit</button>
            </div>
            {m.attendees && <p className="muted" dir="auto">With {m.attendees}</p>}
            {m.summary && <p dir="auto" className="prewrap">{m.summary}</p>}
            {m.action_items && <p dir="auto" className="prewrap"><strong>Actions:</strong> {m.action_items}</p>}
          </li>
        ))}
        {meetings.data?.length === 0 && <li className="empty">No meetings yet.</li>}
      </ul>
    </section>
  );
}
