"""Run:  python tests.py   (no pygame window needed)"""
import os
import random
import unittest

import core
import generator

SAMPLE = core.parse("79..136.. 4...7.3.. 1..24.975 5..6..2.7 .7...18.. 8.692.5.. 6.1..2.53 3.....4.9 .24.35...")


def valid_solution(g):
    return all(sorted(g[c] for c in u) == list(range(1, 10)) for u in core.UNITS)


class Geometry(unittest.TestCase):
    def test_peers_and_arcs(self):
        self.assertTrue(all(len(p) == 20 for p in core.PEERS))
        self.assertEqual(core.NUM_ARCS, 1620)
        self.assertTrue(all(i not in core.PEERS[i] for i in range(81)))


class ArcConsistency(unittest.TestCase):
    def test_fast_matches_textbook(self):
        rng = random.Random(1)
        for n in range(150):
            p, _ = generator.generate(rng.choice(["easy", "medium", "hard"]), seed=n)
            if n % 3 == 0:                          # also try half-empty and noisy boards
                p = [v if rng.random() < 0.6 else 0 for v in p]
            d1, t1 = core.build(p)
            d2, _ = core.build(p)
            ok1 = core.propagate(d1, t1)
            ok2, _ = core.ac3_textbook(d2)
            self.assertEqual(ok1, ok2)
            if ok1:
                self.assertEqual(d1, d2)

    def test_conflicting_givens_wipe_out(self):
        g = [0] * 81
        g[0] = g[1] = 5
        d, t = core.build(g)
        self.assertFalse(core.propagate(d, t))


class Solvers(unittest.TestCase):
    def test_pdf_sample(self):
        sols, _ = core.solve(SAMPLE)
        self.assertTrue(valid_solution(sols[0]))
        self.assertTrue(all(not v or s == v for v, s in zip(SAMPLE, sols[0])))

    def test_all_solvers_agree_on_unique_puzzles(self):
        for n in range(12):
            p, full = generator.generate(["easy", "medium", "hard"][n % 3], seed=100 + n)
            self.assertEqual(core.solve(p)[0][0], full)
            self.assertEqual(core.solve_traced(p).solution, full)
            self.assertEqual(core.solve_fc(p)[0], full)
            naive = core.solve_naive(p, node_cap=400_000, time_cap=5)
            if not naive[2]:
                self.assertEqual(naive[0], full)

    def test_validate(self):
        self.assertEqual(core.validate(SAMPLE)[0], "multiple")
        bad = SAMPLE[:]
        bad[2] = 7                                  # second 7 in row 1
        self.assertEqual(core.validate(bad)[0], "conflict")
        dead = [0] * 81                             # no rule broken, still unsolvable
        dead[0:8] = [1, 2, 3, 4, 5, 6, 7, 8]
        dead[17] = 9                                # R2C9=9 kills the last cell of row 1 and box 3
        self.assertEqual(core.validate(dead)[0], "unsolvable")
        self.assertEqual(core.validate([0] * 81)[0], "empty")


class Generator(unittest.TestCase):
    def test_unique_and_solvable(self):
        for lv in ("easy", "medium", "hard"):
            for s in range(5):
                p, full = generator.generate(lv, seed=s)
                sols, _ = core.solve(p, limit=2)
                self.assertEqual(len(sols), 1)
                self.assertEqual(sols[0], full)
                self.assertLessEqual(sum(1 for v in p if v), generator.CLUES[lv] + 6)


class Trace(unittest.TestCase):
    def test_replay_reaches_solution(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        try:
            import gui
        except ImportError:
            self.skipTest("pygame not installed")
        for n in range(10):
            p, full = generator.generate("hard", seed=300 + n)
            T = core.solve_traced(p)
            r = gui.Replay(T, p)
            while not r.done:
                r.apply_next()
            self.assertEqual(core.to_grid(r.dom), full)

    def test_trees(self):
        T = core.solve_traced(SAMPLE)
        self.assertIn("ARC CONSISTENCY TREE", core.arc_tree_text(T))
        self.assertIn("digraph", core.cell_tree_dot(T))
        self.assertTrue(core.report_text(SAMPLE, T))


if __name__ == "__main__":
    unittest.main(verbosity=1)
