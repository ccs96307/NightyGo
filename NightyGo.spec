# Shared PyInstaller entry point for Linux, Windows and macOS.
from importlib.metadata import version
from pathlib import Path
import runpy
import sys

release = runpy.run_path(str(Path(SPECPATH) / "nightygo" / "_version.py"))["__version__"]
if version("nightygo") != release:
    raise ValueError("Stale NightyGo distribution: run uv sync --locked before packaging")

options = {}
if sys.platform == "win32":
    from PyInstaller.utils.win32 import versioninfo as vi

    parts = (*map(int, release.split(".")), 0)
    strings = [
        vi.StringStruct("FileDescription", "NightyGo"),
        vi.StringStruct("ProductName", "NightyGo"),
        vi.StringStruct("FileVersion", release),
        vi.StringStruct("ProductVersion", release),
    ]
    options["version"] = vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=parts, prodvers=parts),
        kids=[
            vi.StringFileInfo([vi.StringTable("040904B0", strings)]),
            vi.VarFileInfo([vi.VarStruct("Translation", [0x0409, 1200])]),
        ],
    )

analysis = Analysis(
    ["main.py"],
    datas=[
        ("nightygo/assets", "nightygo/assets"),
        ("nightygo/qml", "nightygo/qml"),
        ("web/go-rules.js", "nightygo/assets"),
    ],
)
exe = EXE(
    PYZ(analysis.pure), analysis.scripts, [],
    exclude_binaries=True, name="NightyGo", console=False, **options,
)
bundle = COLLECT(exe, analysis.binaries, analysis.datas, name="NightyGo")
if sys.platform == "darwin":
    app = BUNDLE(
        bundle, name="NightyGo.app", version=release,
        info_plist={"CFBundleVersion": release},
    )
