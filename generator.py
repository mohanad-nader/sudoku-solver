"""
generator.py - random puzzle generator (uses backtracking)

1. backtracking with a random value order fills a complete valid grid
2. cells are then removed in random order, and a cell stays empty only if the
   puzzle still has exactly one solution, so every puzzle is solvable
"""
import random
from core import ALL, POP, build, propagate, _search, to_grid

# how many givens we aim for (it stops earlier if no more cells can be removed)
CLUES = {"easy": 40, "medium": 32, "hard": 22}


def random_full_grid(rng):
    dom = [ALL] * 81
    sols = []
    _search(dom, 1, sols, [0], rng)
    return to_grid(sols[0])


def has_other_solution(grid, cell, value):
    """
    True if the puzzle still has a solution after forcing `cell` to be something
    other than `value`. That is cheaper than counting two solutions: the puzzle
    is unique exactly when this returns False.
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
    """Returns (puzzle, solution), both lists of 81 ints."""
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
        if has_other_solution(puzzle, c, v):      # removing it made the puzzle ambiguous, put it back
            puzzle[c] = v
        else:
            clues -= 1
    return puzzle, full
