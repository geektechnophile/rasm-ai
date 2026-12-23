# Jinx 3D Avatar — React Native Offline Package

This package runs **100% locally / air-gapped** inside a React Native or Expo app at 60 FPS using `@react-three/fiber/native` and `expo-gl`.

## Contents
- `JinxAvatar3D.tsx` — Dual-driver React Native 3D avatar component (auto-detects ARKit-52 morph targets if present, otherwise drives the bundled 74-node rig).
- `jinxAvatarSpec.ts` — Verified HSV-sampled color palette, proportionally estimated 2D-to-3D body/facial dimensions (`162.0 cm / 7.5H`), exact GLB node map, 8 states, and 13 master-sheet expression presets.
- `metro.config.js` — Enables offline bundling of `.glb`, `.gltf`, and `.bin` files.
- `setup_rn_jinx.sh` — Idempotent check-before-install script.
- `assets/jinx_avatar_rigged.glb` — Baseline rigged 74-node GLB calibrated to the master-sheet measurements.

## Quick Setup
```bash
bash setup_rn_jinx.sh /path/to/your-react-native-app
```

## Example Usage
```tsx
import React, { useState } from 'react';
import { JinxAvatar3D } from './src/avatar/JinxAvatar3D';

export default function VoiceScreen() {
  const [state, setState] = useState<'IDLE' | 'SPEAKING' | 'EXCITED' | 'SLEEPING'>('SPEAKING');
  return (
    <JinxAvatar3D
      state={state}
      expression="sly_smirk"
      cameraPreset="threeQuarter"
      audioLevel={0.65}
    />
  );
}
```

## Upgrading to Your Exact 1:1 Sculpted Clone
An exact 1:1 AAA character sculpt cannot be generated purely from code inside a chat sandbox. Once you sculpt or generate your high-detail clone using the 3 flat-lit orthographic turnaround PNGs (`jinx_ortho_front.png`, `jinx_ortho_side.png`, `jinx_ortho_back.png`) in Blender / Tripo3D / Meshy / Hyper3D Rodin:

1. Export the rigged mesh with **ARKit-52 blendshapes** as `.glb` (recommended triangle budget for smooth mobile 60 FPS: **25k–45k tris**, textures compressed to `1024×1024` or `2048×2048` WebP/KTX2).
2. Replace `src/avatar/assets/jinx_avatar_rigged.glb` with your sculpted `.glb` file.
3. No code changes are required — `JinxAvatar3D.tsx` automatically switches from the bone-rotation fallback to full ARKit-52 blendshape lip-sync and facial expressions while keeping bone scales locked (`[1, 1, 1]`).
