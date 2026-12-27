import { useEffect, useState } from "react";
import type { Actions } from "../store";
import type { AboutSite } from "../types";

/** Plain words about what happens to people's data. The facts come from this server's own settings. */
export function LegalPage({ actions }: { actions: Actions }) {
  const [site, setSite] = useState<AboutSite | null>(null);
  useEffect(() => { actions.backend.about().then(setSite, () => undefined); }, [actions]);
  const who = site?.operator || "the person who runs this site", mail = site?.contact;
  const reach = mail ? <a href={`mailto:${mail}`}>{mail}</a> : "the person who gave you this address";
  return (
    <>
      <h1>Privacy and terms</h1>
      <p>Whydown on this site is run by {who}. Questions go to {reach}.</p>
      <section><h2>What is kept</h2>
        <ul className="clues">
          <li>If you make an account: your name, email address and a scrambled form of your password that nobody can read back.</li>
          <li>When you sign in: the time, and the kind of browser, such as “Safari on Mac”. You can see this list on your account page.</li>
          <li>The monitoring data you upload or connect, and the answers made from it.</li>
          <li>One line of sums per part and hour, such as how many requests failed. This is what the long charts show.</li>
          <li>Your conversations with the assistant. Only you can open them.</li>
          <li>Feedback you send, with your email only if you add it or are signed in.</li>
        </ul>
      </section>
      <section><h2>What it is used for</h2>
        <p>Only to run Whydown for you. It is not sold, not used for advertising, and not used to train AI. {site?.ai ? "An AI model from an outside provider helps with answers here, so short clues from your logs are sent to it. Common passwords, keys, emails and card numbers are removed first, but not every secret can be recognised." : "No AI provider receives your data."}</p>
      </section>
      <section><h2>How long</h2>
        <p>Your data and investigations are deleted after {site?.keep_days ?? 30} days, the hourly sums after {site?.trend_days ?? 90} days, and past answers and conversations after {site?.memory_days ?? 365} days. The owner of a workspace can download or delete everything at any time. Copies in backups disappear when old backups are removed, after about two weeks.</p>
      </section>
      <section><h2>Cookies</h2><p>One cookie keeps you signed in. There is no tracking. Small settings, such as the width of the text, stay in your browser.</p></section>
      <section><h2>What you agree to</h2>
        <ul className="clues">
          <li>Only add data you are allowed to share. Please leave out customer names, passwords and health or payment details.</li>
          <li>Whydown is new and can be wrong. Read the clues, and let a person decide before changing anything.</li>
          <li>It is offered as it is, without a promise that it is always available or right.</li>
          <li>Do not use it to attack or overload other systems. Accounts that do may be closed.</li>
        </ul>
      </section>
      <button id="back" className="main" onClick={actions.home}>Back to the overview</button>
    </>
  );
}
