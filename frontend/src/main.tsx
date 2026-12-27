import "@fontsource-variable/geist/index.css";
import { Component, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Backend } from "./api";
import { App } from "./App";
import "./styles.css";

async function backend(): Promise<Backend> {
  const api = await import("./api");
  if (import.meta.env.MODE !== "demo") return api.liveBackend;
  const { default: recording } = await import("./demo/recorded.json");
  return api.recordedBackend(recording as unknown as Parameters<typeof api.recordedBackend>[0]);
}

/** If a screen breaks, say so and offer a way on, instead of leaving an empty page. */
class Guard extends Component<{ children: ReactNode }, { broken: boolean }> {
  override state = { broken: false };
  static getDerivedStateFromError() { return { broken: true }; }
  override render() {
    return this.state.broken
      ? <main className="page"><div className="panel" role="alert"><h1>This page stopped working</h1><p>Your data is safe on the server. Load the page again to carry on.</p><button className="main" onClick={() => location.assign(location.pathname)}>Load it again</button></div></main>
      : this.props.children;
  }
}

const root = createRoot(document.getElementById("root")!);
void backend().then((b) => root.render(<Guard><App backend={b} /></Guard>));
