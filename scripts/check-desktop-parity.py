"""Capture the real desktop top eight without showing a window.

Run python scripts/check-desktop-parity.py --engine /path/to/katago
    --model /path/to/kata1-tf3-b11c768-s12502M-d6619M.bin.gz > desktop.json
Compare this output to either snapshot via scripts/browser-tests/candidate-report.mjs.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from time import perf_counter


FIXTURES = Path(__file__).resolve().parent / "browser-tests" / "fixtures"
SGF = FIXTURES / "candidate-comparison-katrain.sgf"
REFERENCE = json.loads((FIXTURES / "katrain-b11-1024.json").read_text())


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def capture(program, model, work):
    tuning = Path.home() / ".katago" / "opencltuning"
    if tuning.is_dir():
        shutil.copytree(tuning, work / "katago" / "opencltuning")
    os.environ.update(
        QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", QT_OPENGL="software",
        HOME=str(work), XDG_CONFIG_HOME=str(work), XDG_DATA_HOME=str(work), XDG_CACHE_HOME=str(work),
    )
    sys.path.insert(0, str(FIXTURES.parents[2]))
    from PySide6 import QtCore, QtWidgets
    from nightygo.engine import EngineConfig
    from nightygo.model import WHITE
    from nightygo.ui.main_window import MainWindow

    # Same GCC seed as scripts/katago-browser-kata-search.inc. Unlike
    # kata-analyze, kata-search_analyze uses *play* history/noise parameters.
    settings = {
        "homeDataDir": work / "katago", "numSearchThreads": 1, "nnMaxBatchSize": 1,
        "forDeterministicTesting": "true", "nnRandomize": "false", "nnForcedSymmetry": 0,
        "rootNumSymmetriesToSample": 1, "openclUseFP16": "false", "conservativePass": "true",
        "searchRandSeed": "FDE117D52373206EAF726BCF1B2A4EE6", "ignorePreRootHistory": "true",
        "wideRootNoise": REFERENCE["searchSettings"]["wideRootNoise"],
        "reportAnalysisWinratesAs": "SIDETOMOVE", "ponderingEnabled": "false",
        "rules": "tromp-taylor", "maxVisits": 500, "logAllGTPCommunication": "false",
        "logSearchInfo": "false", "logToStderr": "true",
    }
    cfg = work / "gtp.cfg"
    cfg.write_text("".join(f"{key} = {value}\n" for key, value in settings.items()))
    app = QtWidgets.QApplication([])
    window = MainWindow()  # Never show or activate the window.
    if not window._controller.load_sgf(SGF):
        raise RuntimeError("Desktop SGF import failed")
    player = "W" if window.game.to_play == WHITE else "B"
    engine = window._engine
    errors, responses, metrics = [], {}, []
    engine.outputReceived.connect(lambda line: print(line, file=sys.stderr))
    engine.errorOccurred.connect(errors.append)
    engine.responseReceived.connect(lambda key, _, body: responses.update({key: body}))
    engine.rootInfoUpdated.connect(metrics.append)

    def wait_for(predicate):
        deadline = QtCore.QDeadlineTimer(180_000)
        while not predicate() and not errors and not deadline.hasExpired():
            app.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, 10)
            QtCore.QThread.msleep(5)
        if errors or not predicate():
            raise RuntimeError("; ".join(errors) or "Desktop search timed out")

    try:
        engine.start(EngineConfig(str(program), ("gtp", "-config", str(cfg), "-model", str(model)), str(work)))
        wait_for(lambda: engine.status == engine.READY)
        window._analysis_requested = True
        window._sync_engine_position(window.game.replay_position())
        # Exclude startup and the post-search budget check. Like the web
        # harness, measure from submitting the search to receiving a result.
        started = perf_counter()
        search = engine.request_search(player, max_visits=1024, include_analysis=True)
        wait_for(lambda: search in responses)
        elapsed = perf_counter() - started
        budget = engine.send_command("kata-get-param maxVisits")
        wait_for(lambda: budget in responses)
        if responses[budget] != "500" or not metrics or metrics[-1].visits != 1024:
            raise RuntimeError("Search visit budget not reached or not restored")
        if len(window._latest_ownership) != window.game.size ** 2 or window._candidate_list.count() < 8:
            raise RuntimeError("Incomplete desktop snapshot")
        candidates = []
        for index in range(8):
            item = window._candidate_list.item(index)
            vertex = item.data(QtCore.Qt.ItemDataRole.UserRole)
            move = window._analysis_data[vertex]
            if move.order != index or f"{move.winrate * 100:.1f}%" not in item.text() or (
                f"{move.score_lead:+.1f}" not in item.text()
            ):
                raise RuntimeError(f"Desktop rank or metrics mismatch: {item.text()}")
            candidates.append(dict(order=index, move=vertex, visits=move.visits, winrate=move.winrate,
                                   scoreLead=move.score_lead, pv=move.principal_variation))
        root = metrics[-1]
        return dict(
            engine="desktop-gtp", sgfSha256=digest(SGF), modelSha256=digest(model),
            currentPlayer=player, rules=window.game.rules, komi=float(window._controller.root.values("KM")[0]),
            timing=dict(totalMs=elapsed * 1000, vps=root.visits / elapsed),
            requestedRootVisits=1024, childVisits="shared tree child visits", moveInfos=candidates,
            rootInfo=dict(visits=root.visits, winrate=root.winrate, scoreLead=root.score_lead),
        )
    finally:
        window._analysis_requested = False
        engine.stop()
        if not engine._process.waitForFinished(3000) and engine.is_running:
            engine._process.kill()
            engine._process.waitForFinished(3000)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    if digest(args.model) != REFERENCE["modelSha256"] or digest(SGF) != REFERENCE["sgfSha256"]:
        parser.error("Expected the exact B11 weights and portable SGF from the KaTrain fixture")
    with tempfile.TemporaryDirectory() as work:
        snapshot = capture(args.engine.resolve(), args.model.resolve(), Path(work))
    print(json.dumps(snapshot, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
