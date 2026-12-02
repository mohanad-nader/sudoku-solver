"""
gui.py - pygame window for the Sudoku CSP solver

Mode 1: generate a random puzzle (backtracking) and watch the AI solve it.
Mode 2: type your own board, validate it, then let the AI solve it or play it yourself.

Run with:  python gui.py
"""
import os
import random
import time
from collections import deque

import pygame

import core
import generator

# ---------- sizes ----------
W, H = 1180, 700
BX, BY, CELL = 44, 98, 56                  # board top-left corner and cell size (labels sit outside it)
PX, PW = 592, 556                          # right column
HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")

# the board from the assignment pdf
SAMPLE = core.parse("79..136.. 4...7.3.. 1..24.975 5..6..2.7 .7...18.. 8.692.5.. 6.1..2.53 3.....4.9 .24.35...")

SPEEDS = [1, 3, 10, 30, 100, 300, 1000, 5000, 0]       # steps per second, 0 means instant
GIVEN, SINGLE, GUESS = 1, 2, 3                          # what kind of digit a cell shows in the replay

# ---------- colors ----------
C = dict(bg=(243, 245, 248), card=(255, 255, 255), line=(218, 222, 229),
         ink=(28, 32, 38), sub=(112, 120, 132),
         thin=(206, 211, 219), thick=(30, 34, 40), cell=(255, 255, 255),
         peer=(238, 242, 250), sel=(255, 233, 160), same=(214, 227, 255),
         given=(28, 32, 38), user=(36, 99, 235), single=(20, 140, 80), guess=(140, 66, 200),
         bad=(214, 48, 48), bad_bg=(255, 222, 222), cur=(255, 226, 120), via=(255, 192, 140), now=(234, 241, 255),
         btn=(232, 236, 242), hover=(220, 226, 235), accent=(36, 99, 235), on_accent=(255, 255, 255),
         ok=(20, 140, 80), warn=(206, 112, 16))


# ---------- replay of a traced solve ----------

class Replay:
    """Applies the solver's events one step at a time to a copy of the domains."""

    def __init__(self, T, grid):
        self.T, self.grid = T, grid
        self.idx = 0                           # next event to apply
        self.dom = [core.ALL] * 81
        self.kind = [0] * 81                   # GIVEN / SINGLE / GUESS for settled cells
        self.stack = []                        # saved (dom, kind) before each guess
        self.cur = self.via = None             # the two cells of the arc being shown
        self.wipe = False
        self.depth = 0
        self.cnt = {"arc": 0, "remove": 0, "guess": 0, "backtrack": 0}
        self.queue = core.NUM_ARCS             # arcs still waiting in the AC-3 queue
        self.log = deque(maxlen=30)            # [step number or None, event, single/wipe event of that arc]
        self.playing = False
        self.budget = 0.0                      # leftover steps between frames
        self.searching = False
        # the givens are on the board from the start, so the first step is the first arc
        while not self.done and self.T.events[self.idx][0] == "given":
            self.apply(self.T.events[self.idx], grouped=True)
            self.idx += 1

    @property
    def done(self):
        return self.idx >= len(self.T.events)

    def apply_next(self):
        """One step. For an arc that is the arc plus the change it caused."""
        ev = self.T.events[self.idx]
        self.idx += 1
        self.apply(ev, grouped=False)
        if ev[0] == "arc":
            while not self.done and self.T.events[self.idx][0] in ("remove", "single", "wipe"):
                self.apply(self.T.events[self.idx], grouped=True)
                self.idx += 1

    def apply(self, ev, grouped):
        t = ev[0]
        self.wipe = False
        if t == "given":
            self.dom[ev[1]] = 1 << (ev[2] - 1)
            self.kind[ev[1]] = GIVEN
        elif t == "arc":
            self.cur, self.via = ev[1], ev[2]
            self.cnt["arc"] += 1
            self.queue += len(ev[5]) - 1
        elif t == "remove":
            self.dom[ev[1]] &= ~(1 << (ev[2] - 1))
            self.cur, self.via = ev[1], ev[3]
            self.cnt["remove"] += 1
        elif t == "single":
            self.kind[ev[1]] = SINGLE
        elif t == "wipe":
            self.cur, self.via, self.wipe = ev[1], ev[2], True
        elif t == "guess":
            self.stack.append((self.dom[:], self.kind[:]))
            self.dom[ev[1]] = 1 << (ev[2] - 1)
            self.kind[ev[1]] = GUESS
            self.cur, self.via, self.depth = ev[1], None, ev[3]
            self.cnt["guess"] += 1
            self.searching = True
        elif t == "backtrack":
            self.dom, self.kind = self.stack.pop()
            self.cur, self.via, self.depth = ev[1], None, ev[3] - 1
            self.cnt["backtrack"] += 1
        else:
            self.cur = self.via = None
        # givens are not logged, and what an arc caused is written on that arc's own entry
        if t == "given" or (t == "remove" and grouped):
            return
        if grouped:
            self.log[-1][2] = ev
            return
        self.log.append([self.cnt["arc"] if t == "arc" else None, ev, None])

    def phase(self):
        if self.done:
            return "Solved" if self.T.solution else "No solution"
        if self.searching:
            return f"Search, guess depth {self.depth}"
        return "Arc consistency (AC-3)"


