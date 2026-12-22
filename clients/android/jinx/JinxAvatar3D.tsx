/**
 * JinxAvatar3D.tsx — 100% Offline, Air-Gapped React Native 3D Avatar Component
 *
 * Works smoothly at 60 FPS on iOS & Android using `@react-three/fiber/native` + `expo-gl`.
 *
 * Dual-Driver Architecture (Zero Code Changes When Upgrading to Sculpted 1:1 Clone):
 *  - Mode A (High-Poly Sculpted Clone): If the loaded `.glb`/`.vrm` contains ARKit-52
 *    morph targets (`morphTargetDictionary`), facial expressions & lip-sync drive those
 *    blendshapes directly without altering skull/body geometry.
 *  - Mode B (Bundled Baseline Rig): Drives the exact 74-node hierarchy in
 *    `assets/jinx_avatar_rigged.glb` with strict proportion-locking (`scale === [1,1,1]`).
 */

import React, { useEffect, useMemo, useRef, Suspense } from 'react';
import { View, StyleSheet, ViewStyle } from 'react-native';
import { Canvas, useFrame, useThree } from '@react-three/fiber/native';
import { Asset } from 'expo-asset';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';

import {
  AvatarState,
  CameraPreset,
  CAMERA_PRESETS,
  ExpressionId,
  JINX_EXPRESSIONS,
  JINX_GLB_NODES,
  STATE_DEFAULT_EXPRESSION,
} from './jinxAvatarSpec';

export interface JinxAvatar3DProps {
  /** Local require() of your `.glb` file. Defaults to `./assets/jinx_avatar_rigged.glb` */
  modelAsset?: number;
  state?: AvatarState;
  expression?: ExpressionId;
  cameraPreset?: CameraPreset;
  /** Normalized microphone or TTS output amplitude (0..1) for real-time lip-sync */
  audioLevel?: number;
  /** Optional normalized gaze target x/y (-1..1) */
  lookAt?: { x: number; y: number };
  style?: ViewStyle;
  backgroundColor?: string;
}

interface NodeCache {
  byName: Map<string, THREE.Object3D>;
  basePos: Map<string, THREE.Vector3>;
  baseRot: Map<string, THREE.Euler>;
  morphMeshes: Array<THREE.Mesh & { morphTargetDictionary: Record<string, number>; morphTargetInfluences: number[] }>;
  irisMaterials: THREE.MeshStandardMaterial[];
  hasARKitMorphs: boolean;
}

const damp = (curr: number, target: number, lambda: number, dt: number) =>
  THREE.MathUtils.lerp(curr, target, 1 - Math.exp(-lambda * dt));

/** Ensures bone/limb scales remain strictly locked (no stretching or proportion drift). */
function enforceFixedProportions(cache: NodeCache) {
  cache.byName.forEach((node) => {
    if (node.scale.x !== 1 || node.scale.y !== 1 || node.scale.z !== 1) {
      node.scale.set(1, 1, 1);
    }
  });
}

