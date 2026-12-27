import { useFrame } from "@react-three/fiber";
import { useMemo, useRef, type ReactNode } from "react";
import { Color, DoubleSide, type Group, MeshStandardMaterial } from "three";

type V3 = [number, number, number];
interface Paint { main: MeshStandardMaterial; detail: MeshStandardMaterial }

const Box = ({ s, p, r, m }: { s: V3; p: V3; r?: V3; m: MeshStandardMaterial }) => (
  <mesh position={p} rotation={r} material={m} castShadow receiveShadow><boxGeometry args={s} /></mesh>
);
const Tube = ({ a, p, r, m }: { a: [number, number, number, number?]; p: V3; r?: V3; m: MeshStandardMaterial }) => (
  <mesh position={p} rotation={r} material={m} castShadow receiveShadow>
    <cylinderGeometry args={[a[0], a[1], a[2], a[3] ?? 28]} />
  </mesh>
);
const HALF = Math.PI / 2;

const Records = ({ main, detail }: Paint) => (
  <>
    {[0.32, 0.84, 1.36].map((y) => <Tube key={y} a={[0.72, 0.72, 0.42]} p={[0, y, 0]} m={main} />)}
    {[0.58, 1.1].map((y) => <Tube key={y} a={[0.64, 0.64, 0.12]} p={[0, y, 0]} m={detail} />)}
  </>
);

