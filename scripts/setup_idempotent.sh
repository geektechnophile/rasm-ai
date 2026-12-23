#!/usr/bin/env bash
# Prepares this laptop for JARVIS. Run it in Ubuntu (WSL2), as often as you like: it changes only what is missing.
# Needs internet the first time. After that it also works offline.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
. scripts/lib.sh

ok() { echo "ok    $*"; }
new() { echo "new   $*"; }
warn() { echo "note  $*"; }

# ---------- 1. what is already on this laptop ----------
[ "$(id -u)" -ne 0 ] || die "Run this as your normal user, without sudo."
case $PWD in /mnt/?/*) die "This folder is on a Windows drive, where the database is slow and can break. Move it into Linux, for example to ~/ai-space/jarvis-local." ;; esac
for tool in docker curl openssl sha256sum; do command -v "$tool" >/dev/null || die "$tool is missing."; done

engine=$(docker version -f '{{.Server.Version}}' 2>/dev/null) ||
  die "Docker does not answer. Start Docker Desktop, and turn on this distro under Settings > Resources > WSL integration."
[ "${engine%%.*}" -ge 28 ] || die "Docker Engine $engine is too old. The sealed network needs 28 or newer. Update Docker Desktop."
docker compose version >/dev/null 2>&1 || die "Docker Compose is missing. Update Docker Desktop."
ok "Docker Engine $engine"

nvidia_smi=$(command -v nvidia-smi || echo /usr/lib/wsl/lib/nvidia-smi)
IFS=, read -r gpu driver total used < <("$nvidia_smi" --query-gpu=name,driver_version,memory.total,memory.used --format=csv,noheader,nounits 2>/dev/null | head -1) ||
  die "No NVIDIA GPU found. Install the NVIDIA driver in Windows, not in Ubuntu, then run: wsl --shutdown"
ok "$gpu, driver$driver, $((total)) MB,$used MB in use"
[ "$((total))" -ge 7800 ] || warn "This GPU has less than 8 GB. JARVIS will use its smaller model."
[ "$((used))" -le 1000 ] || warn "Other programs already use$used MB of GPU memory. Close them, or the day model will not fit."

if pgrep -x ollama >/dev/null || curl -s -m 2 http://127.0.0.1:11434/ >/dev/null; then
  warn "Another Ollama is running. JARVIS brings its own. Stop the other one, because both would use the GPU."
fi
host_models=                                  # an Ollama in Ubuntu or in Windows may already have the models
windows_home=$(cd /mnt/c 2>/dev/null && cmd.exe /c 'echo %USERPROFILE%' 2>/dev/null | tr -d '\r' | xargs -r -d '\n' wslpath 2>/dev/null) || true
for folder in "$HOME/.ollama/models" "$windows_home/.ollama/models" /usr/share/ollama/.ollama/models; do
  if [ -d "$folder/blobs" ]; then host_models=$folder; ok "Existing Ollama models found in $folder"; break; fi
done

ram=$(awk '/MemTotal/ {print int($2 / 1048576 + 0.5)}' /proc/meminfo)
[ "$ram" -ge 20 ] || warn "WSL has only $ram GB of memory. The night model needs more: set memory=22GB in .wslconfig (section 2 of the design)."

# ---------- 2. folders, .env and the certificate for phone sync ----------
mkdir -p data/{agent,backups,blobs,certs,cli,workspace} models
chmod 700 data
if [ ! -f .env ]; then
  (umask 077; cat >.env) <<END
# Made by setup. Never put this file into Git.
QDRANT_KEY=$(openssl rand -hex 32)
JARVIS_USER=$(id -u):$(id -g)
TZ=$(cat /etc/timezone 2>/dev/null || readlink /etc/localtime | sed 's|.*zoneinfo/||' || echo UTC)
# Optional: a folder on another drive for a second copy of the backups, for example /mnt/e/JARVIS-backups
SECOND_BACKUP_DIR=
END
  new ".env"
else
  ok ".env"
fi
if [ ! -f data/certs/lan.crt ]; then
  (umask 077; openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 3650 -subj "/CN=JARVIS" \
    -addext "subjectAltName=DNS:jarvis.local" -keyout data/certs/lan.key -out data/certs/lan.crt 2>/dev/null)
  new "certificate for phone sync"
else
  ok "certificate for phone sync"
fi

# ---------- 3. images ----------
space() {                                     # stops before a big download fills the disk
  local free; free=$(df -BG --output=avail . | tail -1 | tr -dc 0-9)
  [ "$free" -ge "$1" ] || die "Only $free GB of disk space left. This step needs $1 GB."
}
images=$(docker compose config --images | sort -u)
for image in $images; do
  if [ "$image" = "$APP" ]; then continue; fi
  if docker image inspect "$image" >/dev/null 2>&1; then ok "${image%%@*}"; continue; fi
  space 20
  docker pull "$image"
  new "${image%%@*}"
done

# The image is built again only when something in services/ has changed.
source=$(cd services && find . -type f -not -path '*/__pycache__/*' -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16)
if [ "$(docker image inspect -f '{{index .Config.Labels "jarvis.source"}}' "$APP" 2>/dev/null)" = "$source" ]; then
  ok "$APP"
else
  docker build --target app --label "jarvis.source=$source" -t "$APP" services
  new "$APP"
fi

ollama_image=$(grep '^ollama/' <<<"$images")
docker run --rm --pull never --network none --gpus all --entrypoint nvidia-smi "$ollama_image" -L >/dev/null 2>&1 ||
  die "Containers cannot use the GPU. Update the NVIDIA driver in Windows and Docker Desktop, then run: wsl --shutdown"
ok "The GPU works inside a container"

# ---------- 4. models ----------
matches() { [ -f "$1" ] && echo "$2  $1" | sha256sum --status -c; }
while read -r kind path sha url; do
  [ "$kind" = file ] || continue
  if matches "models/$path" "$sha"; then ok "models/$path"; continue; fi
  mkdir -p "models/$(dirname "$path")"
  curl -fL --retry 5 --retry-delay 3 -C - -o "models/$path.part" "$url"
  if ! matches "models/$path.part" "$sha"; then
    rm "models/$path.part"
    die "$url is not the file in config/models.lock. It was deleted. Run setup again; if this repeats, do not use the file."
  fi
  mv "models/$path.part" "models/$path"
  new "models/$path"
done <config/models.lock

[ -n "$(docker volume ls -q -f name=jarvis_ollama_models)" ] || space 45
HOST_MODELS=$host_models docker compose -f docker-compose.yml -f docker-compose.setup.yml run --rm fetch
docker network rm jarvis_setup >/dev/null 2>&1 || true

# ---------- 5. ready ----------
ok "Secret scan: $(app --network none -v "$PWD/config:/config:ro" "$APP" python -m common.secretscan)"
cat <<'END'

Everything is in place. From here on JARVIS needs no internet.
  1. In Windows, as administrator:   scripts\firewall.ps1
  2. Start:                          docker compose up -d
  3. Prove that nothing gets out:    scripts/verify_airgap.sh
  4. Talk to it:                     scripts/jarvis
END
