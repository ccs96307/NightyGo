# NightyGo

[Play in your browser](https://ccs96307.github.io/NightyGo/) or [read the web edition guide](web/README.md). The web edition runs KataGo on your device and stores installed models in your browser.

English | [繁體中文](README.zh-TW.md)

A PySide6 Go play, record-editing, and AI-review studio. It supports SGF
variations, board annotations, a local game library, KataGo live analysis and
full-game review. Choose a dark or warm-light theme, or preview the Qt Quick
board workspace.

## Development setup

This project uses uv and PySide6. From the repository root, run:

```bash
uv sync --locked
uv run --locked python -m nightygo
```

Application logs include timestamps, severity levels, and module names. Set
`NIGHTYGO_LOG_LEVEL=DEBUG` before launch to enable diagnostic details.

## Desktop and browser workflow

[Desktop feature map and eight-move benchmark (繁體中文)](docs/desktop-parity.zh-TW.md)

Use **Settings → AI Studio** to exchange a web-compatible JSON search profile.
The desktop uses local KataGo rather than WebGPU. Profiles do not contain
weights or machine-specific paths. Startup can preload the last model without
starting analysis. **AI move** and each review position use bounded searches;
live analysis keeps deepening and follows play until stopped.

Run **Review full game** again to resume after cancellation or switching
variations. The desktop and web clients each keep up to 2,048 completed
positions locally. Changing the model, search profile, rules, handicap,
komi or board size starts a fresh review. Comments do not invalidate it.

Click a suggested point to preview its continuation without modifying the SGF.
The AI panel reports the moving side's win rate, lead, visits and point loss.
**File → Save to library** stores a copy; **Send mail** opens a draft and does
not send anything automatically. Use **Ctrl+Alt+Z** to undo a tree edit.

## Features

- Play on 9×9, 13×13 and 19×19 boards. Set komi, rule presets and 2–9 handicap stones before play.
- Preview a translucent stone before placing it and choose recorded Go stones or three cat voices with size-dependent capture sounds.
- Choose wood, starfield, night-sky or cream boards and traditional, starfield, moonstone or cat-eared stones.
- Undo moves and click any node in the game tree to jump to that position or browse variations.
- Switch between games in SGF collections and save the full collection with its annotations and variations.
- Edit game metadata, comments, main lines and variations, plus triangle, square, circle, cross, label, line and arrow markup.
- Search recent records by players, event, result and custom tags; unsaved games receive recovery snapshots.
- Configure the KataGo engine and model together in **Settings → AI Studio**. It recommends model tiers from available RAM / NVIDIA VRAM, installs a compatible official OpenCL engine on 64-bit Linux and Windows, and downloads/selects network models.
- Click a KataGo candidate on the board or in the list to replay its continuation. Review the selected variation with a seekable White win-rate graph. Toggle rule territory and life-and-death estimates separately.
- Preview the Qt Quick board from **View → QML workspace preview**; choose a dark, warm-light or orange-and-cream Mimi theme, font size and motion level (off / subtle / full) in Settings. Move placement, capture, preview and tree navigation use short, low-distraction transitions.

Use **File → Open SGF** to load a record and **File → Save SGF** to save it.
AI setup is managed in AI Studio. Select a network and choose **Set up AI automatically** to install the official engine and fetch/select
the network in one workflow. Existing engine binaries and advanced launch
arguments are also managed there. Models and managed engines are stored under
the application data directory. Automatic engine installation currently targets
64-bit Linux and Windows using official OpenCL packages; other systems can select
an existing KataGo binary. Memory advice uses available RAM/VRAM and model
architecture; actual needs also depend on backend and search-cache settings.
Preferences preview sound, font size, theme, motion and board/stone materials
as you change them. Choose **OK** to save, or **Cancel** to restore the previous
settings.
Use the language selector in the top toolbar to switch the interface among
English, Traditional Chinese, Simplified Chinese, Japanese and Korean; the
selection is remembered.

## Release versions

From a clean, up-to-date `main`, run `bash scripts/prepare-release.sh v0.2.1`
(example next tag). This syncs the Python package, uv lock and both clients,
commits only version files, and creates a local annotated tag. Review the result,
then use the atomic push printed by the script. It never moves an existing tag.
Desktop tag builds use the exact stable `vMAJOR.MINOR.PATCH` tag and verify
the packaged OS metadata. Pages validates the committed main version;
prepare before tagging so source archives and Pages match the binaries.
A tag alone cannot rewrite source history. Check a checkout without launching Qt:

```bash
python3 scripts/release_version.py
uv run --locked python -m nightygo --version
```
