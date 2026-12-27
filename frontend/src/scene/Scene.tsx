import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Component, useEffect, useMemo, useRef, type ReactNode, type RefObject } from "react";
import {
  Color, type InstancedMesh, type Mesh, type MeshBasicMaterial, Object3D, OrthographicCamera, Vector3,
} from "three";
import type { Call, Health, Service } from "../types";
import { along, type Places, route, type Point } from "./layout";
import { Piece } from "./Piece";
import type { Palette } from "./palette";

export type Look = "well" | "failing" | "slow" | "cause" | "victim";
export interface SceneProps {
  services: Service[]; calls: Call[]; places: Places; looks: Record<string, Look>; health: Record<string, Health>;
  pointer: string | null; palette: Palette; still: boolean; labels: RefObject<Map<string, HTMLElement>>;
  onPick: (id: string) => void;
  zoom?: number; // 1 is the whole map
}

const paintFor = (look: Look, p: Palette): [string, string] => ({
  well: [p.clay, p.clayDetail], failing: [p.bad, p.badDetail], slow: [p.slow, p.slowDetail],
  cause: [p.bad, p.badDetail], victim: [p.victim, p.victimDetail],
} as const satisfies Record<Look, readonly [string, string]>)[look] as [string, string];

/** Keeps every part in view at any screen shape, and lets people turn the table by dragging. */
function Camera({ labels, still, places, zoom = 1 }: Pick<SceneProps, "labels" | "still" | "places" | "zoom">) {
  const { gl, size, camera, invalidate } = useThree();
  const turn = useRef({ now: 0, goal: 0 });
  const pan = useRef({ x: 0, y: 0 });
  const close = useRef(zoom);
  useEffect(() => { close.current = zoom; if (zoom === 1) pan.current = { x: 0, y: 0 }; invalidate(); }, [zoom, invalidate]);

  useEffect(() => {
    const el = gl.domElement;
    let from: number | null = null, fromY = 0, start = 0, at = pan.current;
    const down = (e: PointerEvent) => { from = e.clientX; fromY = e.clientY; start = turn.current.goal; at = pan.current; };
    const move = (e: PointerEvent) => {
      if (from === null) return;
      if (close.current > 1) { // up close, dragging moves the map instead of turning it
        pan.current = { x: at.x - (e.clientX - from), y: at.y + (e.clientY - fromY) };
        invalidate();
        return;
      }
      turn.current.goal = Math.max(-0.6, Math.min(0.6, start - (e.clientX - from) * 0.004));
      invalidate();
    };
    const up = () => { from = null; };
    el.addEventListener("pointerdown", down);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    return () => {
      el.removeEventListener("pointerdown", down);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
    };
  }, [gl, invalidate]);

  const v = useMemo(() => new Vector3(), []);
  useFrame((_, delta) => {
    if (!(camera instanceof OrthographicCamera)) return;
    const t = turn.current;
    t.now += (t.goal - t.now) * (still ? 1 : 1 - Math.exp(-delta * 8));
    const wide = size.width > size.height * 0.9;
    // On tall screens the table is turned so its long side runs down the screen.
    const angle = (wide ? 0.5 : 1.02) + t.now;
    camera.position.set(Math.sin(angle) * 60, wide ? 51 : 57, Math.cos(angle) * 60);
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();
    let left = Infinity, right = -Infinity, low = Infinity, high = -Infinity;
    for (const [x, z] of Object.values(places)) {
      for (const y of [0, 2.6]) {
        v.set(x, y, z).applyMatrix4(camera.matrixWorldInverse);
        left = Math.min(left, v.x); right = Math.max(right, v.x);
        low = Math.min(low, v.y); high = Math.max(high, v.y);
      }
    }
    camera.zoom = Math.min(size.width / (right - left + 8.5), size.height / (high - low + 3.6)) * close.current;
    const cx = (left + right) / 2 + 1.9 + pan.current.x / camera.zoom, cy = (low + high) / 2 - 0.2 + pan.current.y / camera.zoom;
    // Three.js applies zoom around the middle of the frame, so the middle itself is not scaled.
    camera.left = cx - size.width / 2; camera.right = cx + size.width / 2;
    camera.top = cy + size.height / 2; camera.bottom = cy - size.height / 2;
    camera.updateProjectionMatrix();
    for (const [id, el] of labels.current ?? []) {
      const at = places[id];
      if (!at) continue;
      v.set(at[0] + 1.28, 0, at[1] + 0.35).project(camera); // beside its own plate, clear of the next one
      el.style.transform = `translate(${((v.x + 1) / 2) * size.width}px, ${((1 - v.y) / 2) * size.height}px) translate(2px, -30%)`;
    }
    if (Math.abs(t.goal - t.now) > 0.001) invalidate();
  });
  return null;
}

function Paths({ calls, looks, palette, places }: Pick<SceneProps, "calls" | "looks" | "palette" | "places">) {
  return calls.map((call) => {
    const path = route(call, places), bad = looks[call.callee] !== "well" && looks[call.caller] !== "well";
    return path.slice(1).map((to, i) => {
      const from = path[i]!;
      const dx = to[0] - from[0], dz = to[1] - from[1];
      return (
        <mesh key={`${call.caller}${call.callee}${i}`} position={[(from[0] + to[0]) / 2, bad ? 0.014 : 0.01, (from[1] + to[1]) / 2]}>
          <boxGeometry args={[Math.abs(dx) + 0.12, 0.01, Math.abs(dz) + 0.12]} />
          <meshBasicMaterial color={bad ? palette.pathBad : palette.path} />
        </mesh>
      );
    });
  });
}