function JinxRigScene({
  modelAsset,
  state = 'IDLE',
  expression,
  cameraPreset = 'threeQuarter',
  audioLevel = 0,
  lookAt,
}: Omit<JinxAvatar3DProps, 'style' | 'backgroundColor'>) {
  const { camera } = useThree();
  const rootGroup = useRef<THREE.Group>(null);
  const sceneRef = useRef<THREE.Object3D | null>(null);
  const cacheRef = useRef<NodeCache | null>(null);
  const timeRef = useRef(0);
  const blinkTimerRef = useRef(2.8);
  const blinkAmountRef = useRef(0);
  const targetLook = useMemo(() => new THREE.Vector3(), []);

  useEffect(() => {
    let disposed = false;

    async function loadLocalGlb() {
      // Uses bundled local asset only — zero network calls (Glass-Wall Airgap safe).
      const mod = modelAsset ?? require('./assets/jinx_avatar_rigged.glb');
      const asset = Asset.fromModule(mod);
      if (!asset.downloaded) {
        await asset.downloadAsync();
      }
      const uri = asset.localUri ?? asset.uri;

      const loader = new GLTFLoader();
      loader.load(
        uri,
        (gltf) => {
          if (disposed || !rootGroup.current) return;

          if (sceneRef.current) {
            rootGroup.current.remove(sceneRef.current);
          }

          const model = gltf.scene;
          const byName = new Map<string, THREE.Object3D>();
          const basePos = new Map<string, THREE.Vector3>();
          const baseRot = new Map<string, THREE.Euler>();
          const morphMeshes: NodeCache['morphMeshes'] = [];
          const irisMaterials: THREE.MeshStandardMaterial[] = [];

          model.traverse((obj) => {
            if (obj.name) {
              byName.set(obj.name, obj);
              basePos.set(obj.name, obj.position.clone());
              baseRot.set(obj.name, obj.rotation.clone());
            }

            if ((obj as THREE.Mesh).isMesh) {
              const mesh = obj as THREE.Mesh;
              mesh.castShadow = true;
              mesh.receiveShadow = true;

              if (mesh.morphTargetDictionary && mesh.morphTargetInfluences) {
                morphMeshes.push(
                  mesh as THREE.Mesh & {
                    morphTargetDictionary: Record<string, number>;
                    morphTargetInfluences: number[];
                  }
                );
              }

              const mat = mesh.material;
              if (
                mat instanceof THREE.MeshStandardMaterial &&
                (mat.name.toLowerCase().includes('iris') ||
                  obj.name.toLowerCase().includes('iris'))
              ) {
                irisMaterials.push(mat);
              }
            }
          });

          const hasARKitMorphs = morphMeshes.some(
            (m) => 'jawOpen' in m.morphTargetDictionary || 'eyeBlinkLeft' in m.morphTargetDictionary
          );

          cacheRef.current = {
            byName,
            basePos,
            baseRot,
            morphMeshes,
            irisMaterials,
            hasARKitMorphs,
          };

          // Ensure initial proportions strictly match reference model
          enforceFixedProportions(cacheRef.current);

          sceneRef.current = model;
          rootGroup.current.add(model);
        },
        undefined,
        (err) => {
          console.warn('[JinxAvatar3D] Failed to load local GLB:', err);
        }
      );
    }

    loadLocalGlb();
    return () => {
      disposed = true;
    };
  }, [modelAsset]);

  useFrame((_, rawDelta) => {
    const dt = Math.min(rawDelta, 0.05);
    timeRef.current += dt;
    const t = timeRef.current;

    // 1. Smooth camera preset transitions
    const preset = CAMERA_PRESETS[cameraPreset];
    camera.position.x = damp(camera.position.x, preset.position[0], 4.5, dt);
    camera.position.y = damp(camera.position.y, preset.position[1], 4.5, dt);
    camera.position.z = damp(camera.position.z, preset.position[2], 4.5, dt);
    targetLook.set(preset.target[0], preset.target[1], preset.target[2]);
    camera.lookAt(targetLook);

    const cache = cacheRef.current;
    if (!cache) return;

    const activeExprId = expression ?? STATE_DEFAULT_EXPRESSION[state];
    const expr = JINX_EXPRESSIONS[activeExprId];

    // 2. Natural blinking
    if (state === 'SLEEPING') {
      blinkAmountRef.current = damp(blinkAmountRef.current, 1.0, 6, dt);
    } else {
      blinkTimerRef.current -= dt;
      if (blinkTimerRef.current <= 0) {
        blinkTimerRef.current = 2.6 + Math.random() * 2.8;
      }
      const inBlink = blinkTimerRef.current < 0.14;
      blinkAmountRef.current = damp(blinkAmountRef.current, inBlink ? 1.0 : 0.0, 22, dt);
    }

    // 3. Breathing & posture kinematics (rotations/small hip bob only — NO bone scaling)
    const pelvis = cache.byName.get(JINX_GLB_NODES.pelvis);
    const spine = cache.byName.get(JINX_GLB_NODES.spine);
    const chest = cache.byName.get(JINX_GLB_NODES.chest);
    const head = cache.byName.get(JINX_GLB_NODES.head);
    const jaw = cache.byName.get(JINX_GLB_NODES.jaw);
    const browL = cache.byName.get(JINX_GLB_NODES.browL);
    const browR = cache.byName.get(JINX_GLB_NODES.browR);
    const eyeL = cache.byName.get(JINX_GLB_NODES.eyeL);
    const eyeR = cache.byName.get(JINX_GLB_NODES.eyeR);

    const breathSpeed = state === 'SLEEPING' ? 1.2 : state === 'EXCITED' ? 3.2 : 1.9;
    const breathAmp = state === 'SLEEPING' ? 0.015 : 0.024;
    const breath = Math.sin(t * breathSpeed);

    if (pelvis) {
      const bp = cache.basePos.get(JINX_GLB_NODES.pelvis)!;
      const crouchY = state === 'SLEEPING' ? -0.18 : state === 'THINKING' ? -0.02 : 0;
      pelvis.position.y = damp(pelvis.position.y, bp.y + crouchY + breath * 0.004, 4, dt);
    }

    if (spine) {
      const br = cache.baseRot.get(JINX_GLB_NODES.spine)!;
      const swayZ = state === 'SLEEPING' ? 0.08 : Math.sin(t * 0.9) * 0.022;
      const tiltX = state === 'LISTENING' ? 0.06 : state === 'SLEEPING' ? 0.25 : 0;
      spine.rotation.x = damp(spine.rotation.x, br.x + tiltX, 4, dt);
      spine.rotation.z = damp(spine.rotation.z, br.z + swayZ, 4, dt);
    }

    if (chest) {
      const br = cache.baseRot.get(JINX_GLB_NODES.chest)!;
      chest.rotation.x = damp(chest.rotation.x, br.x + breath * breathAmp, 6, dt);
    }

    if (head) {
      const br = cache.baseRot.get(JINX_GLB_NODES.head)!;
      const lookYaw = (lookAt?.x ?? 0) * 0.28;
      const lookPitch = (lookAt?.y ?? 0) * 0.16;
      const idleYaw =
        state === 'THINKING'
          ? Math.sin(t * 0.6) * 0.15
          : state === 'SLEEPING'
          ? 0.25
          : Math.sin(t * 0.7) * 0.06;
      const speakBob =
        state === 'SPEAKING' || state === 'LAUGHING'
          ? Math.sin(t * 7.5) * 0.03 * Math.max(0.3, audioLevel)
          : 0;
      head.rotation.y = damp(head.rotation.y, br.y + idleYaw + lookYaw, 6, dt);
      head.rotation.x = damp(head.rotation.x, br.x + lookPitch + speakBob, 6, dt);
    }

    // 4. Twin-braid damped secondary sway
    const braidAmp = state === 'EXCITED' ? 0.08 : state === 'SLEEPING' ? 0.01 : 0.032;
    JINX_GLB_NODES.braidL.forEach((name, idx) => {
      const seg = cache.byName.get(name);
      if (!seg) return;
      const br = cache.baseRot.get(name)!;
      const phase = t * 2.1 - idx * 0.55;
      seg.rotation.z = damp(seg.rotation.z, br.z + Math.sin(phase) * braidAmp * (0.4 + idx * 0.15), 8, dt);
      seg.rotation.x = damp(seg.rotation.x, br.x + Math.cos(phase * 0.7) * braidAmp * 0.5, 8, dt);
    });
    JINX_GLB_NODES.braidR.forEach((name, idx) => {
      const seg = cache.byName.get(name);
      if (!seg) return;
      const br = cache.baseRot.get(name)!;
      const phase = t * 2.1 - idx * 0.55 + 0.9;
      seg.rotation.z = damp(seg.rotation.z, br.z - Math.sin(phase) * braidAmp * (0.4 + idx * 0.15), 8, dt);
      seg.rotation.x = damp(seg.rotation.x, br.x + Math.cos(phase * 0.7) * braidAmp * 0.5, 8, dt);
    });

    // 5. Lip-sync target
    const liveSpeechOpen =
      state === 'SPEAKING' || state === 'LAUGHING'
        ? Math.min(1, audioLevel > 0.02 ? audioLevel * 1.15 : 0.25 + Math.abs(Math.sin(t * 11)) * 0.45)
        : 0;
    const jawTarget = Math.max(expr.jawOpen, liveSpeechOpen);

    // 6. Drive facial expressions (ARKit-52 blendshapes if present, else baseline rig)
    if (cache.hasARKitMorphs) {
      cache.morphMeshes.forEach((mesh) => {
        const dict = mesh.morphTargetDictionary;
        const inf = mesh.morphTargetInfluences;
        Object.keys(dict).forEach((key) => {
          const i = dict[key];
          let target = expr.arkitMorphs[key] ?? 0;
          if (key === 'jawOpen') target = jawTarget;
          if (key === 'eyeBlinkLeft' || key === 'eyeBlinkRight') {
            target = Math.max(target, blinkAmountRef.current);
          }
          inf[i] = damp(inf[i], target, 14, dt);
        });
      });
    } else {
      if (jaw) {
        const br = cache.baseRot.get(JINX_GLB_NODES.jaw)!;
        jaw.rotation.x = damp(jaw.rotation.x, br.x + jawTarget * 0.36, 16, dt);
      }
      if (browL) {
        const br = cache.baseRot.get(JINX_GLB_NODES.browL)!;
        const bp = cache.basePos.get(JINX_GLB_NODES.browL)!;
        browL.rotation.z = damp(browL.rotation.z, br.z + expr.browAngleL, 10, dt);
        browL.position.y = damp(browL.position.y, bp.y + expr.browHeightOffset, 10, dt);
      }
      if (browR) {
        const br = cache.baseRot.get(JINX_GLB_NODES.browR)!;
        const bp = cache.basePos.get(JINX_GLB_NODES.browR)!;
        browR.rotation.z = damp(browR.rotation.z, br.z + expr.browAngleR, 10, dt);
        browR.position.y = damp(browR.position.y, bp.y + expr.browHeightOffset, 10, dt);
      }
      // Eyelid close rotation without scaling head/eye sockets
      const blinkRot = blinkAmountRef.current * 0.35;
      if (eyeL) {
        const br = cache.baseRot.get(JINX_GLB_NODES.eyeL)!;
        eyeL.rotation.x = damp(eyeL.rotation.x, br.x + blinkRot, 20, dt);
      }
      if (eyeR) {
        const br = cache.baseRot.get(JINX_GLB_NODES.eyeR)!;
        eyeR.rotation.x = damp(eyeR.rotation.x, br.x + blinkRot, 20, dt);
      }
    }

    // 7. Iris color shift (e.g., electric cyan ↔ manic pink #914560 from 3.jpg)
    cache.irisMaterials.forEach((mat) => {
      mat.color.lerp(new THREE.Color(expr.irisColor), 1 - Math.exp(-8 * dt));
    });
  });

  return (
    <>
      <ambientLight intensity={0.85} />
      <directionalLight position={[2.2, 3.2, 2.8]} intensity={1.35} castShadow />
      <directionalLight position={[-2.0, 1.8, -1.8]} intensity={0.65} color="#1890C2" />
      <group ref={rootGroup} />
    </>
  );
}

export const JinxAvatar3D: React.FC<JinxAvatar3DProps> = ({
  style,
  backgroundColor = '#0A0D14',
  ...sceneProps
}) => {
  return (
    <View style={[styles.container, { backgroundColor }, style]}>
      <Canvas
        shadows
        dpr={[1, 2]}
        camera={{ fov: 36, near: 0.05, far: 25, position: [1.55, 1.05, 2.2] }}
        gl={{ antialias: true, powerPreference: 'high-performance' }}
      >
        <Suspense fallback={null}>
          <JinxRigScene {...sceneProps} />
        </Suspense>
      </Canvas>
    </View>
  );
};

const styles = StyleSheet.create({
  container: {
    flex: 1,
    overflow: 'hidden',
  },
});

export default JinxAvatar3D;
