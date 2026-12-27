import { type FormEvent, useEffect, useState } from "react";
import { type Actions, useStore } from "../store";
import type { Activity, Device, GivenFeedback, Person, Role } from "../types";

const ROLES: Record<Role, string> = {
  viewer: "Can look and ask", editor: "Can also add data and investigate", owner: "Can also manage people",
};
const field = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

export function AccountPage({ actions }: { actions: Actions }) {
  const account = useStore((s) => s.account);
  if (!account?.accounts) return (
    <>
      <h1>No sign-in needed</h1>
      <p>Accounts are turned off here, so anyone who can open this page can use it. The person who runs Whydown can turn them on.</p>
      <button className="main" onClick={actions.home}>Back to the overview</button>
    </>
  );
  return account.signed_in ? <Workspace actions={actions} /> : <SignIn actions={actions} />;
}

type Mode = "login" | "fresh" | "forgot";

function SignIn({ actions }: { actions: Actions }) {
  const { account, entry, busy, newcomer } = useStore();
  const token = (purpose: string) => (entry?.purpose === purpose ? entry.token : "");
  const invite = token("join"), start = token("start"), reset = token("reset");
  const [mode, setMode] = useState<Mode>(invite || start || (newcomer && account?.open) || (account?.setup && !account.open) ? "fresh" : "login");
  const [said, setSaid] = useState("");
  const fresh = mode === "fresh" && !reset, forgot = mode === "forgot" && !reset, login = mode === "login" && !reset;
  const go = (next: Mode) => { setSaid(""); setMode(next); };
  if (account?.check_email) return (
    <>
      <h1>Check your email</h1>
      <p>We sent you a link. Open it to finish. It can take a few minutes, and it may land in your spam folder.</p>
      <p className="quiet">Nothing arrived? Sign in with your email and password, and we send a new link.</p>
      <button className="main" onClick={() => { useStore.setState({ account: { ...account, check_email: false } }); go("login"); }}>Back to sign in</button>
    </>
  );
  if (entry?.purpose === "confirm") return (
    <>
      <h1>Confirming your email</h1>
      <p>{busy ? "One moment." : "This link did not work. Sign in, and we send a new one."}</p>
      {!busy && <button className="main" onClick={() => useStore.setState({ entry: null, problem: null })}>Go to sign in</button>}
    </>
  );
  const send = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget), email = field(form, "email"), password = String(form.get("password"));
    if (reset) void actions.choosePassword(reset, password);
    else if (forgot) actions.backend.account.forgot(email).then((r) => setSaid(r.status), (error: Error) => setSaid(error.message));
    else if (fresh) void actions.join({ email, password, name: field(form, "name"), workspace: field(form, "workspace"), code: field(form, "code"), invite: invite || start });
    else void actions.login(email, password);
  };
  return (
    <>
      <h1>{reset ? "Choose a new password" : forgot ? "Forgot your password?" : login ? "Sign in" : invite ? "Join your team" : account?.open ? "Create your free account" : "Set up your workspace"}</h1>
      <p>{reset ? "All your other devices will be signed out." : forgot ? "Enter your email, and we send you a link." : fresh ? "A workspace keeps your company’s data apart from everyone else’s." : "You need an account to use your own data. The practice shop and the examples are open to everyone."}</p>
      {said && <p role="status" className="note">{said}</p>}
      <form key={mode} className="edit" onSubmit={send}>
        {fresh && !invite && <label htmlFor="workspace">Workspace name<input id="workspace" name="workspace" required maxLength={80} placeholder="Your company" /></label>}
        {fresh && !invite && !start && !account?.open && account?.code && <label htmlFor="code">Setup code<input id="code" name="code" required maxLength={200} autoComplete="off" /></label>}
        {fresh && <label htmlFor="name">Your name<input id="name" name="name" required maxLength={60} autoComplete="name" /></label>}
        {!reset && <label htmlFor="email">Email<input id="email" name="email" type="email" required maxLength={200} autoComplete="username" /></label>}
        {!forgot && (
          <label htmlFor="password">{login ? "Password" : reset ? "New password (at least 10 characters)" : "Password (at least 10 characters)"}
            <input id="password" name="password" type="password" required minLength={login ? undefined : 10} maxLength={200} autoComplete={login ? "current-password" : "new-password"} />
          </label>
        )}
        {fresh && <p className="quiet small-text">By creating an account you agree to the <button type="button" className="link" onClick={() => actions.page("legal")}>privacy and terms</button>.</p>}
        <button id="enter" className="main" disabled={busy}>{reset ? "Save it and sign in" : forgot ? "Send me a link" : fresh ? "Create account" : "Sign in"}</button>
      </form>
      {login && (account?.mail ? <button id="forgot" className="link" onClick={() => go("forgot")}>Forgot your password?</button> : <p className="quiet small-text">Forgot your password? Ask the person who runs this site.</p>)}
      {!reset && !invite && !start && (account?.open || account?.code || account?.setup || !login) && (
        <button className="link" onClick={() => go(login ? "fresh" : "login")}>{!login ? "I already have an account" : account?.open ? "Create a free account" : "Set up a new workspace"}</button>
      )}
      {login && !account?.open && <p className="quiet small-text">New here? Ask for an invitation link.</p>}
      <button id="back" onClick={actions.home}>Back to the overview</button>
    </>
  );
}

