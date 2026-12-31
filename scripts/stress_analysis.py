"""Linux headless soak test: real KataGo, 320 moves, repeated next/back and stop/resume.

Run from the repository root. See docs/analysis-stress.zh-TW.md for prerequisites.
"""

import argparse
import functools
import hashlib
import http.server
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
import threading
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
BROWSER = ROOT / "scripts" / "browser-tests"
FIXTURE = BROWSER / "fixtures" / "stress-320.sgf"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rss_mib(pid):
    """Resident pages, including shared memory; not an allocation count."""
    status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
    return int(status.split("VmRSS:")[1].split()[0]) / 1024


def isolate(work):
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "QT_PLUGIN_PATH"):
        os.environ.pop(key, None)
    os.environ.update(
        QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", QSG_RHI_BACKEND="software",
        HOME=str(work), XDG_CONFIG_HOME=str(work / "config"), XDG_DATA_HOME=str(work / "data"),
        XDG_CACHE_HOME=str(work / "cache"), XDG_RUNTIME_DIR=str(work),
        PULSE_SERVER="unix:" + str(work / "no-pulse"),
        DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(work / "no-dbus"),
    )


def desktop(args, work):
    sys.path.insert(0, str(ROOT))
    from unittest.mock import patch
    from PySide6 import QtCore, QtWidgets
    from nightygo.ui.main_window import MainWindow

    app = QtWidgets.QApplication([])
    if app.platformName() != "offscreen":
        raise RuntimeError("Desktop stress requires the offscreen Qt platform")
    cfg = work / "gtp.cfg"
    cfg.write_text(
        f"homeDataDir = {work}\n"
        "logAllGTPCommunication = false\nlogSearchInfo = false\nlogToStderr = true\n"
        "numSearchThreads = 1\nnnMaxBatchSize = 1\n"
        "nnCacheSizePowerOfTwo = 14\nnnMutexPoolSizePowerOfTwo = 10\n"
        "rules = chinese-ogs\nponderingEnabled = false\n",
        encoding="utf-8",
    )
    # No audio server in this isolated profile. The engine and UI remain real.
    with patch("nightygo.audio.QSoundEffect"):
        window = MainWindow()
    if not window._controller.load_sgf(FIXTURE) or window._controller.moveCount != 320:
        raise RuntimeError("Long game import did not reach move 320")
    for key, path in (("engine_program", args.engine), ("engine_config", cfg), ("engine_model", args.model)):
        window._settings.setValue(key, str(path))

    engine = window._engine
    errors = []
    engine.errorOccurred.connect(errors.append)
    engine.positionFailed.connect(errors.append)
    info = []
    engine.ready.connect(lambda name, version: info.append(f"{name} {version}"))
    samples = []

    def wait_for(condition, timeout=60):
        until = monotonic() + timeout
        while not condition() and not errors and monotonic() < until:
            app.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, 10)
            QtCore.QThread.msleep(3)
        if errors or not condition():
            raise RuntimeError(str(errors or f"Timed out: {window._analysis_status.text()}"))
        if any(w.isVisible() for w in app.topLevelWidgets()):
            raise RuntimeError("Unexpected visible window in desktop test")

    def valid(ply):
        return (
            window._controller.moveCount == ply and window._analysis_requested
            and engine.status == engine.ANALYZING and not window._analysis_restart_pending
            and window._analysis_position == window._current_analysis_position()
            and window._last_root_metrics and window._last_root_metrics[2] > 0
            and math.isfinite(window._last_root_metrics[0]) and window._candidate_list.count() > 0
            and len(window._latest_ownership) == 361
        )

    try:
        window.preload_saved_engine()
        wait_for(lambda: engine.status == engine.READY and info)
        start = monotonic()
        while len(samples) < 2 or monotonic() - start < args.seconds:
            ply = 320 - len(samples) % 2
            if samples:
                (window._undo if ply == 319 else window._redo)()
            began = monotonic()
            window._start_analysis_button.click()
            wait_for(lambda: valid(ply))
            first_time = monotonic()
            first = window._last_root_metrics[2]
            wait_for(lambda: monotonic() >= first_time + args.hold and valid(ply)
                     and window._last_root_metrics[2] > first, args.hold + 60)
            if not all(map(math.isfinite, window._latest_ownership)):
                raise RuntimeError("Non-finite ownership value")
            last = window._last_root_metrics[2]
            stopping = monotonic()
            window._stop_engine_analysis()
            wait_for(lambda: engine.status == engine.READY and not window._analysis_requested)
            stopped = monotonic()
            ui, gtp = rss_mib(os.getpid()), rss_mib(engine._process.processId())
            samples.append(dict(
                ply=ply, elapsed_s=stopped - start, first_ms=(first_time - began) * 1000,
                stop_ms=(stopped - stopping) * 1000, start_visits=first, end_visits=last,
                ui_mib=ui, gtp_mib=gtp, rss_mib=ui + gtp,
            ))
        return dict(backend=info[0], samples=samples)
    finally:
        window._analysis_requested = False
        engine.stop()
        if not engine._process.waitForFinished(3000) and engine.is_running:
            engine._process.kill()
            engine._process.waitForFinished(3000)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def browser(args):
    handler = functools.partial(QuietHandler, directory=str(ROOT / "web"))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            raw = subprocess.check_output([
                "node", str(BROWSER / "stress.mjs"), f"http://127.0.0.1:{server.server_port}/",
                str(args.model), str(FIXTURE), str(args.seconds), str(args.hold),
            ], text=True)
        finally:
            server.shutdown()
            thread.join()
    return json.loads(raw)


