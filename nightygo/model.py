"""Core Go rules and mutable game state, independent of the user interface."""

import json
from copy import copy
from dataclasses import dataclass

BLACK = 1
EMPTY = 0
WHITE = 2

Point = tuple[int, int]
Board = tuple[tuple[int, ...], ...]


# KataGo's named presets. Plain Chinese and the online OGS/KGS variant
# use different ko rules. Unknown or absent RU keeps the desktop default.
_RULE_ALIASES = {
    "japanese": "japanese", "korean": "korean", "chinese": "chinese",
    "chineseogs": "chinese-ogs", "chinesekgs": "chinese-ogs",
    "aga": "aga", "bga": "bga", "french": "aga", "agabutton": "aga-button",
    "nz": "new-zealand", "newzealand": "new-zealand", "tromptaylor": "tromp-taylor",
    "ing": "ing", "goe": "ing", "stonescoring": "stone-scoring",
    "ancientarea": "stone-scoring", "ancientterritory": "ancient-territory",
}


# A portable SGF can spell out the complete KataGo preset instead of using
# an alias unrecognised by KaTrain. Never forward arbitrary SGF text to GTP.
_CHINESE_OGS = {
    "friendlyPassOk": True, "hasButton": False, "ko": "POSITIONAL",
    "scoring": "AREA", "suicide": False, "tax": "NONE", "whiteHandicapBonus": "N",
}


def canonical_rules(name: str) -> str:
    """Return the KataGo preset corresponding to an SGF name or rules object."""
    if name.lstrip().startswith("{"):
        try:
            rules = json.loads(name)
        except (ValueError, RecursionError):
            return ""
        # In Python, 0 == False and 1 == True. Accept actual JSON booleans only.
        if rules == _CHINESE_OGS and all(type(rules[k]) is type(v) for k, v in _CHINESE_OGS.items()):
            return "chinese-ogs"
        return ""
    normalized = name.strip().casefold().replace("-", "").replace("_", "").replace(" ", "")
    return _RULE_ALIASES.get(normalized, "")


class IllegalMove(ValueError):
    """Raised when a move violates basic Go rules."""


@dataclass(frozen=True)
class Move:
    """A placed stone or pass, plus any stones captured by the move."""

    color: int
    point: Point | None
    captured: tuple[Point, ...] = ()
    self_captured: tuple[Point, ...] = ()


@dataclass(frozen=True)
class ReplayPosition:
    """Setup board and all moves since the last SGF placement edit."""

    initial_board: Board
    moves: tuple[Move, ...]


@dataclass(frozen=True)
class _Snapshot:
    board: Board
    to_play: int
    black_captures: int
    white_captures: int
    last_move: Move | None
    consecutive_passes: int
    is_finished: bool


