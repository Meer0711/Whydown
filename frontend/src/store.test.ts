import { arrangeWidgets } from "./ui/Widgets";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { type Backend, recordedBackend } from "./api";
import recording from "./demo/recorded.json";
import { PLACES, along, arrange, route } from "./scene/layout";
import { createActions, diagnosisOf, useStore } from "./store";

const backend = recordedBackend(recording as never);
const pick = (id: string) => recording.shop.scenarios.find((s) => s.id === id)!;

beforeEach(() => { vi.useFakeTimers(); useStore.setState(useStore.getInitialState(), true); });
afterEach(() => vi.useRealTimers());

test("a person can go from problem to answer to fixed", async () => {
  const actions = createActions(backend);
  await actions.load();
  await actions.start(pick("bank-down"));
  expect(useStore.getState().stage).toBe("watching");
  await vi.runAllTimersAsync();
  expect(diagnosisOf(useStore.getState().steps)?.service).toBe("bank");
  await actions.approve();
  expect(useStore.getState().stage).toBe("fixed");
});

test("skipping shows every step once and in order", async () => {
  const actions = createActions(backend);
  await actions.start(pick("stock-leak"));
  actions.skip();
  await vi.runAllTimersAsync();
  const seen = useStore.getState().steps.map((s) => s.seq);
  expect(seen).toEqual(seen.map((_, i) => i + 1));
  expect(useStore.getState().stage).toBe("answer");
});

test("stopping early leaves nothing running", async () => {
  const actions = createActions(backend);
  await actions.start(pick("bank-down"));
  actions.reset();
  await vi.runAllTimersAsync();
  expect(useStore.getState()).toMatchObject({ stage: "choose", steps: [] });
});

test("a server problem is explained, not hidden", async () => {
  const broken: Backend = { ...backend, start: () => Promise.reject(new Error("We are very busy.")) };
  await createActions(broken).start(pick("bank-down"));
  expect(useStore.getState().problem).toBe("We are very busy.");
});

test("every part and path has a place on the table", () => {
  for (const s of recording.shop.services) expect(PLACES[s.id]).toBeDefined();
  for (const c of recording.shop.calls) {
    const path = route(c);
    expect(along(path, 0)).toEqual(PLACES[c.caller]);
    expect(along(path, 1)[0]).toBeCloseTo(PLACES[c.callee]![0]);
  }
});

test("when another worker takes over, old steps are replaced", async () => {
  const steps = recording.runs["bank-down"].steps as never[];
  const restarted: Backend = {
    ...backend,
    follow(_id, onStep, onEnd) { for (const s of [...steps.slice(0, 3), ...steps]) onStep(s); onEnd(); return () => undefined; },
  };
  await createActions(restarted).start(pick("bank-down"));
  await vi.runAllTimersAsync();
  expect(useStore.getState().steps).toHaveLength(steps.length);
});

test("every company map gives each part its own spot, and no path runs through a part", () => {
  for (const { company } of Object.values(recording.companies)) {
    const places = arrange(company.services as never, company.calls);
    const spots = Object.entries(places);
    expect(spots).toHaveLength(company.services.length);
    for (const [i, [, a]] of spots.entries())
      for (const [, b] of spots.slice(i + 1)) expect(Math.hypot(a[0] - b[0], a[1] - b[1])).toBeGreaterThan(3);
    for (const call of company.calls) {
      const path = route(call, places);
      for (let share = 0; share <= 1; share += 0.01) {
        const [x, z] = along(path, share);
        for (const [id, at] of spots)
          if (id !== call.caller && id !== call.callee) expect(Math.max(Math.abs(x - at[0]), Math.abs(z - at[1]))).toBeGreaterThan(1.1);
      }
    }
  }
});

test("parts that call each other in a circle still get a map", () => {
  const ids = ["a", "b", "c"].map((id) => ({ id })) as never;
  const loop = [["a", "b"], ["b", "c"], ["c", "a"]].map(([caller, callee]) => ({ caller, callee, background: false })) as never;
  expect(Object.keys(arrange(ids, loop))).toHaveLength(3);
});

const all = [{ id: "a", size: 2 as const }, { id: "b", size: 1 as const }];
test("the overview adds new boxes and drops ones that no longer exist", () => {
    expect(arrangeWidgets(all, [{ id: "gone", size: 1, hidden: false }, { id: "b", size: 3, hidden: true }, { id: "b", size: 1, hidden: false }]))
      .toEqual([{ id: "b", size: 3, hidden: true }, { id: "a", size: 2, hidden: false }]);
    expect(arrangeWidgets(all, null).map((w) => w.id)).toEqual(["a", "b"]);
  });
