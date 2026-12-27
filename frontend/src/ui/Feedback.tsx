import { type FormEvent, useRef, useState } from "react";
import { type Actions, useStore } from "../store";

export function FeedbackButton({ actions }: { actions: Actions }) {
  const box = useRef<HTMLDialogElement>(null);
  const { stage, account } = useStore();
  const [stars, setStars] = useState<number | null>(null);
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState(false);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true); setProblem("");
    try {
      await actions.backend.feedback({ stars, text: String(form.get("said") ?? "").trim(), email: String(form.get("from") ?? "").trim(), page: stage });
      setDone(true); setStars(null);
    } catch (error) { setProblem((error as Error).message); }
    setBusy(false);
  };
  return (
    <>
      <button id="feedback" className="link" onClick={() => { setDone(false); setProblem(""); setOpen(true); box.current?.showModal(); }}>Give feedback</button>
      <dialog ref={box} aria-labelledby="feedback-title" onClose={() => setOpen(false)} onClick={(e) => e.target === box.current && box.current.close()}>
        {open && <div>
          <h2 id="feedback-title">{done ? "Thank you" : "What do you think?"}</h2>
          {done ? <p role="status">Your feedback was sent. Every message is read.</p> : (
            <form className="edit" onSubmit={(e) => void send(e)}>
              <fieldset className="stars"><legend>How useful is Whydown?</legend>
                {[1, 2, 3, 4, 5].map((n) => (
                  <label key={n} className={stars !== null && n <= stars ? "on" : ""}><input type="radio" name="stars" value={n} checked={stars === n} onChange={() => setStars(n)} /><span className="hidden">{n} of 5 stars</span><span aria-hidden>★</span></label>
                ))}
              </fieldset>
              <label htmlFor="said">What worked, and what did not?<textarea id="said" name="said" rows={4} maxLength={2000} /></label>
              {!account?.signed_in && <label htmlFor="from">Your email, if you would like a reply (optional)<input id="from" name="from" type="email" maxLength={200} /></label>}
              {problem && <p role="alert">{problem}</p>}
              <button className="main" disabled={busy}>Send feedback</button>
            </form>
          )}
          <button onClick={() => box.current?.close()}>Close</button>
        </div>}
      </dialog>
    </>
  );
}
