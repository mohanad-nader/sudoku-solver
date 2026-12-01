# Sudoku CSP Solver (AI Assignment 2, Part B)

Sudoku solved as a Constraint Satisfaction Problem. Arc consistency (AC-3) does the reasoning, backtracking with maintained arc consistency (MAC) and minimum remaining values (MRV) handles whatever AC-3 cannot finish. Pure Python, GUI in pygame.

## Quick start

```
pip install -r requirements.txt     # only pygame
python main.py                      # GUI (same as python gui.py)
python tests.py                     # 12 tests, no window needed
python benchmark.py                 # timing table + sample runs with trees -> results/
```

Python 3.8 or newer. Nothing else is needed for the solver itself, pygame is only for the GUI.

## Files

| File | What it holds |
|---|---|
| `core.py` | CSP model, AC-3, backtracking (MAC + MRV), validation, traced solver, tree export, baseline solvers for the benchmark |
| `generator.py` | Random puzzle generation by backtracking, uniqueness-preserving cell removal |
| `gui.py` | pygame GUI for both modes, live checking, solver replay |
| `main.py` | Entry point |
| `benchmark.py` | Easy / medium / hard timing comparison, writes the sample runs |
| `tests.py` | Unit tests (AC-3 equivalence, solver agreement, uniqueness, replay) |
| `results/` | Output of `benchmark.py` and of the GUI's Export run button |

## Requirement map

| PDF requirement | Where |
|---|---|
| Mode 1: full game, GUI shows the AI solving | GUI tab 1, Solve (AI) |
| Mode 2: user inputs a board, agent solves it | GUI tab 2, type givens, Solve (AI) |
| Backtracking validates the input | `core.validate`, GUI Validate button, also runs before every Solve |
| Backtracking generates a solvable random puzzle | `generator.generate` |
| Show arc consistency | Candidate sets per cell in the replay, the AC-3 step log panel, Export steps |
| CSP representation, arcs, initial domain reduction, revise, singleton assignment, repeat | See "How it works" |
| Sample runs and arc consistency steps | `results/sample_*.txt`, GUI Export steps |
| Easy / intermediate / hard comparison with times | `results/benchmark.md` |
| Bonus: interactive board with per-number checking | Lock and play, Hint, Candidates (see below) |

## GUI guide

**Mode 1 (Generate and watch).** Pick Easy, Medium or Hard, press New puzzle. Then either press Solve (AI) and watch, or fill the board yourself.

**Mode 2 (Enter your own board).** Click a cell, type 1 to 9 (Backspace clears). Typed digits are givens. PDF sample loads the board from the assignment. Validate runs backtracking and reports one of: rule violation, no solution, solvable with several solutions, solvable with exactly one. Lock and play freezes the givens so you can play the board yourself.

**Replay controls.** Solve (AI) starts the replay. Play/Pause, Step (one solver event), Reset (back to your board), Slower/Faster (1 step/s up to instant). One step is one arc..

**Reading the board during a replay**

| Colour | Meaning |
|---|---|
| Small grey digits | The cell's remaining domain (candidates) |
| Yellow cell | Cell being revised right now (domain just lost a value) |
| Orange cell | The other end of that arc, the singleton that caused the removal |
| Red cell | Wipe-out, a domain became empty, search backtracks |
| Black bold digit | Given |
| Green digit | Singleton found by arc consistency |
| Purple digit | Value tried by the search (a guess) |

The side panel shows the phase (arc consistency or search with depth), values pruned, guesses and backtracks so far against the totals, arcs revised, solver time and a progress bar. The AC-3 steps panel lists the last arcs: which arc was revised, whether the domain changed, the new domain and how many arcs were added to the queue.

**Bonus: playing the board yourself.** Every number you enter is checked twice. First against the rules (conflicting cells turn red and the message names the row, column or box). Then against solvability with backtracking, so a number that breaks nothing but makes the board unfinishable is reported too, and wrong entries are marked in orange when the puzzle has a single solution. Hint fills one correct cell. Candidates shows live pencil marks computed by arc consistency on your current board. Completing the board stops the timer.

**Keys:** 1-9 enter, Backspace/Delete clear, arrows move, Space play/pause, Enter step, S solve, N new puzzle, C candidates.

## How it works

### CSP model

