import { Link, useSearchParams } from "react-router-dom";
import { useResource } from "../hooks";

interface Results {
  enquiries: { id: number; customer_name: string; subject: string; status: string }[];
  tasks: { id: number; title: string; status: string }[];
  meetings: { id: number; title: string; meeting_date: string | null }[];
}

export default function Search() {
  const [params] = useSearchParams();
  const q = params.get("q") ?? "";
  const res = useResource<Results>(q ? `/search?q=${encodeURIComponent(q)}` : null);
  const r = res.data;
  const none = r && !r.enquiries.length && !r.tasks.length && !r.meetings.length;
  return (
    <section>
      <h1>Results for “<span dir="auto">{q}</span>”</h1>
      {none && <p className="empty">Nothing matched.</p>}
      {!!r?.enquiries.length && (<><h2>Enquiries</h2><ul className="list">{r.enquiries.map((e) => (
        <li key={e.id}><Link className="list-row" to={`/enquiries/${e.id}`}><strong dir="auto">{e.customer_name}</strong><span dir="auto">{e.subject}</span></Link></li>))}</ul></>)}
      {!!r?.tasks.length && (<><h2>Tasks</h2><ul className="list">{r.tasks.map((t) => (
        <li key={t.id}><Link className="list-row" to="/tasks"><span dir="auto">{t.title}</span><small>{t.status}</small></Link></li>))}</ul></>)}
      {!!r?.meetings.length && (<><h2>Meetings</h2><ul className="list">{r.meetings.map((m) => (
        <li key={m.id}><Link className="list-row" to="/meetings"><span dir="auto">{m.title}</span></Link></li>))}</ul></>)}
    </section>
  );
}
