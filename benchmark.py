"""
benchmark.py - times the solvers on easy / medium / hard puzzles and saves sample runs

Run:  python benchmark.py            (about 1 minute, the naive solver is stopped after 5 s per puzzle)
      python benchmark.py --quick    (fewer puzzles)
Writes results/benchmark.md and results/sample_<level>.txt / .dot
"""
import os
import statistics
import sys
import time

import core
import generator

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "results")
SAMPLE = core.parse("79..136.. 4...7.3.. 1..24.975 5..6..2.7 .7...18.. 8.692.5.. 6.1..2.53 3.....4.9 .24.35...")
CAP = 5.0                                           # time limit in seconds for the naive solver


def timeit(fn, reps):
    """Median of reps runs, in ms."""
    ts = []
    for _ in range(reps):
        t = time.perf_counter()
        fn()
        ts.append(time.perf_counter() - t)
    return statistics.median(ts) * 1000


def measure(p):
    row = {"clues": sum(1 for v in p if v)}
    # AC-3 only: the textbook version against the singleton queue version
    def tb():
        d, _ = core.build(p)
        core.ac3_textbook(d)

    def fast():
        d, t = core.build(p)
        core.propagate(d, t)
    row["ac_textbook"], row["ac_fast"] = timeit(tb, 20), timeit(fast, 200)
    # naive backtracking, one run only because it can be very slow
    t = time.perf_counter()
    g, nodes, to = core.solve_naive(p, node_cap=10**9, time_cap=CAP)
    row["naive_ms"], row["naive_nodes"], row["naive_to"] = (time.perf_counter() - t) * 1000, nodes, to
    # backtracking with MRV and forward checking
    t = time.perf_counter()
    g, nodes, to = core.solve_fc(p, node_cap=10**9, time_cap=CAP)
    row["fc_ms"], row["fc_nodes"], row["fc_to"] = (time.perf_counter() - t) * 1000, nodes, to
    # AC-3 + MAC + MRV, the solver the project actually uses
    row["mac_ms"] = timeit(lambda: core.solve(p), 50)
    T = core.solve_traced(p)
    row["guesses"], row["back"], row["ac_only"] = T.guesses, T.backtracks, T.ac_only
    return row


def cell(ms, to=False):
    return f">{CAP * 1000:.0f} (timeout)" if to else f"{ms:.3f}"


def main():
    quick = "--quick" in sys.argv
    n = 4 if quick else 10
    os.makedirs(OUT, exist_ok=True)
    lines = ["# Benchmark", "",
             f"{n} random unique puzzles per level (seeds 0..{n - 1}), all times in ms, Python {sys.version.split()[0]}.",
             f"Naive and FC runs are capped at {CAP:.0f} s. AC and MAC times are medians of repeated runs.", ""]
    lines += ["## Summary per level", "",
              "| Level | Givens | AC-3 only solves | Naive backtracking (median / max) | MRV + FC (median / max) "
              "| AC-3 + MAC + MRV (median / max) | Guesses (median / max) |",
              "|---|---|---|---|---|---|---|"]
    detail = []
    boards = {lv: [generator.generate(lv, seed=s)[0] for s in range(n)] for lv in ("easy", "medium", "hard")}
    boards["pdf sample"] = [SAMPLE]
    for lv, ps in boards.items():
        rows = [measure(p) for p in ps]
        med = lambda k: statistics.median(r[k] for r in rows)
        mx = lambda k: max(r[k] for r in rows)
        any_to = lambda k: any(r[k] for r in rows)
        lines.append(
            f"| {lv} | {int(med('clues'))} | {sum(r['ac_only'] for r in rows)}/{len(rows)} "
            f"| {med('naive_ms'):.2f} / {cell(mx('naive_ms'), any_to('naive_to'))} "
            f"| {med('fc_ms'):.2f} / {cell(mx('fc_ms'), any_to('fc_to'))} "
            f"| {med('mac_ms'):.3f} / {mx('mac_ms'):.3f} | {int(med('guesses'))} / {mx('guesses')} |")
        for k, r in enumerate(rows):
            detail.append(f"| {lv} #{k} | {r['clues']} | {r['guesses']} | {r['back']} | {r['naive_nodes']}{'+' if r['naive_to'] else ''} "
                          f"| {cell(r['naive_ms'], r['naive_to'])} | {r['fc_nodes']} | {cell(r['fc_ms'], r['fc_to'])} "
                          f"| {r['mac_ms']:.3f} |")
    lines += ["", "## AC-3 phase: textbook (1620 queued arcs) vs singleton queue", "",
              "| Level | Textbook AC-3 (ms) | Singleton-queue AC-3 (ms) | Speed-up |", "|---|---|---|---|"]
    for lv, ps in boards.items():
        a = statistics.median(measure_ac(p)[0] for p in ps)
        b = statistics.median(measure_ac(p)[1] for p in ps)
        lines.append(f"| {lv} | {a:.3f} | {b:.4f} | x{a / b:.0f} |")
    lines += ["", "## Per puzzle", "",
              "| Puzzle | Givens | Guesses | Backtracks | Naive nodes | Naive ms | FC nodes | FC ms | MAC ms |",
              "|---|---|---|---|---|---|---|---|---|"] + detail
    with open(os.path.join(OUT, "benchmark.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))

    # sample runs: the first puzzle of each level and the pdf board
    for lv, ps in boards.items():
        T = core.solve_traced(ps[0])
        stem = "sample_" + lv.replace(" ", "_")
        with open(os.path.join(OUT, stem + ".txt"), "w", encoding="utf-8") as f:
            f.write(core.report_text(ps[0], T))
        with open(os.path.join(OUT, stem + ".dot"), "w", encoding="utf-8") as f:
            f.write(core.cell_tree_dot(T))
    print(f"\nwrote {OUT}")


def measure_ac(p):
    def tb():
        d, _ = core.build(p)
        core.ac3_textbook(d)

    def fast():
        d, t = core.build(p)
        core.propagate(d, t)
    return timeit(tb, 10), timeit(fast, 100)


if __name__ == "__main__":
    main()