/** Small beads for requests moving through the shop. They thin out and slow down where it hurts. */
function Requests({ calls, looks, palette, places }: Pick<SceneProps, "calls" | "looks" | "palette" | "places">) {
  const mesh = useRef<InstancedMesh>(null);
  const PER_CALL = 2;
  const paths = useMemo(() => calls.map((c) => route(c, places)), [calls, places]);
  const shares = useRef<number[]>([]);
  const temp = useMemo(() => ({ o: new Object3D(), c: new Color() }), []);
  useFrame((_, delta) => {
    const m = mesh.current;
    if (!m) return;
    calls.forEach((call, i) => {
      const bad = looks[call.callee] !== "well" && looks[call.caller] !== "well";
      for (let n = 0; n < PER_CALL; n++) {
        const k = i * PER_CALL + n;
        const share = ((shares.current[k] ?? n / PER_CALL + (i % 5) * 0.07) + Math.min(delta, 0.1) * (bad ? 0.07 : 0.2)) % 1;
        shares.current[k] = share;
        const [x, z] = along(paths[i] as Point[], share);
        temp.o.position.set(x, 0.12, z);
        temp.o.updateMatrix();
        m.setMatrixAt(k, temp.o.matrix);
        m.setColorAt(k, temp.c.set(bad ? palette.bad : palette.bead));
      }
    });
    m.instanceMatrix.needsUpdate = true;
    if (m.instanceColor) m.instanceColor.needsUpdate = true;
  });
  return (
    <instancedMesh key={calls.length} ref={mesh} args={[undefined, undefined, calls.length * PER_CALL]} frustumCulled={false}>
      <sphereGeometry args={[0.1, 12, 10]} />
      <meshBasicMaterial />
    </instancedMesh>
  );
}

/** The investigator: a blue frame that moves to whichever part is being checked. */
function Pointer({ at, palette, still }: { at: Point | null; palette: Palette; still: boolean }) {
  const mesh = useRef<Mesh>(null);
  useFrame(({ invalidate }, delta) => {
    const m = mesh.current;
    if (!m) return;
    const ease = still ? 1 : 1 - Math.exp(-delta * 7);
    const material = m.material as MeshBasicMaterial;
    material.opacity += ((at ? 1 : 0) - material.opacity) * ease;
    if (at) { m.position.x += (at[0] - m.position.x) * ease; m.position.z += (at[1] - m.position.z) * ease; }
    if (material.opacity > 0.01 && material.opacity < 0.99) invalidate();
  });
  return (
    <mesh ref={mesh} position={[-9.6, 0.03, 0]} rotation={[-Math.PI / 2, 0, Math.PI / 4]}>
      <ringGeometry args={[1.86, 2.06, 4]} />
      <meshBasicMaterial color={palette.pointer} transparent opacity={0} />
    </mesh>
  );
}

export function Scene(props: SceneProps) {
  const { services, looks, palette, still, onPick, pointer, places } = props;
  const reach = Math.max(18, ...Object.values(places).map(([x, z]) => Math.hypot(x, z) + 6));
  return (
    <Canvas
      orthographic shadows="percentage" flat dpr={[1, 2]} frameloop={still ? "demand" : "always"}
      camera={{ position: [16, 30, 36], near: 1, far: 220 }} gl={{ antialias: true, alpha: true }} aria-hidden
    >
      <hemisphereLight args={["#ffffff", palette.bounce, palette.ambient]} />
      <directionalLight
        position={[-18, 44, 26]} intensity={palette.sun} castShadow shadow-mapSize={[2048, 2048]} shadow-radius={5}
        shadow-camera-left={-reach} shadow-camera-right={reach} shadow-camera-top={reach} shadow-camera-bottom={-reach} shadow-camera-far={140}
        shadow-bias={-0.0006} shadow-normalBias={0.03}
      />
      <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <planeGeometry args={[200, 200]} />
        <shadowMaterial opacity={palette.shadow} />
      </mesh>
      <Paths {...props} />
      {!still && <Requests {...props} />}
      <Pointer at={pointer ? places[pointer] ?? null : null} palette={palette} still={still} />
      {services.map((s) => {
        const at = places[s.id];
        const look = looks[s.id] ?? "well";
        const [main, detail] = paintFor(look, palette);
        return at && (
          <Piece key={`${s.id} ${s.kind}`} kind={s.kind} at={at} main={main} detail={detail} raised={look === "cause"} still={still} onPick={() => onPick(s.id)} />
        );
      })}
      <Camera {...props} />
    </Canvas>
  );
}

/** Old devices without 3D still get everything: the labels and the panel carry all the information. */
export class SceneGuard extends Component<{ children: ReactNode; onFail: () => void }, { failed: boolean }> {
  override state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  override componentDidCatch() { this.props.onFail(); }
  override render() { return this.state.failed ? null : this.props.children; }
}
