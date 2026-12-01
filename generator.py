"""
generator.py - random puzzle generation with backtracking.

1. Backtracking (random value order) fills a complete valid grid.
2. Cells are blanked in random order. A cell stays blank only if the puzzle still has
   exactly one solution, so every generated puzzle is solvable and unambiguous.
"""
import random
from core import ALL, POP, build, propagate, _search, to_grid

# Target number of givens per level (the loop stops at the target or when no more cells can go)
CLUES = {"easy": 40, "medium": 32, "hard": 22}


def random_full_grid(rng):
    dom = [ALL] * 81
    sols = []
    _search(dom, 1, sols, [0], rng)
    return to_grid(sols[0])


def has_other_solution(grid, cell, value):
    """
    Uniqueness test that is cheaper than counting two solutions.
    The blanked cell is known to be able to take `value`; the puzzle stays unique
    iff NO solution exists with that cell forced to anything else.
    """
    dom, todo = build(grid)
    dom[cell] &= ~(1 << (value - 1))
    if not dom[cell]:
        return False
    if not dom[cell] & (dom[cell] - 1):
        todo.append(cell)
    if not propagate(dom, todo):
        return False
    sols = []
    _search(dom, 1, sols, [0])
    return bool(sols)


def generate(level="medium", seed=None):
    """Return (puzzle, solution) as lists of 81 ints."""
    rng = random.Random(seed)
    full = random_full_grid(rng)
    puzzle, clues = full[:], 81
    order = list(range(81))
    rng.shuffle(order)
    target = CLUES[level]
    for c in order:
        if clues <= target:
            break
        v = puzzle[c]
        puzzle[c] = 0
        if has_other_solution(puzzle, c, v):
            puzzle[c] = v
        else:
            clues -= 1
    return puzzle, full