/** Simple shapes that anyone can recognise. Each stands on the table at y = 0. */
const SHAPES: Record<string, (paint: Paint) => ReactNode> = {
  website: ({ main, detail }) => (
    <>
      <Box s={[1.5, 1.3, 1.9]} p={[0, 0.65, 0]} m={main} />
      <Box s={[0.7, 0.08, 2.1]} p={[0.95, 1.12, 0]} r={[0, 0, -0.38]} m={detail} />
      <Box s={[0.06, 0.8, 0.45]} p={[0.77, 0.4, 0.5]} m={detail} />
      <Box s={[0.06, 0.5, 0.85]} p={[0.77, 0.58, -0.35]} m={detail} />
    </>
  ),
  gateway: ({ main, detail }) => (
    <>
      <Box s={[0.42, 1.7, 0.42]} p={[0, 0.85, -0.8]} m={main} />
      <Box s={[0.42, 1.7, 0.42]} p={[0, 0.85, 0.8]} m={main} />
      <Box s={[0.5, 0.36, 2.3]} p={[0, 1.88, 0]} m={main} />
      <Box s={[0.1, 1.5, 0.6]} p={[0.2, 0.75, -0.34]} r={[0, 0.7, 0]} m={detail} />
    </>
  ),
  search: ({ main, detail }) => (
    <group position={[0, 1.05, 0]} rotation={[0, 0.75, 0]}>
      <mesh position={[0.1, 0.25, 0]} material={main} castShadow><torusGeometry args={[0.55, 0.13, 16, 40]} /></mesh>
      <Tube a={[0.13, 0.13, 0.95]} p={[-0.55, -0.55, 0]} r={[0, 0, -0.8]} m={detail} />
    </group>
  ),
  shelf: ({ main, detail }) => (
    <>
      {[-0.95, 0.95].map((z) => <Box key={z} s={[0.6, 1.6, 0.1]} p={[0, 0.8, z]} m={main} />)}
      {[0.08, 0.62, 1.16, 1.6].map((y) => <Box key={y} s={[0.6, 0.08, 1.9]} p={[0, y, 0]} m={main} />)}
      {([[0.3, -0.6], [0.3, 0.1], [0.84, -0.3], [0.84, 0.55], [1.36, -0.55], [1.36, 0.3]] as const).map(([y, z]) => (
        <Box key={`${y}${z}`} s={[0.4, 0.34, 0.42]} p={[0.02, y + 0.02, z]} m={detail} />
      ))}
    </>
  ),
  sign: ({ main, detail }) => (
    <group rotation={[0, -0.8, 0]}>
      <Tube a={[0.09, 0.09, 1.9]} p={[0, 0.95, 0]} m={detail} />
      <Box s={[0.12, 0.42, 1.3]} p={[0.08, 1.6, 0.25]} r={[0, 0.2, 0]} m={main} />
      <Box s={[0.12, 0.42, 1.1]} p={[0.08, 1.05, -0.2]} r={[0, -0.25, 0]} m={main} />
    </group>
  ),
  cart: ({ main, detail }) => (
    <>
      <mesh position={[0, 0.85, 0]} rotation={[0, Math.PI / 4, 0]} material={main} castShadow receiveShadow>
        <cylinderGeometry args={[0.95, 0.7, 0.75, 4, 1, true]} />
      </mesh>
      <Box s={[0.95, 0.06, 0.95]} p={[0, 0.5, 0]} m={main} />
      <Box s={[0.09, 0.09, 1.2]} p={[-0.85, 1.35, 0]} m={detail} />
      {[[-0.4, -0.4], [-0.4, 0.4], [0.4, -0.4], [0.4, 0.4]].map(([x, z]) => (
        <Tube key={`${x}${z}`} a={[0.15, 0.15, 0.1]} p={[x!, 0.15, z!]} r={[HALF, 0, 0]} m={detail} />
      ))}
    </>
  ),
  checkout: ({ main, detail }) => (
    <>
      <Box s={[0.95, 0.95, 2]} p={[0, 0.48, 0]} m={main} />
      <Box s={[0.6, 0.32, 0.6]} p={[0, 1.1, -0.4]} m={detail} />
      <Box s={[0.08, 0.42, 0.6]} p={[0.05, 1.45, -0.4]} r={[0, 0, 0.3]} m={main} />
    </>
  ),
  payment: ({ main, detail }) => (
    <group rotation={[0, 0.3, 0]}>
      <Box s={[1.35, 0.3, 0.9]} p={[0, 0.42, 0]} r={[0, 0, 0.32]} m={main} />
      <Box s={[0.45, 0.06, 0.66]} p={[0.36, 0.72, 0]} r={[0, 0, 0.32]} m={detail} />
      <Box s={[0.8, 0.05, 0.62]} p={[-0.85, 0.28, 0]} r={[0, 0, 0.32]} m={detail} />
    </group>
  ),
  stock: ({ main, detail }) => (
    <>
      {([[0, 0.4, -0.5, 0.05], [0.05, 0.4, 0.5, -0.12], [0, 1.18, -0.05, 0.3]] as const).map(([x, y, z, turn]) => (
        <group key={`${y}${z}`} position={[x, y, z]} rotation={[0, turn, 0]}>
          <Box s={[0.85, 0.76, 0.85]} p={[0, 0, 0]} m={main} />
          <Box s={[0.87, 0.78, 0.14]} p={[0, 0, 0]} m={detail} />
        </group>
      ))}
    </>
  ),
  delivery: ({ main, detail }) => (
    <>
      <Box s={[1.3, 1.05, 0.95]} p={[-0.3, 0.85, 0]} m={main} />
      <Box s={[0.6, 0.72, 0.9]} p={[0.72, 0.68, 0]} m={main} />
      <Box s={[0.08, 0.32, 0.72]} p={[1.0, 0.82, 0]} m={detail} />
      {[[-0.6, 0.45], [0.65, 0.45], [-0.6, -0.45], [0.65, -0.45]].map(([x, z]) => (
        <Tube key={`${x}${z}`} a={[0.24, 0.24, 0.16]} p={[x!, 0.24, z!]} r={[HALF, 0, 0]} m={detail} />
      ))}
    </>
  ),
  message: ({ main, detail }) => (
    <group position={[0, 0.72, 0]} rotation={[0, -0.75, 0]}>
      <Box s={[0.16, 1.05, 1.6]} p={[0, 0, 0]} m={main} />
      <Box s={[0.05, 0.08, 1.0]} p={[0.1, 0.2, 0.38]} r={[-0.6, 0, 0]} m={detail} />
      <Box s={[0.05, 0.08, 1.0]} p={[0.1, 0.2, -0.38]} r={[0.6, 0, 0]} m={detail} />
    </group>
  ),
  database: Records,
  service: ({ main, detail }) => (
    <>
      <Box s={[1.35, 1.25, 1.35]} p={[0, 0.63, 0]} m={main} />
      {[0.42, 0.86].map((y) => <Box key={y} s={[1.39, 0.12, 1.0]} p={[0.01, y, 0]} m={detail} />)}
      {[0.42, 0.86].map((y) => <Box key={`f${y}`} s={[1.0, 0.12, 1.39]} p={[0, y, 0.01]} m={detail} />)}
    </>
  ),
  queue: ({ main, detail }) => (
    <>
      <Box s={[0.85, 0.22, 2.1]} p={[0, 0.3, 0]} m={detail} />
      {[-0.68, 0, 0.68].map((z) => <Box key={z} s={[0.55, 0.5, 0.48]} p={[0, 0.67, z]} m={main} />)}
      {[-0.8, 0.8].map((z) => <Box key={z} s={[0.6, 0.2, 0.14]} p={[0, 0.1, z]} m={main} />)}
    </>
  ),
  login: ({ main, detail }) => (
    <group rotation={[0, -0.75, 0]}>
      <Box s={[0.5, 0.95, 1.25]} p={[0, 0.48, 0]} m={main} />
      <mesh position={[0, 1.0, 0]} rotation={[0, HALF, 0]} material={detail} castShadow><torusGeometry args={[0.4, 0.1, 14, 28, Math.PI]} /></mesh>
      <Tube a={[0.13, 0.13, 0.08]} p={[0.26, 0.55, 0]} r={[0, 0, HALF]} m={detail} />
      <Box s={[0.08, 0.3, 0.1]} p={[0.26, 0.38, 0]} m={detail} />
    </group>
  ),
  calendar: ({ main, detail }) => (
    <group rotation={[0, -0.75, 0]}>
      <Box s={[0.28, 1.4, 1.55]} p={[0, 0.78, 0]} r={[0, 0, 0.12]} m={main} />
      <Box s={[0.31, 0.3, 1.57]} p={[-0.06, 1.34, 0]} r={[0, 0, 0.12]} m={detail} />
      {[0.42, 0.78].flatMap((y) => [-0.45, 0, 0.45].map((z) => (
        <Box key={`${y}${z}`} s={[0.06, 0.2, 0.26]} p={[0.19 - (y - 0.4) * 0.12, y, z]} r={[0, 0, 0.12]} m={detail} />
      )))}
    </group>
  ),
  video: ({ main, detail }) => (
    <group rotation={[0, -0.75, 0]}>
      <Box s={[0.16, 1.05, 1.8]} p={[0, 1.02, 0]} m={main} />
      <Box s={[0.05, 0.85, 1.6]} p={[0.08, 1.02, 0]} m={detail} />
      <mesh position={[0.13, 1.02, 0]} rotation={[HALF, 0, 0]} material={main}><cylinderGeometry args={[0.26, 0.26, 0.06, 3]} /></mesh>
      <Box s={[0.12, 0.5, 0.2]} p={[0, 0.28, 0]} m={main} />
      <Box s={[0.6, 0.08, 0.9]} p={[0, 0.04, 0]} m={main} />
    </group>
  ),
  files: ({ main, detail }) => (
    <>
      <Box s={[1.05, 1.6, 1.15]} p={[0, 0.8, 0]} m={main} />
      {[0.32, 0.8, 1.28].map((y) => <Box key={y} s={[0.06, 0.38, 0.95]} p={[0.53, y, 0]} m={detail} />)}
      {[0.32, 0.8, 1.28].map((y) => <Box key={`f${y}`} s={[0.85, 0.38, 0.06]} p={[0, y, 0.58]} m={detail} />)}
    </>
  ),
  memory: ({ main, detail }) => (
    <>
      <Box s={[1.25, 0.34, 1.25]} p={[0, 0.36, 0]} m={main} />
      <Box s={[0.6, 0.08, 0.6]} p={[0, 0.56, 0]} m={detail} />
      {[-0.42, 0, 0.42].flatMap((o) => [
        <Box key={`a${o}`} s={[1.65, 0.08, 0.13]} p={[0, 0.22, o]} m={detail} />,
        <Box key={`b${o}`} s={[0.13, 0.08, 1.65]} p={[o, 0.22, 0]} m={detail} />,
      ])}
    </>
  ),
  partner: ({ main, detail }) => (
    <>
      <Box s={[1.5, 0.16, 1.9]} p={[0, 0.08, 0]} m={main} />
      {[-0.7, -0.24, 0.24, 0.7].map((z) => <Tube key={z} a={[0.13, 0.13, 0.95]} p={[0.45, 0.63, z]} m={main} />)}
      <Box s={[0.75, 0.95, 1.6]} p={[-0.25, 0.63, 0]} m={detail} />
      <Box s={[1.5, 0.14, 1.9]} p={[0, 1.17, 0]} m={main} />
      <mesh position={[0, 1.45, 0]} rotation={[HALF, 0, HALF]} scale={[1.08, 1, 0.5]} material={main} castShadow>
        <cylinderGeometry args={[0.85, 0.85, 1.45, 3]} />
      </mesh>
    </>
  ),
};

