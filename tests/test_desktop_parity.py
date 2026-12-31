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
