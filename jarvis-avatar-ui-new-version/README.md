# Jinx avatar UI
React interface with an animated 3D character, running on a hardcoded backend that can be swapped for the real one.

    npm install
    npm run dev        # development
    npm run build      # production files in dist/
    npm run preview    # serve dist/
    npm test           # 32 automated tests

Browser acceptance test: `npm run build:test`, `npx vite preview --port 4173`, then `python3 tests/acceptance.py` (results in `docs/acceptance`). Run `npm run build` again afterwards: the test build includes the rig panel, the normal one does not.

| Address | What it shows |
|---|---|
| `/` | desktop or phone layout, chosen by size |
| `/?view=watch` | watch layout (automatic at 260 px or less) |
| `/devices.html` | phone and watch side by side |
| `/?dev` | development and test builds only: rig sliders, every gesture and posture, failure buttons, frame rate |
| `/?flat` | the version used when 3D is not available |

## Where things are
- `src/core`: contract, state machine, animation, lip sync, controller. No browser or 3D code; the build enforces it.
- `src/backend`: hardcoded data and the WebSocket adapter. See `docs/BACKEND_CONTRACT.md`.
- `src/render`: Three.js character, scene and flat faces. `src/platform`: audio and microphone. `src/ui`: screens.
- `tools/character`: rebuilds the model from the master sheet. `tools/voice`: the recordings. `tools/poses`: arm poses.
- `tools/character/garments.py`: every costume piece, boot and the pistol as its own mesh with thickness. `tools/motion/retarget.py`: turns recorded human motion into `src/core/motion.json` (walk, sit, stand, lie down, get up). `tools/character/check_walk.py`: measures on the real boot mesh that the walk never enters the floor, slides or jerks. `tools/character/check_contact.py`: measures that head and hands stay out of the pillow and mattress.

### Rebuilding the character (optional)
The finished models are in `public/models`; the app does not need any of this. Python 3 with numpy, scipy, scikit-image and opencv-python:

    cd tools/character && python3 build_character.py full ../../public/models/jinx-full.glb   # or medium, low
    python3 tools/motion/retarget.py tools/motion/clips                                       # from the project folder

`tools/character/work` holds the prepared textures the build reads. `prepare_sheets.py`, `head_textures.py` and `textures.py` made them once from the original sheets with AI models that are not included.

## Phone and watch
- **Phone:** works in the browser and can be installed to the home screen over HTTPS. For the app stores, wrap `dist/` in a WebView shell such as Capacitor. Not done yet.
- **Watch:** the layout is ready and loads no 3D code. Watches do not offer a normal web view, so a store app needs a native shell: `src/core` and the face images can be reused in React Native on Wear OS; Apple Watch needs a SwiftUI app. Not done yet.

## Known limits
- Clothes are skinned to the body, not simulated: they fold where they were sculpted and do not sway. The braids do swing.
- Getting up is recorded; lying down is that recording played backwards with its own hand and foot paths. Bending, leaning, turning and the arm gestures are hand-made poses.
- The body is sculpted by code from cross-sections measured on the front and side sheets (`tools/character/body.py`), and matches them from every side. The colours of areas the sheets never show (back behind the braids, flanks behind the arms) come from AI-edited copies of the sheet in `tools/character/ref`. The fringe is a single shaped layer, so it looks thin in exact profile.
- Frame rate has only been measured without a graphics card. Check it on the 8 GB machine with `npm run dev` and `/?dev` while the AI model is running.
- The demo answers fixed lines and does not recognise speech.
- The character looks very close to Jinx from Arcane and League of Legends. Generating it with an AI tool does not settle the rights. Get this cleared before any public or commercial release.