# ---------- button ----------

class Button:
    def __init__(self, rect, label, fn, show=None, active=None, enabled=None, primary=False):
        self.rect, self.label, self.fn = rect, label, fn
        self.show = show or (lambda: True)
        self.active = active or (lambda: False)
        self.enabled = enabled or (lambda: True)
        self.primary = primary

    def text(self):
        return self.label() if callable(self.label) else self.label


# ---------- the app ----------

class App:
    def __init__(self):
        pygame.init()
        pygame.display.set_caption("Sudoku CSP Solver")
        self.screen = pygame.display.set_mode((W, H))
        self.clock = pygame.time.Clock()
        self.fonts = {}
        self.glyphs = {}
        self.mode, self.level = 1, "medium"
        self.givens, self.user = [0] * 81, [0] * 81     # puzzle digits / digits typed by the player
        self.editing = False                            # True while typing the givens (mode 2)
        self.sel = None                                 # selected cell
        self.ai = None                                  # Replay while the AI run is shown
        self.show_cands = False
        self.speed_i = 5
        self.sol = None                                 # one known solution, used for hints
        self.unique = False
        self.conflicts, self.wrong, self.cdom = set(), set(), None
        self.status = ("Ready", "info")
        self.t0, self.t_done = time.time(), None
        self.make_buttons()
        self.new_puzzle()

    # ---------- fonts and text ----------

    def font(self, size, bold=False):
        k = (size, bold)
        if k not in self.fonts:
            self.fonts[k] = pygame.font.SysFont("segoeui,helveticaneue,arial,dejavusans,liberationsans",
                                                size, bold=bold)
        return self.fonts[k]

    def text(self, s, size, color, x, y, bold=False, center=False, maxw=None):
        f = self.font(size, bold)
        if maxw:                                        # cut the text with ... if it is too wide
            while len(s) > 3 and f.size(s)[0] > maxw:
                s = s[:-4] + "..."
        img = f.render(s, True, color)
        r = img.get_rect()
        if center:
            r.center = (x, y)
        else:
            r.topleft = (x, y)
        self.screen.blit(img, r)
        return r

    def glyph(self, d, size, color, bold=False):
        """Digits are rendered once and reused, drawing 81 cells every frame needs it."""
        k = (d, size, color, bold)
        if k not in self.glyphs:
            self.glyphs[k] = self.font(size, bold).render(str(d), True, color)
        return self.glyphs[k]

    # ---------- buttons ----------

    def make_buttons(self):
        self.buttons = []
        m1, m2 = (lambda: self.mode == 1), (lambda: self.mode == 2)
        x0, inner = PX + 14, PW - 28                    # left edge and width inside a card

        def row(x, y, w, h, specs):
            """Puts the buttons side by side, all the same width, inside w."""
            gap = 8
            bw = (w - gap * (len(specs) - 1)) // len(specs)
            for k, (label, fn, kw) in enumerate(specs):
                self.buttons.append(Button(pygame.Rect(x + k * (bw + gap), y, bw, h), label, fn, **kw))

        # mode tabs
        row(PX, 24, PW, 40, [("1   Generate and watch", lambda: self.set_mode(1), dict(active=m1)),
                             ("2   Enter your own board", lambda: self.set_mode(2), dict(active=m2))])

        # puzzle card (first row depends on the mode, both rows sit at the same place)
        y = 76 + 32
        row(x0, y, inner, 34, [("Easy", lambda: self.set_level("easy"), dict(show=m1, active=lambda: self.level == "easy")),
                               ("Medium", lambda: self.set_level("medium"), dict(show=m1, active=lambda: self.level == "medium")),
                               ("Hard", lambda: self.set_level("hard"), dict(show=m1, active=lambda: self.level == "hard")),
                               ("New puzzle", self.new_puzzle, dict(show=m1, primary=True))])
        row(x0, y, inner, 34, [("Clear", self.clear_board, dict(show=m2)),
                               ("PDF sample", self.load_sample, dict(show=m2)),
                               ("Validate", self.do_validate, dict(show=m2)),
                               ("Lock and play", self.lock_play, dict(show=m2))])
        row(x0, y + 42, inner, 34, [("Hint", self.hint, {}),
                                    (lambda: "Candidates: " + ("on" if self.show_cands else "off"),
                                     self.toggle_cands, {})])

        # solver card
        y = 208 + 32
        row(x0, y, inner, 34, [("Solve (AI)", self.start_solve, dict(primary=True)),
                               (lambda: "Pause" if self.ai and self.ai.playing else "Play", self.toggle_play,
                                dict(enabled=lambda: self.ai is not None and not self.ai.done)),
                               ("Step", self.step, {}),
                               ("Reset", self.reset_view, dict(enabled=lambda: self.ai is not None))])
        y += 42
        self.buttons.append(Button(pygame.Rect(x0, y, 84, 34), "Slower", lambda: self.speed(-1)))
        self.buttons.append(Button(pygame.Rect(x0 + 92, y, 84, 34), "Faster", lambda: self.speed(1)))
        self.buttons.append(Button(pygame.Rect(x0 + inner - 140, y, 140, 34), "Export steps", self.export))

    # ---------- state changes ----------

    def grid(self):
        """Givens plus whatever the player typed."""
        return [self.givens[i] or self.user[i] for i in range(81)]

    def set_status(self, msg, kind="info"):
        self.status = (msg, kind)

    def set_mode(self, m):
        if m == self.mode:
            return
        self.mode, self.ai, self.sel = m, None, None
        if m == 1:
            self.editing = False
            self.new_puzzle()
        else:
            self.clear_board()

    def set_level(self, lv):
        self.level = lv
        self.set_status(f"{lv.capitalize()} selected (about {generator.CLUES[lv]} givens). Press New puzzle.")

    def new_puzzle(self):
        self.set_status("Generating...")
        self.draw()
        pygame.display.flip()
        t = time.perf_counter()
        self.givens, self.sol = generator.generate(self.level, seed=random.randrange(1 << 30))
        ms = (time.perf_counter() - t) * 1000
        self.user, self.ai, self.editing, self.unique = [0] * 81, None, False, True
        self.t0, self.t_done = time.time(), None
        self.refresh()
        self.set_status(f"New {self.level} puzzle: {sum(1 for v in self.givens if v)} givens, "
                        f"generated in {ms:.0f} ms.")

    def clear_board(self):
        self.givens, self.user, self.ai = [0] * 81, [0] * 81, None
        self.editing, self.sol, self.sel = True, None, 0
        self.t_done = None
        self.refresh()
        self.set_status("Click a cell and type a digit (1-9). Backspace clears it.")

    def load_sample(self):
        self.givens, self.user, self.ai, self.editing = SAMPLE[:], [0] * 81, None, True
        self.refresh()
        self.set_status("Board from the assignment loaded.")

    def do_validate(self):
        g = self.givens if self.editing else self.grid()
        st, msg, bad = core.validate(g)
        self.conflicts = bad
        self.set_status(msg, "ok" if st in ("unique", "multiple") else "bad")
        return st in ("unique", "multiple")

    def lock_play(self):
        if self.ai:
            return
        if not self.do_validate():
            return
        self.editing, self.user = False, [0] * 81
        self.sol = core.solve(self.givens)[0][0]
        self.unique = len(core.solve(self.givens, limit=2)[0]) == 1
        self.t0, self.t_done = time.time(), None
        self.refresh()
        self.set_status("Board locked. Every number you type is checked.", "ok")

    def refresh(self):
        """Recompute what depends on the board: conflicts and the candidates."""
        g = self.grid()
        self.conflicts, _ = core.find_conflicts(g)
        self.wrong = set()
        self.cdom = None
        if self.show_cands and not self.conflicts:
            dom, todo = core.build(g)
            if core.propagate(dom, todo):
                self.cdom = dom

    def set_cell(self, i, v):
        if self.ai:
            self.set_status("Press Reset to edit the board again.", "warn")
            return
        if self.editing:
            self.givens[i] = v
            self.user[i] = 0
            self.refresh()
            bad, msg = core.find_conflicts(self.givens)
            self.set_status("Rule violation: " + msg if bad else "OK so far", "bad" if bad else "info")
            return
        if self.givens[i]:
            self.set_status("Given cells are locked.", "warn")
            return
        self.user[i] = v
        self.refresh()
        self.live_check(i, v)

    def live_check(self, i, v):
        """Checks the number just typed: rules first, then whether the board can still be finished."""
        g = self.grid()
        if self.conflicts:
            _, msg = core.find_conflicts(g)
            self.set_status(f"{core.name(i)} = {v}: rule violation, {msg}", "bad")
        elif not core.solve(g)[0]:
            self.wrong = {c for c in range(81) if self.user[c] and self.sol and self.unique and self.user[c] != self.sol[c]}
            self.set_status("No rule is broken, but the board can no longer be completed.", "warn")
        elif all(g):
            self.t_done = self.t_done or time.time()
            self.set_status(f"Solved! Time {int(self.t_done - self.t0)} s", "ok")
        elif v:
            self.set_status(f"{core.name(i)} = {v}: no violation, still solvable.", "ok")

    def hint(self):
        if self.ai or self.editing:
            return
        if not self.sol:
            self.sol = (core.solve(self.givens)[0] or [None])[0]
        if not self.sol:
            self.set_status("This board has no solution, no hint possible.", "bad")
            return
        g = self.grid()
        cand = [self.sel] if self.sel is not None and not g[self.sel] else [i for i in range(81) if not g[i]]
        if not cand or cand[0] is None:
            return
        i = random.choice(cand)
        self.sel = i
        self.user[i] = self.sol[i]
        self.refresh()
        self.live_check(i, self.sol[i])

    def toggle_cands(self):
        self.show_cands = not self.show_cands
        self.refresh()

    # ---------- the AI run ----------

    def start_solve(self, autoplay=True):
        if self.ai and autoplay:                        # already solving, the button just resumes
            self.ai.playing = not self.ai.done
            return True
        grid = self.givens[:]
        st, msg, bad = core.validate(grid)              # validate with backtracking before solving
        if st not in ("unique", "multiple"):
            self.conflicts = bad
            self.set_status(msg, "bad")
            return False
        T = core.solve_traced(grid)
        self.ai = Replay(T, grid)
        self.ai.playing = autoplay
        self.sel = None
        self.set_status(msg + ".")
        return True

    def toggle_play(self):
        if self.ai and not self.ai.done:
            self.ai.playing = not self.ai.playing

    def step(self):
        if not self.ai and not self.start_solve(False):
            return
        self.ai.playing = False
        if not self.ai.done:
            self.ai.apply_next()
            self.after_replay()

    def reset_view(self):
        self.ai = None
        self.refresh()
        self.set_status("Back to the puzzle.")

    def speed(self, d):
        self.speed_i = max(0, min(len(SPEEDS) - 1, self.speed_i + d))

    def after_replay(self):
        a = self.ai
        if a.done:
            a.playing = False
            T = a.T
            if T.solution:
                how = "arc consistency alone" if T.ac_only else f"AC-3 plus search ({T.guesses} guesses, {T.backtracks} backtracks)"
                self.set_status(f"Solved with {how} in {T.seconds * 1000:.2f} ms.", "ok")
            else:
                self.set_status("No solution.", "bad")

    def export(self):
        """Saves the full step log of the current board to results/."""
        os.makedirs(RESULTS, exist_ok=True)
        T = self.ai.T if self.ai else core.solve_traced(self.givens)
        grid = self.ai.grid if self.ai else self.givens
        path = os.path.join(RESULTS, time.strftime("run_%Y%m%d_%H%M%S.txt"))
        with open(path, "w", encoding="utf-8") as f:
            f.write(core.report_text(grid, T))
        self.set_status("Saved " + os.path.relpath(path, HERE), "ok")

    # ---------- input ----------

    def on_key(self, e):
        if e.key == pygame.K_ESCAPE:
            self.sel = None
        elif e.key == pygame.K_SPACE:
            self.toggle_play()
        elif e.key == pygame.K_RETURN:
            self.step()
        elif e.key == pygame.K_c:
            self.toggle_cands()
        elif e.key == pygame.K_n and self.mode == 1:
            self.new_puzzle()
        elif e.key == pygame.K_s:
            self.start_solve()
        elif e.key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_UP, pygame.K_DOWN):
            i = 0 if self.sel is None else self.sel
            r, c = divmod(i, 9)
            dr = (e.key == pygame.K_DOWN) - (e.key == pygame.K_UP)
            dc = (e.key == pygame.K_RIGHT) - (e.key == pygame.K_LEFT)
            self.sel = ((r + dr) % 9) * 9 + (c + dc) % 9
        elif self.sel is not None:
            if e.unicode and e.unicode in "123456789":
                self.set_cell(self.sel, int(e.unicode))
            elif e.key in (pygame.K_BACKSPACE, pygame.K_DELETE, pygame.K_0, pygame.K_KP0):
                self.set_cell(self.sel, 0)

    def on_click(self, pos):
        for b in self.buttons:
            if b.show() and b.enabled() and b.rect.collidepoint(pos):
                b.fn()
                return
        x, y = pos[0] - BX, pos[1] - BY
        if 0 <= x < 9 * CELL and 0 <= y < 9 * CELL:
            self.sel = (y // CELL) * 9 + x // CELL
        else:
            self.sel = None

    # ---------- every frame ----------

    def update(self, dt):
        a = self.ai
        if a and a.playing and not a.done:
            if SPEEDS[self.speed_i] == 0:
                n = len(a.T.events)                      # instant: run everything
            else:
                a.budget += SPEEDS[self.speed_i] * dt
                n = int(a.budget)
                a.budget -= n
            while n > 0 and not a.done:
                a.apply_next()
                n -= 1
            self.after_replay()

    # ---------- drawing ----------

    def draw(self):
        s = self.screen
        s.fill(C["bg"])
        self.text("Sudoku CSP Solver", 28, C["ink"], BX, 14, bold=True)
        self.text("Mode %d: %s" % (self.mode, "generate and watch" if self.mode == 1 else "enter your own board"),
                  16, C["accent"], BX, 48)
        self.draw_board()
        self.draw_labels()
        self.draw_status()
        self.draw_cards()
        mouse = pygame.mouse.get_pos()
        for b in self.buttons:
            if b.show():
                self.draw_button(b, mouse)

    def card(self, rect, title):
        pygame.draw.rect(self.screen, C["card"], rect, border_radius=10)
        pygame.draw.rect(self.screen, C["line"], rect, 1, border_radius=10)
        self.text(title, 14, C["sub"], rect.x + 14, rect.y + 10, bold=True)

    def draw_button(self, b, mouse):
        en = b.enabled()
        col = C["btn"]
        txt = C["ink"] if en else C["sub"]
        if b.active() or b.primary:
            col, txt = C["accent"], C["on_accent"]
            if not b.active() and b.primary and b.rect.collidepoint(mouse) and en:
                col = tuple(min(255, c + 22) for c in col)
        elif b.rect.collidepoint(mouse) and en:
            col = C["hover"]
        pygame.draw.rect(self.screen, col, b.rect, border_radius=8)
        self.text(b.text(), 16, txt, b.rect.centerx, b.rect.centery, bold=b.active() or b.primary,
                  center=True, maxw=b.rect.w - 8)

    def draw_board(self):
        s = self.screen
        a = self.ai
        g = self.grid()
        sel_val = None
        if a is None and self.sel is not None:
            sel_val = g[self.sel]

        # cell backgrounds
        for i in range(81):
            r, c = divmod(i, 9)
            rect = pygame.Rect(BX + c * CELL, BY + r * CELL, CELL, CELL)
            bg = C["cell"]
            if a is None and self.sel is not None:
                if i == self.sel:
                    bg = C["sel"]
                elif i in core.PEERS[self.sel]:
                    bg = C["peer"]
                elif sel_val and g[i] == sel_val:
                    bg = C["same"]
            if a is None and i in self.conflicts:
                bg = C["bad_bg"]
            if a is not None:
                if i == a.cur:
                    bg = C["bad_bg"] if a.wipe else C["cur"]
                elif i == a.via:
                    bg = C["via"]
            pygame.draw.rect(s, bg, rect)

        # grid lines, thick every 3 cells
        for k in range(10):
            w = 3 if k % 3 == 0 else 1
            col = C["thick"] if k % 3 == 0 else C["thin"]
            pygame.draw.line(s, col, (BX, BY + k * CELL), (BX + 9 * CELL, BY + k * CELL), w)
            pygame.draw.line(s, col, (BX + k * CELL, BY), (BX + k * CELL, BY + 9 * CELL), w)

        # digits or candidates
        for i in range(81):
            r, c = divmod(i, 9)
            x, y = BX + c * CELL, BY + r * CELL
            if a is not None:
                d = a.dom[i]
                if core.POP[d] == 1:
                    k = a.kind[i]
                    col = C["given"] if k == GIVEN else C["guess"] if k == GUESS else C["single"]
                    self.blit_big(core.VAL[d], x, y, col, k == GIVEN)
                else:
                    self.blit_cands(d, x, y, a.cur == i)
            else:
                v = g[i]
                if v:
                    col = C["given"] if self.givens[i] else C["user"]
                    if i in self.conflicts:
                        col = C["bad"]
                    elif i in self.wrong:
                        col = C["warn"]
                    self.blit_big(v, x, y, col, bool(self.givens[i]))
                elif self.cdom is not None:
                    self.blit_cands(self.cdom[i], x, y, False)

    def draw_labels(self):
        """C1..C9 above the board and R1..R9 on its left, same names the step log uses (R3C7)."""
        a = self.ai
        focus = a.cur if a is not None else self.sel          # cell whose row and column get highlighted
        fr, fc = divmod(focus, 9) if focus is not None else (None, None)
        for k in range(9):
            hot_c, hot_r = k == fc, k == fr
            self.text(f"C{k + 1}", 13, C["accent"] if hot_c else C["sub"], BX + k * CELL + CELL // 2, BY - 12,
                      bold=hot_c, center=True)
            self.text(f"R{k + 1}", 13, C["accent"] if hot_r else C["sub"], BX - 17, BY + k * CELL + CELL // 2,
                      bold=hot_r, center=True)

    def blit_big(self, d, x, y, color, bold):
        img = self.glyph(d, 34, color, bold)
        self.screen.blit(img, img.get_rect(center=(x + CELL // 2, y + CELL // 2 + 1)))

    def blit_cands(self, dom, x, y, hot):
        """Small candidate digits in a 3x3 pattern inside the cell."""
        col = C["ink"] if hot else C["sub"]
        for k in range(9):
            if dom >> k & 1:
                img = self.glyph(k + 1, 13, col)
                cx = x + 10 + (k % 3) * 18
                cy = y + 10 + (k // 3) * 18
                self.screen.blit(img, img.get_rect(center=(cx, cy)))

    def draw_status(self):
        s = self.screen
        msg, kind = self.status
        col = {"ok": C["ok"], "bad": C["bad"], "warn": C["warn"]}.get(kind, C["ink"])
        r = pygame.Rect(BX, 616, 9 * CELL, 60)
        pygame.draw.rect(s, C["card"], r, border_radius=10)
        pygame.draw.rect(s, C["line"], r, 1, border_radius=10)
        # wrap the message into at most two lines
        f, lines, cur = self.font(15, True), [], ""
        for word in msg.split():
            if f.size((cur + " " + word).strip())[0] > r.w - 32 and cur:
                lines.append(cur)
                cur = word
            else:
                cur = (cur + " " + word).strip()
        lines.append(cur)
        for k, ln in enumerate(lines[:2]):
            self.text(ln, 15, col, r.x + 16, r.y + 10 + k * 22, bold=True, maxw=r.w - 32)

    def draw_cards(self):
        s = self.screen
        a = self.ai
        self.card(pygame.Rect(PX, 76, PW, 120), "PUZZLE")
        self.card(pygame.Rect(PX, 208, PW, 120), "AI SOLVER")

        # speed label sits between the Faster and Export buttons
        lv = SPEEDS[self.speed_i]
        self.text("instant" if lv == 0 else f"{lv} steps/s", 15, C["ink"], PX + 14 + 192, 208 + 32 + 42 + 8, bold=True)

        # info card
        box = pygame.Rect(PX, 340, PW, 116)
        x, y = box.x + 14, box.y + 10
        if a:
            T = a.T
            self.card(box, "SOLVER  -  " + a.phase().upper())
            rows = [("Arcs revised", f"{a.cnt['arc']} / {T.ac_arcs}"),
                    ("Values pruned", f"{a.cnt['remove']} / {T.removed}"),
                    ("Guesses", f"{a.cnt['guess']} / {T.guesses}"),
                    ("Backtracks", f"{a.cnt['backtrack']} / {T.backtracks}"),
                    ("Solver time", f"{T.seconds * 1000:.2f} ms")]
            self.draw_rows(rows, x, y + 26)
            frac = a.idx / max(1, len(T.events))
            bar = pygame.Rect(x, box.bottom - 18, PW - 28, 6)
            pygame.draw.rect(s, C["btn"], bar, border_radius=3)
            pygame.draw.rect(s, C["accent"], (bar.x, bar.y, int(bar.w * frac), bar.h), border_radius=3)
        else:
            g = self.grid()
            self.card(box, "BOARD" if self.editing else "GAME")
            given = sum(1 for v in self.givens if v)
            filled = sum(1 for i in range(81) if self.user[i])
            el = int((self.t_done or time.time()) - self.t0)
            rows = [("Givens", str(given)), ("Your entries", str(filled)),
                    ("Empty", str(81 - sum(1 for v in g if v))), ("Violations", str(len(self.conflicts))),
                    ("Play time", "-" if self.editing else f"{el // 60}:{el % 60:02d}")]
            self.draw_rows(rows, x, y + 26)

        # step log card
        log = pygame.Rect(PX, 468, PW, 208)
        self.card(log, "AC-3 STEPS")
        if a:
            self.draw_steps(log, a)
        else:
            self.draw_legend(log)

    def draw_steps(self, log, a):
        """Top: the step being shown, explained. Below: the steps before it."""
        s = self.screen
        box = pygame.Rect(log.x + 10, log.y + 30, log.w - 20, 96)
        pygame.draw.rect(s, C["now"], box, border_radius=8)
        x, y, w = box.x + 12, box.y + 7, box.w - 24
        if not a.log:
            self.text("Press Play or Step to start.", 15, C["sub"], x, y)
            return
        n, ev, extra = a.log[-1]
        if ev[0] == "arc":
            i, j, old, new, added = ev[1:]
            ci, cj = core.name(i), core.name(j)
            dj = a.dom[j]
            self.text(f"Step {n}:  arc ({ci}, {cj})   revise D({ci}) using {cj}", 15, C["accent"], x, y, bold=True, maxw=w)
            if old != new:
                v = core.VAL[dj]
                self.text(f"{cj} has only {v} left, so {v} is removed from {ci}", 15, C["ink"], x, y + 22, maxw=w)
                result = f"D({ci}):  {core.dom_text(old)} -> {core.dom_text(new)}"
                if extra and extra[0] == "single":
                    result += f"    =>  {ci} = {extra[2]}"
                elif extra and extra[0] == "wipe":
                    result += "    =>  WIPE-OUT"
                self.text(result, 15, C["ink"], x, y + 44, bold=True, maxw=w)
                listed = " ".join(f"({core.name(k)},{ci})" for k in added)
                if added:
                    tail = f"Added {len(added)}: {listed}"
                else:
                    tail = "Nothing new added (already waiting)"
                self.text(f"Queue: {a.queue} arcs left.  {tail}", 15, C["sub"], x, y + 66, maxw=w)
            else:
                if core.POP[dj] == 1:
                    why = f"{cj} is {core.VAL[dj]}, which is not in D({ci}), nothing to remove"
                else:
                    why = f"{cj} still has {core.dom_text(dj)}, nothing to remove"
                self.text(why, 15, C["ink"], x, y + 22, maxw=w)
                self.text(f"D({ci}) stays {core.dom_text(old)}", 15, C["ink"], x, y + 44, maxw=w)
                self.text(f"Queue: {a.queue} arcs left.  Nothing added.", 15, C["sub"], x, y + 66, maxw=w)
        else:
            self.text(core.event_text(ev, short=True), 15, C["accent"], x, y, bold=True, maxw=w)
        # earlier steps, oldest first
        colors = {"given": C["given"], "single": C["single"], "wipe": C["bad"], "guess": C["guess"],
                  "backtrack": C["warn"], "solved": C["ok"], "unsolvable": C["bad"]}
        for k, (m, e, ex) in enumerate(list(a.log)[-5:-1]):
            line = core.event_text(e, short=True)
            if m is not None:
                line = f"{m}.  " + line
            c = colors.get(e[0], C["ink"] if e[0] != "arc" or e[3] != e[4] else C["sub"])
            if ex is not None and ex[0] == "single":
                line += f"   => {core.name(ex[1])} = {ex[2]}"
            self.text(line, 14, c, log.x + 14, log.y + 134 + k * 17, maxw=log.w - 28)

    def draw_rows(self, rows, x, y):
        """Label / value pairs in two columns."""
        for k, (lab, val) in enumerate(rows):
            cx = x + (k % 2) * 270
            cy = y + (k // 2) * 22
            self.text(lab, 15, C["sub"], cx, cy)
            self.text(val, 15, C["ink"], cx + 118, cy, bold=True)

    def draw_legend(self, log):
        """What the colors mean, shown while no run is on screen."""
        s = self.screen
        items = [(C["cur"], "cell whose domain is being revised"),
                 (C["via"], "other cell of the arc"),
                 (C["bad_bg"], "wipe-out (empty domain)")]
        for k, (col, label) in enumerate(items):
            r = pygame.Rect(log.x + 14, log.y + 36 + k * 22, 16, 16)
            pygame.draw.rect(s, col, r, border_radius=3)
            pygame.draw.rect(s, C["line"], r, 1, border_radius=3)
            self.text(label, 15, C["ink"], r.right + 10, r.y - 1)
        items = [(C["single"], "digit found by arc consistency"), (C["guess"], "digit guessed by the search")]
        for k, (col, label) in enumerate(items):
            r = pygame.Rect(log.x + 290, log.y + 36 + k * 22, 16, 16)
            pygame.draw.rect(s, col, r, border_radius=3)
            self.text(label, 15, C["ink"], r.right + 10, r.y - 1, maxw=log.right - r.right - 24)
        self.text("Keys:  1-9 enter   Backspace clear   arrows move   Space play/pause", 14, C["sub"],
                  log.x + 14, log.y + 124)
        self.text("Enter step   S solve   N new puzzle   C candidates", 14, C["sub"], log.x + 14, log.y + 146)

    # ---------- main loop ----------

    def run(self):
        running = True
        while running:
            dt = self.clock.tick(60) / 1000.0
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    running = False
                elif e.type == pygame.KEYDOWN:
                    self.on_key(e)
                elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                    self.on_click(e.pos)
            self.update(dt)
            self.draw()
            pygame.display.flip()
        pygame.quit()


if __name__ == "__main__":
    App().run()