interface Props {
  kind: string; at: readonly [number, number]; main: string; detail: string; raised: boolean; still: boolean;
  onPick: () => void;
}

export function Piece({ kind, at, main, detail, raised, still, onPick }: Props) {
  const group = useRef<Group>(null);
  const paint = useMemo<Paint>(() => ({
    main: new MeshStandardMaterial({ color: main, roughness: 0.92, side: DoubleSide }),
    detail: new MeshStandardMaterial({ color: detail, roughness: 0.92 }),
    // Colours after the first are eased in below, so the materials are made once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), []);
  const target = useMemo(() => ({ main: new Color(main), detail: new Color(detail) }), [main, detail]);

  useFrame(({ invalidate }, delta) => {
    const ease = still ? 1 : 1 - Math.exp(-delta * 6);
    paint.main.color.lerp(target.main, ease);
    paint.detail.color.lerp(target.detail, ease);
    const g = group.current;
    if (!g) return;
    const y = raised ? 0.7 : 0.1;
    g.position.y += (y - g.position.y) * ease;
    if (!still && Math.abs(y - g.position.y) > 0.001) invalidate();
  });

  return (
    <group position={[at[0], 0, at[1]]} onClick={(e) => { e.stopPropagation(); onPick(); }}>
      <Box s={[2.3, 0.1, 2.3]} p={[0, 0.05, 0]} m={paint.main} />
      <group ref={group} position={[0, 0.1, 0]}>{(SHAPES[kind] ?? SHAPES.service)!(paint)}</group>
    </group>
  );
}
