import { useEffect, useRef, useState } from "react";
import { api, type ChatMessage } from "../api";
import { useResource } from "../hooks";
import { DictationTextarea } from "../stt";

export default function Assistant() {
  const history = useResource<ChatMessage[]>("/chat");
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [history.data]);

  const send = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!text.trim() || sending) return;
    setSending(true);
    try {
      const r = await api<{ assistant_configured: boolean }>("/chat", { method: "POST", body: { content: text } });
      setText("");
      setNotice(r.assistant_configured ? null : "Message saved. No assistant model is configured on the server (set CHAT_API_URL).");
      await history.reload();
    } catch (err) {
      setNotice((err as Error).message);
    } finally {
      setSending(false);
    }
  };

  return (
    <section className="chat">
      <div className="page-head">
        <h1>Assistant</h1>
        <button className="btn btn-ghost btn-small" onClick={async () => { await api("/chat", { method: "DELETE" }); await history.reload(); }}>Clear</button>
      </div>
      <div className="chat-log" aria-live="polite">
        {history.data?.map((m) => (
          <div key={m.id} className={`bubble bubble--${m.role}`} dir="auto">{m.content}</div>
        ))}
        {history.data?.length === 0 && <p className="empty">Type or dictate a message. Dictation fills the box; nothing is sent until you press Send.</p>}
        <div ref={end} />
      </div>
      {notice && <p className="muted" role="status">{notice}</p>}
      <form className="chat-compose" onSubmit={send} aria-label="Message the assistant">
        <DictationTextarea rows={2} value={text} onValueChange={setText} context="assistant.prompt" placeholder="Ask something…" aria-label="Message"
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(); } }} />
        <button className="btn btn-primary" disabled={!text.trim() || sending}>Send</button>
      </form>
    </section>
  );
}
