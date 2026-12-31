"""The five puzzles of the Judge challenge, from easy to hard.

They were chosen because the right answer is often not the obvious one: sometimes all wrong blocks can stay if a waiting
block is rotated, and sometimes a block that is in its planned place has to come out.
"""
from dataclasses import dataclass, replace

from backend.explore.solid import Case

Lying = tuple[int, int, int, int, int]  # a block on the floor: its corner, and its size the way it lies


@dataclass(frozen=True)
class Puzzle:
    name: str
    size: tuple[int, int, int]
    plan: tuple[tuple[int, int, int, int, int, int], ...]
    mixups: tuple[tuple[Lying, ...], ...]  # ready-made wrong places for the blocks that are already in the box

    @property
    def case(self) -> Case:
        """The puzzle with everything in its planned place."""
        return Case(self.size, tuple("ABCDEFGH"[:len(self.plan)]), self.plan, self.plan[:len(self.mixups[0])])


PUZZLES = (
    Puzzle("Warm-up", (4, 3, 2),
           ((3, 0, 0, 1, 3, 2), (2, 0, 0, 1, 1, 2), (0, 0, 0, 2, 1, 2), (0, 1, 0, 3, 2, 1), (0, 1, 1, 3, 2, 1)),
           (((3, 0, 1, 3, 2), (2, 1, 1, 1, 2)),
            ((1, 0, 3, 1, 2), (0, 1, 1, 1, 2)),
            ((0, 0, 1, 3, 2), (3, 1, 1, 2, 1)),
            ((0, 1, 3, 2, 1), (3, 1, 1, 1, 2)),
            ((1, 0, 1, 3, 2), (3, 0, 1, 2, 1)),
            ((0, 0, 3, 2, 1), (2, 2, 1, 1, 2)))),
    Puzzle("Tall box", (4, 3, 3),
           ((1, 0, 0, 2, 2, 2), (0, 0, 0, 1, 2, 3), (0, 2, 0, 3, 1, 2), (1, 0, 2, 3, 3, 1), (3, 0, 0, 1, 3, 1), (3, 0, 1, 1, 3, 1)),
           (((1, 1, 2, 2, 2), (0, 0, 1, 2, 3), (3, 1, 1, 2, 3)),
            ((2, 0, 2, 2, 2), (1, 1, 1, 2, 3), (0, 0, 2, 1, 3)),
            ((1, 0, 2, 2, 2), (3, 0, 1, 2, 3), (0, 0, 1, 3, 2)))),
    Puzzle("Long box", (5, 3, 2),
           ((0, 1, 0, 2, 2, 1), (0, 0, 0, 2, 1, 2), (2, 0, 0, 3, 1, 1), (3, 0, 1, 2, 3, 1), (2, 1, 0, 3, 2, 1), (0, 1, 1, 3, 2, 1)),
           (((3, 2, 2, 1, 2), (0, 0, 2, 1, 2), (0, 2, 3, 1, 1)),
            ((0, 2, 2, 1, 2), (0, 1, 2, 1, 2), (1, 0, 3, 1, 1)),
            ((3, 0, 2, 2, 1), (2, 0, 1, 2, 2), (2, 2, 3, 1, 1)))),
    Puzzle("Square box", (4, 4, 2),
           ((3, 0, 0, 1, 2, 1), (3, 2, 0, 1, 2, 2), (1, 0, 0, 2, 3, 1), (1, 0, 1, 3, 2, 1), (0, 0, 0, 1, 3, 2), (0, 3, 0, 3, 1, 2)),
           (((2, 3, 1, 1, 2), (2, 0, 1, 2, 2), (0, 2, 3, 1, 2)),
            ((3, 2, 1, 1, 2), (3, 0, 1, 2, 2), (2, 1, 1, 3, 2)),
            ((3, 1, 1, 2, 1), (0, 2, 2, 2, 1), (2, 0, 1, 3, 2)))),
    Puzzle("Big box", (4, 4, 3),
           ((1, 3, 0, 3, 1, 1), (1, 1, 0, 2, 2, 2), (2, 0, 0, 1, 1, 3), (3, 0, 0, 1, 3, 2), (0, 0, 0, 2, 1, 3), (1, 1, 2, 3, 3, 1),
            (1, 3, 1, 3, 1, 1), (0, 1, 0, 1, 3, 3)),
           (((3, 1, 1, 3, 1), (0, 0, 2, 2, 2), (3, 0, 1, 1, 3), (2, 1, 1, 2, 3)),
            ((0, 3, 1, 1, 3), (1, 1, 2, 2, 2), (0, 0, 3, 1, 1), (3, 0, 1, 3, 2)),
            ((1, 3, 1, 1, 3), (2, 0, 2, 2, 2), (0, 2, 1, 1, 3), (0, 1, 2, 1, 3)))),
)


def situation(number: int, places) -> Case:
    """Puzzle `number`, counted from 1, with the blocks in the box lying on the floor like this."""
    case = PUZZLES[number - 1].case
    return replace(case, loaded=tuple((x, y, 0, *size) for x, y, *size in places))
