# Connecting the real backend

The UI talks to one interface, `AvatarBackend` in `src/core/protocol.ts`. `HardcodedBackend` implements it today; `WebSocketBackend` is ready for yours.

## Switch over
Edit `public/config.json` (or `dist/config.json` after a build, no rebuild needed):

    { "backend": "websocket", "url": "ws://127.0.0.1:8765/avatar", "token": "…", "assistantName": "Jinx" }

If your backend already uses other message names, translate them in `src/backend/WebSocketBackend.ts`. Nothing else has to change.

## Backend to UI
Every message is JSON: `{ "v": 1, "sessionId": "abc", "seq": 12, "ts": 1766400000000, "type": …, "payload": … }`. `seq` rises by one per session. Late, repeated or malformed messages are dropped and logged.

| type | payload | when |
|---|---|---|
| `session` | `conversation, posture, emotion, brain` | first message after connecting or reconnecting |
| `conversation` | `state`: idle, listening, thinking, speaking | state changes. The UI sets speaking and idle itself from audio playback |
| `transcript` | `text, final` | speech recognition result (`userText` is shown by the UI itself — transcript is for voice and captions) |
| `speech` | see below | one per sentence, as soon as it is ready |
| `replyEnd` | `replyId, cancelled` | after the last sentence |
| `emotion`, `gesture`, `posture` | `{emotion, intensity}`, `{name}`, `{posture}` | optional, outside a reply |
| `error` | `code, message, recoverable` | `message` is shown to the user |

    "type": "speech", "payload": {
      "replyId": "r7", "index": 0, "text": "Hey, you're back!",
      "audioUrl": "http://127.0.0.1:8000/audio/r7-0.wav",
      "duration": 1.42,
      "visemes": [["KK", 0.05, 0.11], ["EE", 0.11, 0.24]],
      "words": [["Hey", 0.05, 0.24], ["you're", 0.31, 0.45]],
      "emotion": "excited", "intensity": 0.7,
      "gesture": { "name": "wave", "word": 0 }
    }

- Times are seconds from the start of the audio. `audioUrl` can be null (captions only). If it is on another port, that server must allow the UI's origin (CORS).
- Empty `visemes` is allowed; the mouth then follows volume, which looks worse.
- Allowed names for emotions, postures, gestures and visemes are the lists at the top of `protocol.ts`.
- `tools/voice/synthesize.py` shows how to get these timings from Piper, including the phoneme-to-viseme table.

## UI to backend
`{ "v": 1, "ts": …, "type": … }` plus:

| type | fields |
|---|---|
| `hello` | `token, lastSeq`, optional `persona`, optional `voice` (first message; check the token and the Origin header) |
| `userText` | `text`. The UI already displays it — do **not** echo it back as `transcript` |
| `userSpeechStart` | none |
| `userSpeechEnd` | `durationMs`, optional `audio: {mime, base64}` (16 kHz mono s16le PCM). Transcribe `audio` and answer it; send the transcript back as `transcript` |
| `cancel` | `reason`: voice, button, keyboard. Stop the model and speech; send nothing more for that reply |
| `playback` | `replyId, index, phase`: started or finished |
| `persona` | `persona`: jarvis, architect, skeptic, lateral, deadpool — who answers the next turns |
| `voice` | `voice`: a voice catalog id (services/voice/voices.py) — who speaks the next turns. Unknown ids fall back to the default voice |
| `clearData` | none |

**Not decided:** who records the microphone. Today the browser only measures volume to show listening and detect pauses; it does not send audio. If your backend records the microphone itself, nothing is needed. If it expects audio from the UI, add a recorder in `src/platform/Microphone.ts` and pass it to `ctl.speechEnd(ms, audio)`.
