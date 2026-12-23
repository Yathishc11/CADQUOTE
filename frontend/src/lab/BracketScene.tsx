import { useMemo, useRef, type RefObject } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import { OrbitControls } from '@react-three/drei';
import * as THREE from 'three';

/** Millimetres to scene units. */
const S = 0.05;

/** The outline of the real sample part (60 x 40 x 12 mm L-bracket). */
const OUTLINE: Array<[number, number]> = [[0, 0], [60, 0], [60, 15], [20, 15], [20, 40], [0, 40]];

function useBracketGeometry() {
  return useMemo(() => {
    const shape = new THREE.Shape();
    OUTLINE.forEach(([x, y], i) => (i === 0 ? shape.moveTo(x * S, y * S) : shape.lineTo(x * S, y * S)));
    shape.closePath();
    const geometry = new THREE.ExtrudeGeometry(shape, { depth: 12 * S, bevelEnabled: false });
    geometry.center();
    return geometry;
  }, []);
}

interface SceneProps {
  mode: 'hero' | 'scroll';
  progress: RefObject<number>;
  reduced: boolean;
  coarse: boolean;
}

function Scene({ mode, progress, reduced, coarse }: SceneProps) {
  const geometry = useBracketGeometry();
  const partEdges = useMemo(() => new THREE.EdgesGeometry(geometry, 25), [geometry]);
  const billet = useMemo(() => new THREE.EdgesGeometry(new THREE.BoxGeometry(66 * S, 46 * S, 18 * S)), []);
  const scanEdges = useMemo(() => new THREE.EdgesGeometry(new THREE.PlaneGeometry(2.7, 2.1)), []);
  // Keeps everything with x <= constant, so raising it "machines" the part into view.
  const plane = useMemo(() => new THREE.Plane(new THREE.Vector3(-1, 0, 0), 3), []);
  const group = useRef<THREE.Group>(null);
  const scan = useRef<THREE.Group>(null);
  const billetMat = useRef<THREE.LineBasicMaterial>(null);

  useFrame((_, dt) => {
    const scrolling = mode === 'scroll';
    const p = scrolling ? progress.current ?? 0 : 1;
    const c = scrolling ? THREE.MathUtils.lerp(-2.3, 2.3, p) : 3;
    plane.constant = c;
    if (scan.current) {
      scan.current.position.x = c;
      scan.current.visible = scrolling && p > 0.002 && p < 0.998;
    }
    if (billetMat.current) billetMat.current.opacity = scrolling ? THREE.MathUtils.lerp(0.95, 0.2, p) : 0.18;
    if (group.current) {
      if (scrolling) group.current.rotation.y = THREE.MathUtils.lerp(-0.7, 0.45, p);
      else if (coarse && !reduced) group.current.rotation.y += dt * 0.35;
    }
  });

  return (
    <>
      <hemisphereLight args={['#bcd7ff', '#0c121a', 0.9]} />
      <directionalLight position={[4, 5, 6]} intensity={2.1} color="#ffe6c4" />
      <directionalLight position={[-5, -2, -3]} intensity={0.9} color="#5be3ff" />
      <group ref={group} rotation={[-0.35, mode === 'scroll' ? -0.7 : 0.6, 0]}>
        <mesh geometry={geometry}>
          <meshStandardMaterial color="#b7c2d3" metalness={0.45} roughness={0.38} clippingPlanes={[plane]} side={THREE.DoubleSide} />
        </mesh>
        <lineSegments geometry={partEdges}>
          <lineBasicMaterial color="#E9EEF5" transparent opacity={0.55} clippingPlanes={[plane]} />
        </lineSegments>
        <lineSegments geometry={billet}>
          <lineBasicMaterial ref={billetMat} color="#5BE3FF" transparent opacity={0.4} />
        </lineSegments>
      </group>
      <group ref={scan}>
        <mesh rotation={[0, Math.PI / 2, 0]}>
          <planeGeometry args={[2.7, 2.1]} />
          <meshBasicMaterial color="#5BE3FF" transparent opacity={0.14} side={THREE.DoubleSide} depthWrite={false} />
        </mesh>
        <lineSegments geometry={scanEdges} rotation={[0, Math.PI / 2, 0]}>
          <lineBasicMaterial color="#5BE3FF" />
        </lineSegments>
      </group>
      {mode === 'hero' && !coarse ? (
        <OrbitControls enableZoom={false} enablePan={false} autoRotate={!reduced} autoRotateSpeed={0.9} minPolarAngle={Math.PI / 3} maxPolarAngle={Math.PI / 1.7} />
      ) : null}
    </>
  );
}

export interface BracketSceneProps extends SceneProps {
  active: boolean;
}

export default function BracketScene({ active, ...rest }: BracketSceneProps) {
  return (
    <Canvas
      dpr={[1, 1.6]}
      camera={{ position: rest.mode === 'scroll' ? [3.6, 2.4, 11.2] : [3.3, 2.3, 8.4], fov: 34 }}
      frameloop={active ? 'always' : 'never'}
      onCreated={({ gl }) => {
        gl.localClippingEnabled = true;
      }}
      style={{ touchAction: 'pan-y' }}
      aria-hidden="true"
    >
      <Scene {...rest} />
    </Canvas>
  );
}
