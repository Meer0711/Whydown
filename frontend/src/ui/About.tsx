import { useRef } from "react";

export function About({ recorded }: { recorded: boolean }) {
  const box = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button id="about" className="link" onClick={() => box.current?.showModal()}>About</button>
      <dialog ref={box} aria-labelledby="about-title" onClick={(e) => e.target === box.current && box.current.close()}>
        <div>
          <h2 id="about-title">What you are looking at</h2>
          <p>When a website breaks, dozens of alarms go off, but usually only one part is truly at fault. Whydown checks the parts one by one and explains the cause in plain English.</p>
          <p>The practice shop and the example companies are made up. No real customer or bank is involved. Bring your own data and the map redraws itself to match your company.</p>
          <h3>Who is doing the thinking</h3>
          <p>{recorded
            ? "This page replays investigations recorded from the real program, using its built-in rules. The full version can use an AI model instead, and checks that every clue the AI quotes really exists."
            : "By default, a set of built-in rules. Add an AI model in the settings to use that instead. Every clue it quotes is checked, and made-up answers are rejected."}</p>
          <h3>How far to trust it</h3>
          <p>We built a small shop with its own database, broke it in eight different ways, and checked every answer against the true cause. It has not been measured on a real company yet, so read the clues before you act. “Strong evidence” means clues of at least two kinds agree. It is not a promise.</p>
          <button className="main" onClick={() => box.current?.close()}>Close</button>
        </div>
      </dialog>
    </>
  );
}