/** The host reads what visitors wrote. Other workspaces never see this. */
function GivenFeedbackList({ actions }: { actions: Actions }) {
  const [list, setList] = useState<GivenFeedback[] | null>(null);
  useEffect(() => { actions.backend.readFeedback().then(setList, () => undefined); }, [actions]);
  if (!list) return null;
  const rated = list.filter((f) => f.stars);
  return (
    <details>
      <summary>Feedback from visitors ({list.length})</summary>
      {rated.length > 0 && <p>{(rated.reduce((sum, f) => sum + f.stars!, 0) / rated.length).toFixed(1)} of 5 stars on average, from {rated.length} {rated.length === 1 ? "rating" : "ratings"}.</p>}
      {list.length === 0 && <p className="quiet">None yet.</p>}
      <ul className="clues">{list.map((f, i) => <li key={i}>{f.stars && `${f.stars} of 5. `}{f.text} <small>{f.who || "A visitor"}, {new Date(f.at * 1000).toLocaleString()}</small></li>)}</ul>
    </details>
  );
}

function Leaving({ actions }: { actions: Actions }) {
  const busy = useStore((s) => s.busy);
  return (
    <details>
      <summary>Download or delete your data</summary>
      <p>Download everything this workspace holds as one file.</p>
      <a className="pick plain" href="/api/account/export" download>Download all data</a>
      <p>Deleting removes every person, all data and all answers of this workspace. It cannot be undone.</p>
      <form className="edit" onSubmit={(e) => { e.preventDefault(); void actions.erase(String(new FormData(e.currentTarget).get("again"))); }}>
        <label htmlFor="again">Your password, to be sure<input id="again" name="again" type="password" required autoComplete="current-password" /></label>
        <button id="erase" className="danger" disabled={busy}>Delete this workspace for good</button>
      </form>
    </details>
  );
}

function Workspace({ actions }: { actions: Actions }) {
  const me = useStore((s) => s.account)!;
  const api = actions.backend.account, owner = me.role === "owner";
  const [people, setPeople] = useState<Person[]>([]);
  const [notes, setNotes] = useState<Activity[]>([]);
  const [devices, setDevices] = useState<Device[]>([]);
  const [role, setRole] = useState<Role>("editor");
  const [link, setLink] = useState("");
  const [said, setSaid] = useState("");
  useEffect(() => {
    const failed = (e: Error) => setSaid(e.message);
    api.people().then(setPeople, failed);
    api.devices().then(setDevices, failed);
    if (owner) api.activity().then(setNotes, failed);
  }, [api, owner]);
  const run = async (work: () => Promise<unknown>) => { setSaid(""); try { await work(); } catch (e) { setSaid((e as Error).message); } };
  const change = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget, data = new FormData(form);
    void run(async () => { await api.changePassword(String(data.get("old")), String(data.get("fresh"))); form.reset(); setSaid("Your password is changed. Other devices were signed out."); });
  };
  return (
    <>
      <h1>{me.workspace}</h1>
      <p>You are {me.name}. {ROLES[me.role ?? "viewer"]}.</p>
      {said && <p role="status">{said}</p>}
      <section>
        <h2>People</h2>
        <ul className="people">
          {people.map((p) => (
            <li key={p.id}>
              <span><strong>{p.name}</strong> <small>{p.email}</small></span>
              {owner ? (
                <>
                  <select aria-label={`Role of ${p.name}`} value={p.role} onChange={(e) => void run(async () => setPeople(await api.setRole(p.id, e.target.value as Role)))}>
                    {Object.keys(ROLES).map((r) => <option key={r}>{r}</option>)}
                  </select>
                  <button aria-label={`Remove ${p.name}`} onClick={() => void run(async () => setPeople(await api.remove(p.id)))}>Remove</button>
                </>
              ) : <small>{p.role}</small>}
            </li>
          ))}
        </ul>
      </section>
      {owner && (
        <section>
          <h2>Invite someone</h2>
          <label htmlFor="invite-role">Role
            <select id="invite-role" value={role} onChange={(e) => setRole(e.target.value as Role)}>
              {(Object.keys(ROLES) as Role[]).map((r) => <option key={r} value={r}>{r}: {ROLES[r].toLowerCase()}</option>)}
            </select>
          </label>
          <button id="invite" className="main" onClick={() => void run(async () => setLink((await api.invite(role)).link))}>Make an invitation link</button>
          {link && <label htmlFor="invite-link">Send them this link. It works once, for seven days.<input id="invite-link" readOnly value={link} onFocus={(e) => e.target.select()} /></label>}
        </section>
      )}
      <details>
        <summary>Change your password</summary>
        <form className="edit" onSubmit={change}>
          <label htmlFor="old">Current password<input id="old" name="old" type="password" required autoComplete="current-password" /></label>
          <label htmlFor="fresh">New password<input id="fresh" name="fresh" type="password" required minLength={10} autoComplete="new-password" /></label>
          <button>Change it</button>
        </form>
      </details>
      <details>
        <summary>Where you are signed in</summary>
        <ul className="clues">{devices.map((d) => <li key={d.id}>{d.device || "Unknown device"}{d.here && " (this one)"} <small>since {new Date(d.at * 1000).toLocaleString()}</small></li>)}</ul>
        {devices.length > 1 && <button id="end-devices" onClick={() => void run(async () => { await api.endDevices(); setDevices(await api.devices()); setSaid("All other devices were signed out."); })}>Sign out everywhere else</button>}
      </details>
      {owner && <GivenFeedbackList actions={actions} />}
      {owner && notes.length > 0 && (
        <details>
          <summary>Who did what</summary>
          <ul className="clues">{notes.map((n, i) => <li key={i}>{n.who} {n.what} <small>{new Date(n.at * 1000).toLocaleString()}</small></li>)}</ul>
        </details>
      )}
      {owner && <Leaving actions={actions} />}
      <div className="row">
        <button id="back" className="main" onClick={actions.home}>Done</button>
        <button id="logout" onClick={() => void actions.logout()}>Sign out</button>
      </div>
    </>
  );
}