- Variables: 81 cells, index `row * 9 + col`.
- Domains: subsets of {1..9} stored as a 9-bit integer (`0b000010100` means {3, 5}).
- Constraints: `Xi != Xj` for every pair in the same row, column or box.
- Arcs: each cell has 20 peers, so there are 81 * 20 = 1620 directed arcs (810 pairs).
- Initial domain reduction: given cell gets the singleton of its digit, empty cell gets {1..9}.

### The assignment's loop, as implemented

1. Initial domain reduction (`build`).
2. Apply arc consistency until nothing changes (`propagate`, or `_prop_traced` when recording).
3. A cell whose domain is a singleton is assigned that value. In this code the singleton domain is the assignment, so step 3 needs no separate pass over the grid. The GUI colours the cell green the moment it happens.
4. If the board is full, stop. If not, repeat: pick a cell, try a value, re-run arc consistency (this is the backtracking part), undo on a wipe-out.

Arc consistency alone solves every easy board and some medium ones. It never solves hard ones, because for `!=` constraints AC-3 is the same inference as "a cell with one candidate removes that digit from its peers". It cannot see hidden singles or pairs. That is why the search phase exists, and why the report should say so.

### Search

`_search` picks the unassigned cell with the fewest candidates (MRV), tries each value, runs arc consistency after each guess (MAC), and backtracks when any domain empties. The domain list is copied per branch (81 small ints), so undoing is just dropping the copy.

### Validation and generation

- `validate`: direct rule check first (names the offending row, column or box), then backtracking asks for up to two solutions. Zero means unsolvable, one means unique, two means several.
- `generate`: backtracking with random value order fills a complete grid. Cells are then blanked in random order and a cell only stays blank if the puzzle still has exactly one solution. Targets are 40 givens (easy), 32 (medium) and 22 (hard). Hard ends at 23 to 26 givens in practice because removal stops when no cell can go without creating a second solution.

### Arc consistency steps

The lab asks for the steps of arc consistency (a log, not a tree). `core._ac3_traced` is plain AC-3 with a queue of arcs. It starts with all 1620 arcs, and for every arc it pops it records one numbered line:

```
  41. arc (R1C3, R1C1): D(R1C3) {1,2,3,4,5,6,7,8,9} -> {1,2,3,4,5,6,8,9}   arcs added: (R1C2,R1C3)
  42. arc (R1C3, R1C2): D(R1C3) {1,2,3,4,5,6,8,9} -> {1,2,3,4,5,6,8}   arcs added: (R1C1,R1C3)
  43. arc (R1C3, R1C4): no change, D(R1C3) = {1,2,3,4,5,6,8}
```

When the domain changed, the arcs (Xk, Xi) for the other neighbours are added to the queue unless they are already waiting there. The same log is shown live in the GUI and saved by Export steps and by `benchmark.py` (`results/sample_*.txt`, section `ARC CONSISTENCY STEPS`). After the AC-3 phase the search phase is listed as guess / wipe-out / backtrack lines.

Two extra views are still in `core.py` (not needed for the lab): `arc_tree_text` (cause tree of the removals) and `cell_tree_text` / `cell_tree_dot` (Graphviz).

## Speed notes

Things applied on purpose, with the measured effect where there is one:

1. **Singleton-only arc queue.** For `Xi != Xj`, revising an arc can only remove a value when `D(Xj)` is a single value. So the fast `propagate` queues only cells that just became singletons and strips their bit from 20 peers, instead of queueing 1620 arcs and looping over value pairs. Same fixed point (tested against the textbook version on 150 boards). AC phase: about 3.5 to 5 ms textbook, 0.03 to 0.06 ms here, a 60 to 150 times difference.
2. **Bitmask domains.** Remove a value, test membership, intersect and detect a singleton (`d & (d - 1) == 0`) are single integer operations. No sets, no per-value loops.
3. **Precomputed peers, units and a popcount table.** Built once at import. `POP[d]` beats `bin(d).count("1")` in the MRV loop.
4. **MRV loop stops at 2.** No cell can have fewer than 2 candidates once singletons are excluded, so the scan breaks as soon as it sees one.
5. **Uniqueness test in the generator forces the removed cell to differ.** Instead of counting two solutions for every blanked cell, it asks whether a solution exists with that cell forced to any other digit. That search dies much earlier.
6. **Two propagation paths.** The hot path (`propagate`) has no logging branches. The traced path (`_prop_traced`) is only used when a replay or tree is needed.
7. **GUI never solves while drawing.** The solver runs once, produces the event list, and the replay just applies events. Speed is events per frame, so instant mode is a single loop.
8. **Pre-rendered digit glyphs.** Text is rendered once per digit, size and colour and then blitted. Pencil marks cost one blit each.
9. **Live check is two cheap calls.** Rule check over 27 units plus one solve of about 0.1 to 0.3 ms.

