"""Desktop SGF and GTP parity checks using the portable KaTrain position."""

import json
import unittest
from pathlib import Path

from nightygo.engine import GtpEngine
from nightygo.model import WHITE, canonical_rules
from nightygo.sgf import parse_sgf
from nightygo.sgf_session import SgfGameSession


FIXTURES = Path(__file__).resolve().parents[1] / "scripts" / "browser-tests" / "fixtures"


class PortableRuleTests(unittest.TestCase):
    def test_sgf_replays_the_katrain_request_including_rules_and_history(self):
        query = json.loads((FIXTURES / "katrain-b11-query.json").read_text())
        tree = parse_sgf((FIXTURES / "candidate-comparison-katrain.sgf").read_text()).games[0]
        game = SgfGameSession(tree, start_at_end=True).game
        self.assertEqual(game.rules, "chinese-ogs")
        self.assertEqual(game.to_play, WHITE)
        self.assertEqual(json.loads(tree.values("RU")[0]), query["rules"])
        engine = GtpEngine()
        engine._status = engine.READY
        engine.sync_position(game.replay_position(), float(tree.values("KM")[0]), tree.values("RU")[0])
        self.assertEqual(
            [cmd.text for cmd in engine._queue],
            [f"boardsize {query['boardXSize']}", "clear_board", "kata-set-rules chinese-ogs",
             f"komi {query['komi']}"] + [f"play {color} {vertex}" for color, vertex in query["moves"]],
        )

    def test_only_the_complete_typed_descriptor_matches(self):
        rules = json.loads((FIXTURES / "katrain-b11-query.json").read_text())["rules"]
        reversed_rules = dict(reversed(list(rules.items())))
        self.assertEqual(canonical_rules(json.dumps(reversed_rules, indent=2)), "chinese-ogs")
        for changed in ({"ko": "SIMPLE"}, {"suicide": 0}, {"extra": True}):
            self.assertEqual(canonical_rules(json.dumps(rules | changed)), "")
        self.assertEqual(canonical_rules('{"ko":"POSITIONAL"}'), "")
        self.assertEqual(canonical_rules(json.dumps(rules) + "\nquit"), "")


class SearchBudgetTests(unittest.TestCase):
    def setUp(self):
        self.engine = GtpEngine()
        self.engine._status = self.engine.READY
        self.responses = []
        self.failures = []
        self.engine.responseReceived.connect(lambda *args: self.responses.append(args))
        self.engine.positionFailed.connect(self.failures.append)

    def respond(self, reply="", *, error=False):
        """Complete the next queued command without starting a GPU process."""
        command = self.engine._queue.popleft()
        self.engine._active_id = command.command_id
        self.engine._inflight[command.command_id] = command
        status = "?" if error else "="
        self.engine._response_lines = [f"{status}{command.command_id} {reply}"]
        self.engine._finish_response()
        return command.text

    def test_search_budget_is_scoped_and_returns_the_vertex_id(self):
        search_id = self.engine.request_search("w", max_visits=128, max_time=15)
        self.engine.send_command("showboard")
        self.assertEqual(self.respond('{"maxTime":1e20,"maxVisits":500}'), "kata-get-params")
        self.assertEqual(self.respond(), 'kata-set-params {"maxVisits":128,"maxTime":15}')
        self.assertEqual(self.respond("S5"), "kata-search W")
        self.assertEqual(self.responses, [(search_id, "kata-search W", "S5")])
        self.assertEqual(self.respond(), 'kata-set-params {"maxVisits":500,"maxTime":1e+20}')
        self.assertEqual(self.respond(), "showboard")

    def test_sync_or_budget_failure_never_plays_a_move(self):
        from nightygo.model import GoGame

        self.engine.sync_position(GoGame(9).replay_position(), 6.5)
        self.engine.request_search("B", max_visits=128)
        self.respond("Invalid board size", error=True)
        self.assertFalse(self.engine._queue)
        self.engine.request_search("B", max_visits=128)
        self.respond("not json")
        self.assertFalse(self.engine._queue)
        self.engine.request_search("B", max_visits=128)
        self.respond('{"maxTime":60,"maxVisits":500}')
        self.respond("Unsupported setting", error=True)
        self.assertEqual(self.respond(), 'kata-set-params {"maxVisits":500,"maxTime":60}')
        self.assertFalse(self.engine._queue)
        self.assertEqual(len(self.failures), 3)

    def test_search_rejection_does_not_emit_a_vertex_and_restores_limits(self):
        self.engine.request_search("W", max_visits=1024, include_analysis=True)
        self.respond('{"maxTime":15,"maxVisits":32}')
        self.respond()
        self.assertEqual(self.respond("Rejected", error=True),
                         "kata-search_analyze W 50 rootInfo true ownership true")
        self.assertEqual(self.respond(), 'kata-set-params {"maxVisits":32,"maxTime":15}')
        self.assertEqual(self.failures, ["Rejected"])
        self.assertFalse(self.responses)

    def test_invalid_or_concurrent_requests_send_no_extra_commands(self):
        self.assertIsNone(self.engine.request_search("B\nquit"))
        for invalid in (True, 0, -1, float("inf"), float("nan")):
            self.assertIsNone(self.engine.request_search("B", max_visits=invalid))
            self.assertIsNone(self.engine.request_search("W", max_time=invalid))
        self.assertFalse(self.engine._queue)
        self.assertIsNotNone(self.engine.request_search("B"))
        self.assertIsNone(self.engine.request_search("W"))
        self.assertEqual(self.respond("pass"), "kata-search B")
        self.assertFalse(self.engine._queue)
