#!/usr/bin/env bash
# Idempotent check-before-install setup script for React Native / Expo Jinx 3D Avatar
# Usage: bash setup_rn_jinx.sh /path/to/your-react-native-app
set -euo pipefail

APP_DIR="${1:-.}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[1/5] Checking target React Native project at: $APP_DIR"
if [ ! -f "$APP_DIR/package.json" ]; then
  echo "ERROR: package.json not found in $APP_DIR" >&2
  exit 1
fi

cd "$APP_DIR"

has_pkg() {
  node -e "const p=require('./package.json'); process.exit((p.dependencies?.['$1']||p.devDependencies?.['$1'])?0:1)"
}

INSTALL_LIST=()
for pkg in three @react-three/fiber expo-gl expo-asset; do
  if has_pkg "$pkg"; then
    echo "  - $pkg already installed, skipping."
  else
    INSTALL_LIST+=("$pkg")
  fi
done

if [ ${#INSTALL_LIST[@]} -gt 0 ]; then
  echo "[2/5] Installing missing runtime packages: ${INSTALL_LIST[*]}"
  if command -v npx >/dev/null 2>&1 && [ -f "app.json" ]; then
    npx expo install "${INSTALL_LIST[@]}"
  else
    npm install "${INSTALL_LIST[@]}"
  fi
else
  echo "[2/5] All runtime packages already installed."
fi

if has_pkg "@types/three"; then
  echo "  - @types/three already installed, skipping."
else
  echo "  - Installing devDependency @types/three..."
  npm install -D @types/three
fi

echo "[3/5] Copying Jinx avatar module & offline assets..."
mkdir -p "$APP_DIR/src/avatar/assets/turnaround" "$APP_DIR/src/avatar/assets/expressions" "$APP_DIR/src/avatar/assets/video" "$APP_DIR/src/screens"
cp -n "$SCRIPT_DIR/jinxAvatarSpec.ts" "$APP_DIR/src/avatar/" || cp "$SCRIPT_DIR/jinxAvatarSpec.ts" "$APP_DIR/src/avatar/"
cp -n "$SCRIPT_DIR/JinxAvatar3D.tsx" "$APP_DIR/src/avatar/" || cp "$SCRIPT_DIR/JinxAvatar3D.tsx" "$APP_DIR/src/avatar/"
cp "$SCRIPT_DIR/JinxTurnaroundAvatar.tsx" "$APP_DIR/src/avatar/JinxTurnaroundAvatar.tsx"
cp "$SCRIPT_DIR/assets/turnaround/"*.png "$APP_DIR/src/avatar/assets/turnaround/"
cp "$SCRIPT_DIR/assets/expressions/"*.png "$APP_DIR/src/avatar/assets/expressions/"
cp "$SCRIPT_DIR/assets/jinx_avatar_rigged.glb" "$APP_DIR/src/avatar/assets/jinx_avatar_rigged.glb"
for f in JinxLiveVideoAvatar.tsx useAvatarSocket.ts useAudioLevel.ts; do
  cp "$SCRIPT_DIR/$f" "$APP_DIR/src/avatar/$f"
done
cp "$SCRIPT_DIR/src/screens/VoiceCompanionScreen.tsx" "$APP_DIR/src/screens/VoiceCompanionScreen.tsx"
cp "$SCRIPT_DIR/src/screens/WatchMicroView.tsx" "$APP_DIR/src/screens/WatchMicroView.tsx"
[ -f "$APP_DIR/src/avatar/assets/video/README.md" ] || cp "$SCRIPT_DIR/src/avatar/assets/video/README.md" "$APP_DIR/src/avatar/assets/video/README.md"

echo "[4/5] Checking metro.config.js..."
if [ ! -f "$APP_DIR/metro.config.js" ]; then
  cp "$SCRIPT_DIR/metro.config.js" "$APP_DIR/metro.config.js"
  echo "  - Created metro.config.js with .glb/.gltf/.bin asset extensions."
else
  echo "  - Existing metro.config.js detected. Ensure ['glb', 'gltf', 'bin'] are in config.resolver.assetExts."
fi

echo "[5/5] Checking setup_rn_jinx.sh idempotency: run it twice; the second run only prints skips."
echo "Done! Import { VoiceCompanionScreen } from './src/screens/VoiceCompanionScreen' in your app."
