# NightyGo web edition

NightyGo Web is an install-free Go study studio built with HTML, CSS, JavaScript, and a KataGo WebAssembly engine. AI models are downloaded by the user and stored in browser IndexedDB; inference runs locally in the browser.

## Run locally

From the repository root:

```bash
python3 -m http.server 8000 --directory web
```

Open `http://localhost:8000`. WebGPU and offline caching require HTTPS or localhost; opening the page as a `file://` URL will disable those browser features.

## Implemented

- 9×9, 13×13, and 19×19 games with move preview, captures, suicide checks, simple ko, pass, and two-pass ending.
- Undo, redo, navigation, and a clickable SGF variation tree that forks at variations.
- FF[4] SGF collection import/export, game selection, variation trees, and node properties.
- Game metadata and current-node comments.
- New game, open, export and mail share one toolbar. Saved games appear under a collapsible local section. Deleting a local copy does not erase the open game or a downloaded SGF. The proposed live feed is [deferred](../TODO.md).
- Light, dark and Mimi themes, stone and cat sounds, font size, board/stone materials, and motion preferences.
- Traditional and Simplified Chinese, English, Japanese, and Korean.
- KataGo WebGPU/CPU analysis with a persistent MCTS tree, candidate win rates and principal variations. The two territory switches below the board are independent of recommendations. Rules and AI are mutually exclusive; AI territory also works without starting a search. Stopping live analysis clears AI territory. Following a searched continuation reuses its subtree. A labelled historical preview is replaced by real results, never added to visits.
- Expand Performance during analysis for recent visits per second, measured neural dispatch latency, prefetch hit rate and selected batch ceiling. Missing measurements are shown as a dash. A lost WebGPU device gets one automatic reload, not an endless retry. Critical WASM heap pressure pauses live work until the next position.
- Candidate colors use KaTrain’s expected point-loss bands. A cyan ring marks the engine’s first choice and smaller dots indicate lightly explored moves. The board and list show up to eight moves in KataGo’s analysis order. Each row reports the moving player’s win rate, estimated score lead, points lost and visits from the same root search. [Eight-move comparison with KaTrain](../docs/katrain-candidate-parity.zh-TW.md)
- Tap a candidate on the board or in AI Studio to step through its numbered moves. The arrows and Escape control the preview. **Play candidate** adds its first move to the active game.
- Start full-game review on any variation. Click the win-rate chart or move the slider to visit a position. Run it again to resume from completed batches or reuse the shared prefix of a variation. Review uses direct network evaluations in groups of up to eight when the engine and adapter allow it (otherwise up to four, split further if needed), not MCTS. The browser caches up to 2,048 completed win rates by model, backend, profile, rules and move history. On HTTPS or localhost, checkpoints survive reloads when local storage is available.
- Promote a variation to the main line, remove a branch and undo tree edits. Rule scoring marks possible seki, immediate ko and unsettled liberties separately.
- AI Model Config with official light, balanced, and latest model download links plus an approximate memory recommendation. On GitHub Pages, select a model to download, install and load it directly. Local development checkouts can import a .bin.gz file.
- WebGPU/device detection, PWA offline cache, and SGF parser unit tests.

## Limits

The browser keeps one ordered MCTS tree. On supported WebGPU devices, read-only scouts predict up to seven additional leaves; the GPU evaluates one, two, four or eight FP32 inputs together. The scout cannot add visits, change the search RNG or insert unrequested values into KataGo's cache. Every slot at each new width must pass a bitwise single-row self-check before use; subsequent hits require identical encoded inputs and options. This is parallel neural evaluation, not multiple search threads. Native multithreaded KataGo can still be faster. See [parity and timing tests](../docs/webgpu-ab.zh-TW.md).

WebGPU depends on the browser, GPU driver, and secure context (HTTPS/localhost); otherwise CPU inference may be slow. The Pages build bundles three pinned networks with the site. A local checkout includes the engine and can load a network through the file picker. Memory recommendations are approximate. SGF setups (AB, AW and AE) establish a diagram. Moves and passes after that diagram supply the engine’s ko history. A setup containing a chain with no liberties cannot be analyzed. Rule territory uses an area estimate, and complex unsettled fights still need review. Browser data is local; export SGF backups before clearing site data.

Run tests with `node --test web/tests/*.test.js`. Rebuild the browser engine with `EMSDK_DIR=/path/to/emsdk bash scripts/build-web-engine.sh`; this requires Emscripten 7.0.1, Eigen 3, and network access for the WebGPU build port. The GitHub Pages workflow builds and deploys the static app.

The engine code is MIT licensed; see [`assets/engine/UPSTREAM-LICENSE`](assets/engine/UPSTREAM-LICENSE). KataGo network files have their own model licenses; review the official model page before use.

Placement and capture sound files are shared with the desktop app; their attribution and licensing notes are in [`assets/sounds/SOURCES.md`](assets/sounds/SOURCES.md).