class GoGame:
    """A Go position with captures, ruleset-specific repetition checks, and passes."""

    def __init__(self, size: int = 19, rules: str = "") -> None:
        if size < 2 or size > 25:
            raise ValueError("Board size must be between 2 and 25")
        self.size = size
        self.rules = canonical_rules(rules)
        self._allow_self_capture = self.rules in {"new-zealand", "tromp-taylor", "ing"}
        self._positional_ko = self.rules in {"chinese-ogs", "tromp-taylor", "ing"}
        self._situational_ko = self.rules in {"aga", "bga", "aga-button", "new-zealand"}
        self._board: Board = tuple(tuple(EMPTY for _ in range(size)) for _ in range(size))
        self.to_play = BLACK
        self.captures = {BLACK: 0, WHITE: 0}
        self.moves: list[Move] = []
        self.last_move: Move | None = None
        self.is_finished = False
        self._consecutive_passes = 0
        self._position_history = [(self._board, self.to_play)]
        self._undo_stack: list[_Snapshot] = []
        self._redo_stack: list[Move] = []

    @property
    def board(self) -> Board:
        """Return the current immutable board snapshot, indexed as [row][column]."""
        return self._board

    @property
    def previous_board(self) -> Board | None:
        """Previous position in the current setup segment, for ko adjudication."""
        return self._position_history[-2][0] if len(self._position_history) >= 2 else None

    def fork(self) -> "GoGame":
        """Copy mutable game history; immutable boards and moves can be shared."""
        clone = copy(self)
        clone.captures = self.captures.copy()
        clone.moves = self.moves.copy()
        clone._position_history = self._position_history.copy()
        clone._undo_stack = self._undo_stack.copy()
        clone._redo_stack = []
        return clone

    def replay_position(self) -> ReplayPosition:
        """Return the move history rooted at the latest actual setup position."""
        move_count = len(self._position_history) - 1
        return ReplayPosition(self._position_history[0][0], tuple(self.moves[len(self.moves) - move_count:]))

    @property
    def can_undo(self) -> bool:
        """Whether at least one move can be undone."""
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        """Whether an undone move can be replayed from this position."""
        return bool(self._redo_stack)

    def set_setup_stones(
        self,
        black: tuple[Point, ...] = (),
        white: tuple[Point, ...] = (),
        empty: tuple[Point, ...] = (),
        to_play: int | None = None,
    ) -> None:
        """Apply SGF setup points and reset repetition history at this node."""
        candidate = [list(row) for row in self._board]
        for x, y in empty:
            self._validate_setup_point(x, y)
            candidate[y][x] = EMPTY
        for x, y in black:
            self._validate_setup_point(x, y)
            candidate[y][x] = BLACK
        for x, y in white:
            self._validate_setup_point(x, y)
            candidate[y][x] = WHITE
        if to_play is not None and to_play not in (BLACK, WHITE):
            raise ValueError("to_play must be BLACK or WHITE")

        self._board = tuple(tuple(row) for row in candidate)
        if to_play is not None:
            self.to_play = to_play
        self.last_move = None
        self._consecutive_passes = 0
        self.is_finished = False
        self._position_history = [(self._board, self.to_play)]
        self._undo_stack.clear()
        self._redo_stack.clear()

    def set_player_to_play(self, color: int) -> None:
        """Set the next color explicitly, as required by SGF PL or move nodes."""
        if color not in (BLACK, WHITE):
            raise ValueError("color must be BLACK or WHITE")
        self.to_play = color
        self._position_history[-1] = (self._board, color)

    def _validate_setup_point(self, x: int, y: int) -> None:
        if not (0 <= x < self.size and 0 <= y < self.size):
            raise ValueError(f"Setup point {(x, y)} is outside the board")

    def play(self, x: int, y: int) -> Move:
        """Play at (x, y), capture surrounded groups, and advance the turn."""
        if self.is_finished:
            raise IllegalMove("The game has ended after two passes")
        if not (0 <= x < self.size and 0 <= y < self.size):
            raise IllegalMove("The point is outside the board")
        if self._board[y][x] != EMPTY:
            raise IllegalMove("The point is already occupied")

        color = self.to_play
        opponent = self._opponent(color)
        candidate = [list(row) for row in self._board]
        candidate[y][x] = color
        captured: list[Point] = []
        checked_groups: set[Point] = set()

        for neighbor in self._neighbors(x, y):
            nx, ny = neighbor
            if candidate[ny][nx] != opponent or neighbor in checked_groups:
                continue
            group, liberties = self._group_and_liberties(candidate, neighbor)
            checked_groups.update(group)
            if not liberties:
                captured.extend(group)
                for stone_x, stone_y in group:
                    candidate[stone_y][stone_x] = EMPTY

        own_group, own_liberties = self._group_and_liberties(candidate, (x, y))
        self_captured = ()
        if not own_liberties:
            if not self._allow_self_capture or len(own_group) == 1:
                raise IllegalMove("Suicide moves are not allowed")
            self_captured = tuple(sorted(own_group))
            for sx, sy in self_captured:
                candidate[sy][sx] = EMPTY

        new_board = tuple(tuple(row) for row in candidate)
        if self._positional_ko and any(new_board == position for position, _ in self._position_history):
            raise IllegalMove("The move violates positional superko")
        if self._situational_ko and (new_board, opponent) in self._position_history:
            raise IllegalMove("The move violates situational superko")
        if new_board == self.previous_board:
            raise IllegalMove("The move violates the simple ko rule")

        move = Move(color, (x, y), tuple(sorted(captured)), self_captured)
        self._undo_stack.append(self._snapshot())
        self._board = new_board
        self.to_play = opponent
        self.captures[color] += len(captured)
        self.captures[opponent] += len(self_captured)
        self.moves.append(move)
        self.last_move = move
        self._consecutive_passes = 0
        self._position_history.append((new_board, self.to_play))
        self._redo_stack.clear()
        return move

    def pass_turn(self) -> Move:
        """Pass and finish the game after two consecutive passes."""
        if self.is_finished:
            raise IllegalMove("The game has already ended")
        move = Move(self.to_play, None)
        self._undo_stack.append(self._snapshot())
        self.moves.append(move)
        self.last_move = move
        self.to_play = self._opponent(self.to_play)
        self._consecutive_passes += 1
        self.is_finished = self._consecutive_passes >= 2
        self._position_history.append((self._board, self.to_play))
        self._redo_stack.clear()
        return move

    def undo(self) -> Move:
        """Undo the most recent move and restore the complete prior state."""
        if not self._undo_stack:
            raise IllegalMove("There are no moves to undo")
        undone = self.moves.pop()
        snapshot = self._undo_stack.pop()
        self._board = snapshot.board
        self.to_play = snapshot.to_play
        self.captures[BLACK] = snapshot.black_captures
        self.captures[WHITE] = snapshot.white_captures
        self.last_move = snapshot.last_move
        self._consecutive_passes = snapshot.consecutive_passes
        self.is_finished = snapshot.is_finished
        self._position_history.pop()
        self._redo_stack.append(undone)
        return undone

    def redo(self) -> Move:
        """Replay the most recently undone move, if it remains legal."""
        if not self._redo_stack:
            raise IllegalMove("There are no moves to redo")
        move = self._redo_stack.pop()
        remaining = self._redo_stack.copy()
        try:
            if move.color != self.to_play:
                raise IllegalMove("The move cannot be redone from this position")
            replayed = self.pass_turn() if move.point is None else self.play(*move.point)
        except IllegalMove:
            self._redo_stack = remaining + [move]
            raise
        self._redo_stack = remaining
        return replayed

    def _snapshot(self) -> _Snapshot:
        return _Snapshot(
            board=self._board,
            to_play=self.to_play,
            black_captures=self.captures[BLACK],
            white_captures=self.captures[WHITE],
            last_move=self.last_move,
            consecutive_passes=self._consecutive_passes,
            is_finished=self.is_finished,
        )

    @staticmethod
    def _opponent(color: int) -> int:
        return WHITE if color == BLACK else BLACK

    def _neighbors(self, x: int, y: int) -> tuple[Point, ...]:
        points = ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
        return tuple((nx, ny) for nx, ny in points if 0 <= nx < self.size and 0 <= ny < self.size)

    def _group_and_liberties(
        self, board: list[list[int]], start: Point
    ) -> tuple[set[Point], set[Point]]:
        color = board[start[1]][start[0]]
        group = {start}
        liberties: set[Point] = set()
        pending = [start]
        while pending:
            x, y = pending.pop()
            for point in self._neighbors(x, y):
                px, py = point
                value = board[py][px]
                if value == EMPTY:
                    liberties.add(point)
                elif value == color and point not in group:
                    group.add(point)
                    pending.append(point)
        return group, liberties
