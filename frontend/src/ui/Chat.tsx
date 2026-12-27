import { type FormEvent, type KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import { type Actions, useStore } from "../store";
import type { ChatLink, ChatStart, Turn } from "../types";

/** A page of its own for longer talks about a company. Every answer shows what it rests on. */
export function ChatPage({ actions }: { actions: Actions }) {
  const { company, options } = useStore();
  const [start, setStart] = useState<ChatStart | null>(null);
  const [chat, setChat] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [asked, setAsked] = useState("");
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");
  const [list, setList] = useState(false);
  const end = useRef<HTMLDivElement>(null), box = useRef<HTMLTextAreaElement>(null), talk = useRef(0);
  const id = company?.id ?? "";
  const load = useCallback(() => actions.backend.chat.start(id).then(setStart, (e: Error) => setProblem(e.message)), [actions, id]);
  const fresh = () => { talk.current++; setChat(null); setTurns([]); setAsked(""); setProblem(""); box.current?.focus(); };
  useEffect(() => { talk.current++; setChat(null); setTurns([]); setAsked(""); void load(); }, [load]);
  useEffect(() => { end.current?.scrollIntoView?.({ block: "nearest" }); }, [turns.length, asked]);
  const send = async (question: string) => {
    const mine = talk.current;
    setAsked(question); setText(""); setProblem("");
    try {
      const reply = await actions.backend.chat.ask({ question, company: id || null, chat });
      if (mine !== talk.current) return;
      setTurns((t) => [...t, reply.turn]);
      if (reply.chat && !chat) void load();
      setChat(reply.chat);
    } catch (e) { if (mine === talk.current) { setProblem((e as Error).message); setText(question); } }
    if (mine === talk.current) setAsked("");
  };
  const submit = (e?: FormEvent) => { e?.preventDefault(); const q = text.trim(); if (q.length > 1 && !asked) void send(q); };
  const keys = (e: KeyboardEvent) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); } };
  const open = async (chatId: string) => {
    const mine = ++talk.current;
    setProblem(""); setAsked("");
    try { const found = await actions.backend.chat.read(chatId); if (mine === talk.current) { setTurns(found); setChat(chatId); setList(false); } } catch (e) { setProblem((e as Error).message); }
  };
  const drop = async (chatId: string) => {
    try { await actions.backend.chat.drop(chatId); if (chatId === chat) fresh(); await load(); } catch (e) { setProblem((e as Error).message); }
  };
  const follow = (link: ChatLink) => {
    if (link.kind === "incident") void actions.reopen(link.id);
    else if (link.kind === "part") { actions.map(); actions.select(link.id); }
    else if (link.id === "trends") actions.page("trends");
    else if (link.id === "investigate") void actions.investigate();
    else actions.bring();
  };
  return (
    <div className="chat">
      {start?.saved && start.chats.length > 0 && (
        <aside className={list ? "open" : ""} aria-label="Earlier conversations">
          <button className="small" onClick={() => { fresh(); setList(false); }}>New conversation</button>
          <ul>{start.chats.map((c) => (
            <li key={c.id}><button aria-current={c.id === chat || undefined} onClick={() => void open(c.id)}><span>{c.title}</span><small>{new Date(c.at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" })}</small></button>
              <button className="close" aria-label={`Delete the conversation ${c.title}`} onClick={() => void drop(c.id)}>×</button></li>
          ))}</ul>
        </aside>
      )}
      <div className="talkroom">
        <div className="title">
          <div><h1>Assistant</h1><p className="quiet">{company ? `Questions about ${company.name}` : "Ask about your company in your own words"}</p></div>
          {start?.saved && start.chats.length > 0 && <button id="chat-list" className="small" aria-expanded={list} onClick={() => setList(!list)}>Earlier conversations</button>}
        </div>
        <div className="turns" role="log" aria-label="Conversation" tabIndex={0}>
          {!company && (
            <section className="card"><h2>Which company is it about?</h2><p>Open one first. You can try it with an example.</p>
              <div className="row"><button className="main" disabled={!options?.samples[0]} onClick={() => void actions.openSample(options!.samples[0]!.id).then((ok) => { if (ok) actions.page("chat"); })}>Use an example</button><button onClick={actions.bring}>Add data</button></div></section>
          )}
          {company && turns.length === 0 && !asked && (
            <section className="card">
              <h2>What would you like to know?</h2>
              <p className="quiet">{start?.ai ? "An AI model writes the answers from this company’s data. Its numbers and clues are checked, but it can still be wrong." : "Answers come from built-in rules that look things up in this company’s data. They understand common questions, not every wording."}</p>
              <div className="row chips">{start?.suggestions.map((s) => <button key={s} onClick={() => void send(s)}>{s}</button>)}</div>
            </section>
          )}
          {turns.map((t, i) => (
            <article key={i}>
              <p className="asked">{t.question}</p>
              <div className="said">
                <p>{t.text}</p>
                {t.clues.length > 0 && <details><summary>What this rests on</summary><ul className="clues">{t.clues.map((c) => <li key={c}>{c}</li>)}</ul></details>}
                {t.links.length > 0 && <div className="row">{t.links.map((l) => <button key={l.kind + l.id} className="small" onClick={() => follow(l)}>{l.name}</button>)}</div>}
                {t.by !== "none" && <small>{t.by === "ai" ? "Written by an AI model. Check it before you act." : "Looked up in your data"}</small>}
              </div>
            </article>
          ))}
          {asked && <article><p className="asked">{asked}</p><p className="said quiet" role="status">Looking it up</p></article>}
          <div ref={end} />
        </div>
        {problem && <p role="alert" className="alert">{problem}</p>}
        <form onSubmit={submit}>
          <textarea ref={box} id="chat-text" aria-label="Your question" rows={2} maxLength={500} disabled={!company} placeholder={company ? "Ask a question. Enter sends it" : ""} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={keys} />
          <button id="chat-send" className="main" disabled={!company || Boolean(asked) || text.trim().length < 2}>Ask</button>
        </form>
        {start && !start.saved && company && <p className="quiet small-text">This conversation is not saved. {actions.backend.recorded ? "This demo only knows the suggested questions." : "Sign in to keep conversations."}</p>}
      </div>
    </div>
  );
}
