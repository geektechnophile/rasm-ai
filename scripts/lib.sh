# shellcheck shell=bash
# Shared by the scripts in this folder. Load it after changing into the project folder.
APP=jarvis/app:2.0.0
KEY=data/cli/key          # the master key, encrypted by Windows
export TOKEN=data/cli/token     # lets the command line use the memory once it is unlocked

die() { echo "STOP  $*" >&2; exit 1; }

# A throw-away container with the JARVIS code: no root, no writable system, no downloads.
app() {
  docker run --rm -i --pull never --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
    --user "$(id -u):$(id -g)" "$@"
}

# ---------- the key ----------
# Windows encrypts the key for your Windows login (DPAPI). The desktop app will do the same from Sprint 2 on.
# The key only ever goes through pipes. On a command line, other programs could read it.
windows() { powershell.exe -NoProfile -NonInteractive -Command "$1" 2>/dev/null | tr -d '\r\n'; }

load_key() {
  # shellcheck disable=SC2016    # these are PowerShell variables
  [ -s "$KEY" ] && windows '$s = ConvertTo-SecureString ([Console]::In.ReadLine()); [Net.NetworkCredential]::new("", $s).Password' <"$KEY"
}

save_key() {
  command -v powershell.exe >/dev/null || return 1
  # shellcheck disable=SC2016
  (umask 077; printf '%s\n' "$1" | windows '$k = [Console]::In.ReadLine(); ConvertTo-SecureString $k -AsPlainText -Force | ConvertFrom-SecureString' >"$KEY")
  # Read it back before trusting it, and make sure that Windows really encrypted it.
  if [ "$(load_key)" != "$1" ] || grep -qi "$1" "$KEY"; then rm -f "$KEY"; return 1; fi
}

# Prints the stored key. Without one it asks for the recovery code, which works just as well.
get_key() {
  local secret
  if secret=$(load_key) && [ ${#secret} -eq 64 ]; then printf '%s\n' "$secret"; return; fi
  printf 'Recovery code: ' >/dev/tty && read -r secret </dev/tty && printf '%s\n' "$secret"
}

# ---------- backups ----------
# Set SECOND_BACKUP_DIR in .env to a folder on another drive, for example /mnt/e/JARVIS-backups.
copy_backups() {
  local second newest
  second=$(sed -n 's/^SECOND_BACKUP_DIR=//p' .env 2>/dev/null || true)
  [ -d data/backups ] || return 0
  newest=$(find data/backups -maxdepth 1 -name 'jarvis-*.db' -printf '%f\n' | sort | tail -1)
  if [ -z "$second" ] || [ -z "$newest" ]; then return 0; fi
  if [ ! -d "$second" ]; then echo "Note: no second copy of the backups. Not connected: $second" >&2; return 0; fi
  if [ ! -e "$second/$newest" ] || [ "data/backups/$newest" -nt "$second/$newest" ]; then
    app --network none -v "$PWD/data/backups:/from:ro" -v "$second:/to" -v "$PWD/config:/config:ro" "$APP" \
      python -m memory.backup copy /from /to >&2
  fi
}
