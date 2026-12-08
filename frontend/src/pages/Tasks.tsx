import { useState } from "react";
import { api, type Note, type Task } from "../api";
import { formatDate, useResource } from "../hooks";
import { DictationInput, DictationTextarea } from "../stt";

function Comments({ taskId }: { taskId: number }) {
  const comments = useResource<Note[]>(`/tasks/${taskId}/comments`);
  const [body, setBody] = useState("");
  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!body.trim()) return;
    await api(`/tasks/${taskId}/comments`, { method: "POST", body: { body } });
    setBody("");
    await comments.reload();
  };
  return (
    <div className="comments">
      <ul className="timeline">
        {comments.data?.map((c) => <li key={c.id}><p dir="auto" className="prewrap">{c.body}</p><small className="muted">{formatDate(c.created_at)}</small></li>)}
      </ul>
      <form onSubmit={add} className="inline-form" aria-label="Add comment">
        <DictationInput value={body} onValueChange={setBody} context="task.comment" placeholder="Write a comment…" aria-label="Comment" />
        <button className="btn btn-small btn-primary" disabled={!body.trim()}>Comment</button>
      </form>
    </div>
  );
}

export default function Tasks() {
  const tasks = useResource<Task[]>("/tasks");
  const [form, setForm] = useState({ title: "", description: "", due_date: "" });
  const [openId, setOpenId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api("/tasks", { method: "POST", body: { ...form, due_date: form.due_date || null } });
      setForm({ title: "", description: "", due_date: "" });
      setError(null);
      await tasks.reload();
    } catch (err) {
      setError((err as Error).message);
    }
  };
  const toggle = async (t: Task) => {
    await api(`/tasks/${t.id}`, { method: "PUT", body: { ...t, status: t.status === "done" ? "todo" : "done" } });
    await tasks.reload();
  };

  return (
    <section>
      <h1>Tasks</h1>
      <form className="card" onSubmit={create} aria-label="New task">
        <div className="grid-2">
          <DictationInput label="Title" wrapperClassName="span-2" required value={form.title} onValueChange={(v) => setForm((f) => ({ ...f, title: v }))} context="task.title" />
          <DictationTextarea label="Description" wrapperClassName="span-2" rows={3} value={form.description} onValueChange={(v) => setForm((f) => ({ ...f, description: v }))} context="task.description" />
          <label>Due date
            <input type="date" value={form.due_date} onChange={(e) => setForm((f) => ({ ...f, due_date: e.target.value }))} />
          </label>
        </div>
        {error && <p className="error">{error}</p>}
        <div className="form-actions"><button className="btn btn-primary">Add task</button></div>
      </form>
      <ul className="list">
        {tasks.data?.map((t) => (
          <li key={t.id} className="task">
            <div className="list-row">
              <label className="check"><input type="checkbox" checked={t.status === "done"} onChange={() => toggle(t)} />
                <strong dir="auto" className={t.status === "done" ? "done" : ""}>{t.title}</strong></label>
              {t.due_date && <small className="muted">Due {formatDate(t.due_date)}</small>}
              <button className="btn btn-small btn-ghost" onClick={() => setOpenId(openId === t.id ? null : t.id)}>
                {openId === t.id ? "Hide" : "Details"}
              </button>
            </div>
            {openId === t.id && (
              <div className="task-detail">
                {t.description && <p dir="auto" className="prewrap">{t.description}</p>}
                <Comments taskId={t.id} />
              </div>
            )}
          </li>
        ))}
        {tasks.data?.length === 0 && <li className="empty">No tasks yet.</li>}
      </ul>
    </section>
  );
}