def summarize(samples):
    """Compare matching phases; skip two cold cycles and never extrapolate tiny runs."""
    if len(samples) < 2:
        raise ValueError("Expected at least one stop/resume pair")
    last_time = 0
    for i, point in enumerate(samples):
        if point["ply"] != 320 - i % 2 or point["end_visits"] <= point["start_visits"]:
            raise ValueError(f"Stalled or stale cycle {i + 1}: {point}")
        if point["elapsed_s"] <= last_time:
            raise ValueError("Elapsed time must be strictly increasing")
        last_time = point["elapsed_s"]
        if any(not math.isfinite(value) or value < 0 for value in point.values()):
            raise ValueError(f"Invalid sample: {point}")
    warm = samples[2:]
    if len(warm) % 2:
        warm = warm[:-1]
    result = dict(cycles=len(samples), elapsed_s=samples[-1]["elapsed_s"],
                  sampled_peak_mib=max(s["rss_mib"] for s in samples),
                  max_stop_ms=max(s["stop_ms"] for s in samples),
                  median_first_ms=median(s["first_ms"] for s in samples))
    if len(warm) < 8:
        return result
    width = 2 * (len(warm) // 4)
    early, late = warm[:width], warm[-width:]
    for key in ("rss_mib", "first_ms", "stop_ms"):
        baseline = median(p[key] for p in early)
        current = median(p[key] for p in late)
        result[key] = dict(early=baseline, late=current, delta=current - baseline)
    minutes = (median(p["elapsed_s"] for p in late) - median(p["elapsed_s"] for p in early)) / 60
    result["rss_mib_per_min"] = result["rss_mib"]["delta"] / minutes
    return result


def budget_failures(summary, limits):
    """Compare growth medians only if there are enough phase-matched observations."""
    failures = []
    if summary["max_stop_ms"] > limits["max_stop_ms"]:
        failures.append("stop latency exceeded budget")
    if "rss_mib" in summary:
        if summary["rss_mib"]["delta"] > limits["max_growth_mib"]:
            failures.append("RSS growth exceeded budget")
        if summary["first_ms"]["delta"] > limits["max_first_growth_ms"]:
            failures.append("time to first result regressed beyond budget")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=["desktop", "web", "both"], default="both")
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--engine", type=Path, help="KataGo executable for desktop")
    parser.add_argument("--seconds", type=float, default=180, help="Minimum duration per client")
    parser.add_argument("--hold", type=float, default=7, help="Seconds of deepening before each stop")
    parser.add_argument("--max-growth-mib", type=float, default=128)
    parser.add_argument("--max-stop-ms", type=float, default=5000)
    parser.add_argument("--max-first-growth-ms", type=float, default=1000)
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("Requires Linux /proc resident memory accounting")
    limits = dict(max_growth_mib=args.max_growth_mib, max_stop_ms=args.max_stop_ms,
                  max_first_growth_ms=args.max_first_growth_ms)
    for val in (args.seconds, args.hold, *limits.values()):
        if not math.isfinite(val) or val <= 0:
            parser.error("All durations and budgets must be finite and positive")
    args.model = args.model.resolve(strict=True)
    if args.target != "web":
        if not args.engine:
            parser.error("Desktop stress requires --engine")
        args.engine = args.engine.resolve(strict=True)
    report = dict(sgf_sha256=sha256(FIXTURE),
                  model_sha256=sha256(args.model),
                  seconds=args.seconds, hold_s=args.hold, limits=limits, failures=[])
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        isolate(work)
        for key in (["web", "desktop"] if args.target == "both" else [args.target]):
            data = desktop(args, work) if key == "desktop" else browser(args)
            summary = summarize(data["samples"])
            data["summary"] = summary
            report[key] = data
            print(key, summary, file=sys.stderr, flush=True)
            for reason in budget_failures(summary, limits):
                report["failures"].append(key + ": " + reason)
    print(json.dumps(report, allow_nan=False, indent=2))
    if report["failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
