import { useRef } from "react";
import { CODE } from "../store";

const STEPS = [
  ["Learn what is normal", "It takes the middle value of a healthy time and compares it with now. Stock room went from 0% failed requests to 100%."],
  ["Find when it started", "The first moment that three readings in a row are clearly off. One odd reading does not count."],
  ["Follow the trouble to its source", "Website fails because Front door fails, which fails because Checkout fails, which fails because Stock room fails. The first three are victims."],
  ["Score the suspects", "Every clue has a fixed weight. The database got 7 points and Stock room 6, so the database looks guilty."],
  ["Tell cause from effect", "Stock room was updated at minute 4.9. The database was full at 5.2. Stock room is what filled it, so the update is the cause."],
] as const;

/** What this is, which problem it solves, and how. For people who have never seen it. */
export function About({ recorded }: { recorded: boolean }) {
  const box = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const open = () => {
    box.current?.showModal();
    title.current?.focus(); // else the browser jumps to the first link, halfway down
  };
  return (
    <>
      <section className="what" aria-label="What this is">
        <p><strong>The problem:</strong> when a website breaks, many alarms go off, but usually one part started it.</p>
        <p><strong>What this does:</strong> it finds that part and explains it, with maths and rules. No AI needed.</p>
      </section>
      <button id="about" onClick={open}>How it works</button>
      <dialog ref={box} aria-labelledby="about-title" onClick={(e) => e.target === box.current && box.current.close()}>
        <div>
          <h2 id="about-title" ref={title} tabIndex={-1}>How Whydown finds the cause</h2>
          <p>When a website breaks, dozens of alarms go off at once. Teams lose time repairing the part that shouts loudest, which is often only a victim. Whydown looks for the part where the trouble began.</p>
          <h3>Five steps, without AI</h3>
          <p>The numbers are from a real outage of our test shop. It is the first example, “Orders fail and the shelf is empty”.</p>
          <ol className="method">{STEPS.map(([title, text]) => <li key={title}><strong>{title}</strong><span>{text}</span></li>)}</ol>
          <p>The formulas and all the numbers are in the <a href={`${CODE}#how-it-finds-the-cause-without-ai`} target="_blank" rel="noreferrer">README on GitHub</a>.</p>
          <h3>What you see here</h3>
          <p>{recorded ? "This demo replays investigations recorded from the real program. " : "An AI model can be added in the settings. Every clue it quotes is checked, and made-up answers are rejected. "}Fernhollow Market is a small shop we really ran and broke on purpose. The other companies are simulated, and no real customer is involved.</p>
          <h3>How far to trust it</h3>
          <p>It has not been measured on a real company yet, so read the clues before you act. The weights were set by hand and tested on practice outages. “Strong evidence” means clues of at least two kinds agree. It is not a promise.</p>
          <button className="main" onClick={() => box.current?.close()}>Close</button>
        </div>
      </dialog>
    </>
  );
}
