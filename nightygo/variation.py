"""Explore an engine continuation without editing the SGF or the live game."""

from nightygo.model import BLACK, GoGame


class VariationPreview:
    def __init__(self, position: GoGame, vertices: tuple[str, ...]) -> None:
        self.game = position.fork()
        self.vertices: list[str] = []
        self.step = 0
        self.moves = []
        for vertex in vertices:
            try:
                if vertex.casefold() == "pass":
                    move = self.game.pass_turn()
                else:
                    column = "ABCDEFGHJKLMNOPQRSTUVWXYZ".index(vertex[0].upper())
                    move = self.game.play(column, position.size - int(vertex[1:]))
            except (ValueError, IndexError):
                break
            self.moves.append(move)
            self.vertices.append(vertex)
        for _ in self.moves:
            self.game.undo()
        if self.moves:
            self.seek(1)

    def seek(self, step: int) -> None:
        destination = max(0, min(len(self.moves), step))
        while self.step < destination:
            self.game.redo()
            self.step += 1
        while self.step > destination:
            self.game.undo()
            self.step -= 1

    def markers(self) -> list[list]:
        marks = {}
        for index, move in enumerate(self.moves[:self.step], 1):
            for captured in (*move.captured, *move.self_captured):
                marks.pop(captured, None)
            if move.point is not None and not move.self_captured:
                x, y = move.point
                dark = move.color == BLACK
                marks[move.point] = [y*self.game.size+x, str(index), "#ffffff" if dark else "#17202c",
                                     "#17202c" if dark else "#ffffff"]
        return list(marks.values())
