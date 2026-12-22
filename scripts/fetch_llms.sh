#!/bin/bash
# Runs inside the Ollama container during setup (docker-compose.setup.yml). Downloads the LLMs that are still missing.
set -euo pipefail
blobs=/root/.ollama/models/blobs

ollama serve >/tmp/serve.log 2>&1 &
for _ in {1..60}; do ollama list >/dev/null 2>&1 && break; sleep 1; done
ollama list >/dev/null || { tail -5 /tmp/serve.log; exit 1; }

# True only if this name points to exactly the weights in models.lock.
installed() { grep -q "^FROM .*sha256-$2\$" <<<"$(ollama show --modelfile "$1" 2>/dev/null)"; }

while read -r kind name sha source; do
  [ "$kind" = llm ] || continue
  if installed "$name" "$sha"; then echo "ok    $name"; continue; fi

  # An Ollama that was already on this laptop may have the same file. That saves the download.
  if [ -f "/host/blobs/sha256-$sha" ] && [ ! -f "$blobs/sha256-$sha" ]; then
    echo "      copying $source from the Ollama on this laptop"
    cp "/host/blobs/sha256-$sha" /root/.ollama/copy
    if echo "$sha  /root/.ollama/copy" | sha256sum --status -c; then mv /root/.ollama/copy "$blobs/sha256-$sha"; else rm /root/.ollama/copy; fi
  fi

  echo "      downloading $source"
  ollama pull "$source"                       # Ollama checks every file against its SHA-256, and continues a broken download
  if [ ! -f "$blobs/sha256-$sha" ]; then
    echo "STOP  ollama.com now has other weights for $source than config/models.lock. Nothing was changed."; exit 1
  fi
  if [ "$name" != "$source" ]; then           # the same weights without the image part, with the settings of the original
    printf '%s\n' "FROM $blobs/sha256-$sha" 'TEMPLATE "{{ .Prompt }}"' "RENDERER qwen3.5" "PARSER qwen3.5" \
      "PARAMETER temperature 1" "PARAMETER top_k 20" "PARAMETER top_p 0.95" "PARAMETER presence_penalty 1.5" >/tmp/Modelfile
    ollama create "$name" -f /tmp/Modelfile
    ollama rm "$source"
  fi
  installed "$name" "$sha" || { echo "STOP  $name was not installed correctly."; exit 1; }
  echo "ok    $name"
done </models.lock