## Benchmark (this run, my machine, Python 3.12)

10 unique puzzles per level, times in ms (median / max). Your numbers will differ, run `python benchmark.py` and use your own for the report.

| Level | Givens | AC-3 alone solves | Naive backtracking | MRV + forward checking | AC-3 + MAC + MRV | Guesses |
|---|---|---|---|---|---|---|
| easy | 40 | 10/10 | 0.07 / 0.13 | 0.11 / 0.17 | 0.061 / 0.095 | 0 / 0 |
| medium | 32 | 4/10 | 0.29 / 0.94 | 0.13 / 0.20 | 0.068 / 0.090 | 1 / 6 |
| hard | 23 | 0/10 | 7.26 / 1000 | 0.34 / 0.84 | 0.137 / 0.344 | 19 / 79 |

Read it honestly: on easy boards the naive solver is as fast as anything, because there is almost nothing to search. The gap opens on hard boards, where naive worst case is three orders of magnitude slower and has no upper bound (the benchmark caps it at 5 s). `results/benchmark.md` has the per-puzzle node counts.

## Report checklist (PDF section 3.1)

- **Sample runs and arc consistency steps:** use `results/sample_easy.txt`, `sample_medium.txt`, `sample_hard.txt`, `sample_pdf_sample.txt`. Put the first lines of the step log in the report and the full log in an appendix. GUI screenshots of the yellow/orange revision highlights go well next to it.
- **Easy / intermediate / hard comparison:** `results/benchmark.md`.
- **Data structures:** 81-int list of 9-bit domains, precomputed `PEERS` (81 tuples of 20), `UNITS` (27 lists of 9), singleton work stack (list) and BFS deque in the traced path, popcount table, event list of tuples, per-cell `cause` list for the tree.
- **Algorithms:** AC-3 (textbook and singleton-queue form), backtracking with MAC and MRV, forward-checking and naive backtracking as baselines, backtracking generator with uniqueness check.
- **Assumptions to state:**
  - Arcs exist between all pairs in a unit, as the PDF specifies, giving 1620 directed arcs.
  - A singleton domain counts as assigned.
  - Generated puzzles have exactly one solution. Boards typed in Mode 2 may have several, and are accepted.
  - Difficulty is defined by number of givens and confirmed by the guesses column.
  - The board in the PDF, as read from the figure, is solvable but has more than one solution (the GUI reports this). If your copy differs in a digit, the validator will say so.
- **Extra work:** both baselines, the textbook-vs-fast AC comparison, the live solvability check, hints, pencil marks, optional tree export to Graphviz, tests.

## Questions you may get in the discussion

- *Why is AC-3 not enough for hard boards?* Pairwise `!=` arc consistency only removes a digit from a cell when a peer is already fixed. It has no way to say "this digit can only go in one cell of the row".
- *What is the difference between forward checking and MAC?* Forward checking prunes the peers of the assigned cell once. MAC keeps cascading: a peer that becomes a singleton prunes its own peers, until the fixed point.
- *Why MRV?* The cell with the fewest candidates is the most likely to fail early, so failures are found higher in the tree.
- *Complexity of your AC-3?* Each cell becomes a singleton at most once, and then costs 20 peer checks, so at most 81 * 20 = 1620 constant-time arc revisions. Generic AC-3 is O(e * d^3) with e = 1620 and d = 9.
- *Does the order arcs are processed change the result?* The order changes the trace and the tree shape, never the final domains. The arc-consistent closure is unique.

## Notes

- The solver time shown in the GUI is the compute time of the traced solve, not the replay time.
- "Singletons found" in the stats counts the search phase too, so it can exceed the number of cells the AC-only tree shows.
- If fonts look off, pygame falls back to its default font. Nothing breaks.
- Headless check: `SDL_VIDEODRIVER=dummy python tests.py`.
