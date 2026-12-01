"""
gui.py - pygame front end.

Mode 1: generate a random puzzle (backtracking) and watch the AI solve it.
Mode 2: type your own board, validate it (backtracking), then let the AI solve it.
Both modes are playable: every number you enter is checked for rule violations and for
solvability, and the AI replay shows the AC-3 domain reductions step by step.

Run:  python gui.py
"""
import os
import random
import time
from collections import deque

import pygame

import core
import generator

W, H = 1200, 780
BX, BY, CELL = 40, 112, 64                 # board origin and cell size
PX, PW = 656, 504                          # right panel
HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")

# Board from the assignment PDF
SAMPLE = core.parse("79..136.. 4...7.3.. 1..24.975 5..6..2.7 .7...18.. 8.692.5.. 6.1..2.53 3.....4.9 .24.35...")

SPEEDS = [1, 3, 10, 30, 100, 300, 1000, 5000, 0]       # events per second, 0 = instant
GIVEN, SINGLE, GUESS = 1, 2, 3                          # kinds of settled cells in the replay

# ======[ Themes ]=========
THEMES = {
    "light": dict(bg=(243, 245, 248), panel=(255, 255, 255), ink=(28, 32, 38), sub=(112, 120, 132),
                  thin=(206, 211, 219), thick=(30, 34, 40), cell=(255, 255, 255), peer=(238, 242, 250),
                  sel=(255, 233, 160), same=(214, 227, 255), given=(28, 32, 38), user=(36, 99, 235),
                  single=(20, 140, 80), guess=(140, 66, 200), bad=(214, 48, 48), bad_bg=(255, 222, 222),
                  cur=(255, 226, 120), via=(255, 192, 140), btn=(232, 236, 242), hover=(220, 226, 235),
                  accent=(36, 99, 235), on_accent=(255, 255, 255), ok=(20, 140, 80), warn=(206, 112, 16)),
    "dark": dict(bg=(19, 21, 26), panel=(30, 33, 40), ink=(230, 233, 238), sub=(138, 146, 158),
                 thin=(58, 63, 74), thick=(196, 202, 214), cell=(37, 40, 48), peer=(45, 50, 62),
                 sel=(104, 86, 22), same=(44, 66, 116), given=(238, 240, 245), user=(112, 162, 255),
                 single=(84, 204, 134), guess=(192, 142, 242), bad=(255, 112, 112), bad_bg=(84, 36, 40),
                 cur=(112, 94, 24), via=(124, 74, 30), btn=(46, 50, 60), hover=(60, 65, 78),
                 accent=(72, 122, 242), on_accent=(255, 255, 255), ok=(84, 204, 134), warn=(240, 160, 70)),
}


# ======[ Replay of a traced solve ]=========
class Replay:
    """Applies solver events one by one to a display copy of the domains."""

    def __init__(self, T, grid):
        self.T, self.grid = T, grid
        self.idx = 0
        self.dom = [core.ALL] * 81
        self.kind = [0] * 81
        self.stack = []
        self.cur = self.via = None
        self.wipe = False
        self.depth = 0
        self.cnt = {"remove": 0, "guess": 0, "backtrack": 0}
        self.log = deque(maxlen=14)
        self.playing = False
        self.budget = 0.0
        self.searching = False

    @property
    def done(self):
        return self.idx >= len(self.T.events)

    def apply_next(self):
        ev = self.T.events[self.idx]
        self.idx += 1
        self.log.append(ev)
        t = ev[0]
        self.wipe = False
        if t == "given":
            self.dom[ev[1]] = 1 << (ev[2] - 1)
            self.kind[ev[1]] = GIVEN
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

    def phase(self):
        if self.done:
            return "Solved" if self.T.solution else "No solution"
        if self.searching:
            return f"Search: guess depth {self.depth}"
        return "Arc consistency (AC-3)"


# ======[ Small button widget ]=========
class Button:
    def __init__(self, rect, label, fn, show=None, active=None, enabled=None, primary=False):
        self.rect, self.label, self.fn = rect, label, fn
        self.show = show or (lambda: True)
        self.active = active or (lambda: False)
        self.enabled = enabled or (lambda: True)
        self.primary = primary

    def text(self):
        return self.label() if callable(self.label) else self.label


class App:
    def __init__(self):
        pygame.init()
        pygame.display.set_caption("Sudoku CSP Solver  |  AC-3 + backtracking")
        self.screen = pygame.display.set_mode((W, H))
        self.clock = pygame.time.Clock()
        self.fonts = {}
        self.glyphs = {}
        self.theme_name = "light"
        self.th = THEMES["light"]
        self.mode, self.level = 1, "medium"
        self.givens, self.user = [0] * 81, [0] * 81
        self.editing = False
        self.sel = None
        self.ai = None
        self.show_cands = False
        self.speed_i = 4
        self.sol = None
        self.unique = False
        self.conflicts, self.wrong, self.cdom = set(), set(), None
        self.status = ("Ready", "info")
        self.t0, self.t_done = time.time(), None
        self.make_buttons()
        self.new_puzzle()

    # ======[ Fonts and text ]=========
    def font(self, size, bold=False):
        k = (size, bold)
        if k not in self.fonts:
            f = pygame.font.SysFont("segoeui,helveticaneue,arial,dejavusans,liberationsans", size, bold=bold)
            self.fonts[k] = f
        return self.fonts[k]

    def text(self, s, size, color, x, y, bold=False, center=False, maxw=None):
        f = self.font(size, bold)
        if maxw:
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
        k = (d, size, color, bold)
        if k not in self.glyphs:
            self.glyphs[k] = self.font(size, bold).render(str(d), True, color)
        return self.glyphs[k]

    # ======[ Buttons ]=========
    def make_buttons(self):
        self.buttons = []

        def row(y, specs):
            gap = 8
            w = (PW - gap * (len(specs) - 1)) // len(specs)
            for k, (label, fn, kw) in enumerate(specs):
                self.buttons.append(Button(pygame.Rect(PX + k * (w + gap), y, w, 38), label, fn, **kw))

        m1, m2 = (lambda: self.mode == 1), (lambda: self.mode == 2)
        row(112, [("1  Generate and watch", lambda: self.set_mode(1), dict(active=m1)),
                  ("2  Enter your own board", lambda: self.set_mode(2), dict(active=m2))])
        row(160, [("Easy", lambda: self.set_level("easy"), dict(show=m1, active=lambda: self.level == "easy")),
                  ("Medium", lambda: self.set_level("medium"), dict(show=m1, active=lambda: self.level == "medium")),
                  ("Hard", lambda: self.set_level("hard"), dict(show=m1, active=lambda: self.level == "hard")),
                  ("New puzzle", self.new_puzzle, dict(show=m1, primary=True)),
                  ("Clear", self.clear_board, dict(show=m2)),
                  ("PDF sample", self.load_sample, dict(show=m2)),
                  ("Validate", self.do_validate, dict(show=m2)),
                  ("Lock and play", self.lock_play, dict(show=m2))])
        row(208, [("Solve (AI)", self.start_solve, dict(primary=True)),
                  (lambda: "Pause" if self.ai and self.ai.playing else "Play", self.toggle_play,
                   dict(enabled=lambda: self.ai is not None and not self.ai.done)),
                  ("Step", self.step, {}),
                  ("Reset", self.reset_view, dict(enabled=lambda: self.ai is not None))])
        self.buttons.append(Button(pygame.Rect(PX, 256, 110, 38), "Slower", lambda: self.speed(-1)))
        self.buttons.append(Button(pygame.Rect(PX + 118, 256, 110, 38), "Faster", lambda: self.speed(1)))
        row(304, [("Hint", self.hint, {}),
                  (lambda: "Candidates: " + ("on" if self.show_cands else "off"), self.toggle_cands, {}),
                  ("Export run", self.export, {})])
        # the two mode rows share y=160, show() decides which set is visible; fix the width per mode
        self.fix_row160()

    def fix_row160(self):
        gap = 8
        for group in ([b for b in self.buttons if b.rect.y == 160 and b.text() in ("Easy", "Medium", "Hard", "New puzzle")],
                      [b for b in self.buttons if b.rect.y == 160 and b.text() in ("Clear", "PDF sample", "Validate", "Lock and play")]):
            w = (PW - gap * (len(group) - 1)) // len(group)
            for k, b in enumerate(group):
                b.rect = pygame.Rect(PX + k * (w + gap), 160, w, 38)

    # ======[ State changes ]=========
    def grid(self):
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
        self.set_status(f"Level: {lv} (about {generator.CLUES[lv]} givens). Press New puzzle.", "info")

    def new_puzzle(self):
        self.set_status("Generating...", "info")
        self.draw()
        pygame.display.flip()
        t = time.perf_counter()
        self.givens, self.sol = generator.generate(self.level, seed=random.randrange(1 << 30))
        ms = (time.perf_counter() - t) * 1000
        self.user, self.ai, self.editing, self.unique = [0] * 81, None, False, True
        self.t0, self.t_done = time.time(), None
        self.refresh()
        self.set_status(f"New {self.level} puzzle, {sum(1 for v in self.givens if v)} givens, "
                        f"generated by backtracking in {ms:.0f} ms. Fill it or press Solve.", "info")

    def clear_board(self):
        self.givens, self.user, self.ai = [0] * 81, [0] * 81, None
        self.editing, self.sol, self.sel = True, None, 0
        self.t_done = None
        self.refresh()
        self.set_status("Type the givens (1-9, Backspace clears), then Validate or Solve.", "info")

    def load_sample(self):
        self.givens, self.user, self.ai, self.editing = SAMPLE[:], [0] * 81, None, True
        self.refresh()
        self.set_status("Board from the assignment PDF loaded.", "info")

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
        self.set_status("Board locked. Enter numbers: each one is checked live.", "ok")

    def refresh(self):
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
        g = self.grid()
        if self.conflicts:
            _, msg = core.find_conflicts(g)
            self.set_status(f"{core.name(i)} = {v}: rule violation, {msg}", "bad")
        elif not core.solve(g)[0]:
            self.wrong = {c for c in range(81) if self.user[c] and self.sol and self.unique and self.user[c] != self.sol[c]}
            self.set_status("No rule is broken, but the board can no longer be completed: an entry is wrong.", "warn")
        elif all(g):
            self.t_done = self.t_done or time.time()
            self.set_status(f"Solved! Time {int(self.t_done - self.t0)} s", "ok")
        elif v:
            self.set_status(f"{core.name(i)} = {v}: no violation, board is still solvable.", "ok")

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

    def toggle_theme(self):
        self.theme_name = "dark" if self.theme_name == "light" else "light"
        self.th = THEMES[self.theme_name]
        self.glyphs.clear()

    # ======[ AI run ]=========
    def start_solve(self, autoplay=True):
        if self.ai and autoplay:
            self.ai.playing = not self.ai.done
            return True
        grid = self.givens[:]
        st, msg, bad = core.validate(grid)
        if st not in ("unique", "multiple"):
            self.conflicts = bad
            self.set_status(msg, "bad")
            return False
        T = core.solve_traced(grid)
        self.ai = Replay(T, grid)
        self.ai.playing = autoplay
        self.sel = None
        self.set_status(msg + ". Replaying the solver.", "info")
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
        self.set_status("Back to the puzzle.", "info")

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
        os.makedirs(RESULTS, exist_ok=True)
        T = self.ai.T if self.ai else core.solve_traced(self.givens)
        grid = self.ai.grid if self.ai else self.givens
        base = os.path.join(RESULTS, time.strftime("run_%Y%m%d_%H%M%S"))
        with open(base + ".txt", "w", encoding="utf-8") as f:
            f.write(core.report_text(grid, T))
        with open(base + ".dot", "w", encoding="utf-8") as f:
            f.write(core.cell_tree_dot(T))
        self.set_status("Saved " + os.path.relpath(base, HERE) + ".txt and .dot (arc consistency trees)", "ok")

    # ======[ Input ]=========
    def on_key(self, e):
        if e.key == pygame.K_ESCAPE:
            self.sel = None
        elif e.key == pygame.K_SPACE:
            self.toggle_play()
        elif e.key == pygame.K_RETURN:
            self.step()
        elif e.key == pygame.K_t:
            self.toggle_theme()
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
        if pygame.Rect(W - 60, 18, 40, 40).collidepoint(pos):
            self.toggle_theme()
            return
        x, y = pos[0] - BX, pos[1] - BY
        if 0 <= x < 9 * CELL and 0 <= y < 9 * CELL:
            self.sel = (y // CELL) * 9 + x // CELL
        else:
            self.sel = None

    # ======[ Frame update ]=========
    def update(self, dt):
        a = self.ai
        if a and a.playing and not a.done:
            n = len(a.T.events) if SPEEDS[self.speed_i] == 0 else None
            if n is None:
                a.budget += SPEEDS[self.speed_i] * dt
                n = int(a.budget)
                a.budget -= n
            while n > 0 and not a.done:
                a.apply_next()
                n -= 1
            self.after_replay()

    # ======[ Drawing ]=========
    def draw(self):
        th, s = self.th, self.screen
        s.fill(th["bg"])
        self.text("Sudoku CSP Solver", 30, th["ink"], 40, 22, bold=True)
        self.text("Variables: 81 cells   Domains: 1-9   Constraints: row / column / box all-different   "
                  "Arcs: %d" % core.NUM_ARCS, 15, th["sub"], 40, 66)
        self.text(f"Mode {self.mode}: " + ("generate and watch" if self.mode == 1 else "enter your own board"),
                  17, th["accent"], 40, 86)
        pygame.draw.circle(s, th["ink"], (W - 40, 38), 16, 2)
        pygame.draw.circle(s, th["ink"], (W - 40, 38), 16, draw_top_right=True, draw_bottom_right=True, width=0) \
            if False else pygame.draw.polygon(s, th["ink"], [(W - 40, 22), (W - 40, 54), (W - 28, 49), (W - 24, 38), (W - 28, 27)])
        self.draw_board()
        self.draw_status()
        self.draw_panel()
        mouse = pygame.mouse.get_pos()
        for b in self.buttons:
            if b.show():
                self.draw_button(b, mouse)

    def draw_button(self, b, mouse):
        th, s = self.th, self.screen
        en = b.enabled()
        col = th["btn"]
        txt = th["ink"] if en else th["sub"]
        if b.active() or b.primary:
            col, txt = th["accent"], th["on_accent"]
            if not b.active() and b.primary and b.rect.collidepoint(mouse) and en:
                col = tuple(min(255, c + 22) for c in col)
        elif b.rect.collidepoint(mouse) and en:
            col = th["hover"]
        pygame.draw.rect(s, col, b.rect, border_radius=8)
        self.text(b.text(), 16, txt, b.rect.centerx, b.rect.centery, bold=b.active() or b.primary, center=True,
                  maxw=b.rect.w - 8)

    def draw_board(self):
        th, s = self.th, self.screen
        a = self.ai
        sel_val = None
        if a is None and self.sel is not None:
            sel_val = self.grid()[self.sel]
        g = self.grid()
        for i in range(81):
            r, c = divmod(i, 9)
            rect = pygame.Rect(BX + c * CELL, BY + r * CELL, CELL, CELL)
            bg = th["cell"]
            if a is None and self.sel is not None:
                if i == self.sel:
                    bg = th["sel"]
                elif i in core.PEERS[self.sel]:
                    bg = th["peer"]
                elif sel_val and g[i] == sel_val:
                    bg = th["same"]
            if a is None and i in self.conflicts:
                bg = th["bad_bg"]
            if a is not None:
                if i == a.cur:
                    bg = th["bad_bg"] if a.wipe else th["cur"]
                elif i == a.via:
                    bg = th["via"]
            pygame.draw.rect(s, bg, rect)
        # grid lines
        for k in range(10):
            w = 3 if k % 3 == 0 else 1
            col = th["thick"] if k % 3 == 0 else th["thin"]
            pygame.draw.line(s, col, (BX, BY + k * CELL), (BX + 9 * CELL, BY + k * CELL), w)
            pygame.draw.line(s, col, (BX + k * CELL, BY), (BX + k * CELL, BY + 9 * CELL), w)
        # contents
        for i in range(81):
            r, c = divmod(i, 9)
            x, y = BX + c * CELL, BY + r * CELL
            if a is not None:
                d = a.dom[i]
                if core.POP[d] == 1:
                    k = a.kind[i]
                    col = th["given"] if k == GIVEN else th["guess"] if k == GUESS else th["single"]
                    self.blit_big(core.VAL[d], x, y, col, k == GIVEN)
                else:
                    self.blit_cands(d, x, y, a.cur == i)
            else:
                v = g[i]
                if v:
                    col = th["given"] if self.givens[i] else th["user"]
                    if i in self.conflicts:
                        col = th["bad"]
                    elif i in self.wrong:
                        col = th["warn"]
                    self.blit_big(v, x, y, col, bool(self.givens[i]))
                elif self.cdom is not None:
                    self.blit_cands(self.cdom[i], x, y, False)

    def blit_big(self, d, x, y, color, bold):
        img = self.glyph(d, 40, color, bold)
        self.screen.blit(img, img.get_rect(center=(x + CELL // 2, y + CELL // 2 + 1)))

    def blit_cands(self, dom, x, y, hot):
        col = self.th["ink"] if hot else self.th["sub"]
        for k in range(9):
            if dom >> k & 1:
                img = self.glyph(k + 1, 15, col)
                cx = x + 11 + (k % 3) * 21
                cy = y + 11 + (k // 3) * 21
                self.screen.blit(img, img.get_rect(center=(cx, cy)))

    def draw_status(self):
        th, s = self.th, self.screen
        msg, kind = self.status
        col = {"ok": th["ok"], "bad": th["bad"], "warn": th["warn"]}.get(kind, th["ink"])
        r = pygame.Rect(BX, BY + 9 * CELL + 16, 9 * CELL, 52)
        pygame.draw.rect(s, th["panel"], r, border_radius=8)
        pygame.draw.rect(s, col, (r.x, r.y, 4, r.h), border_top_left_radius=8, border_bottom_left_radius=8)
        f, lines, cur = self.font(15, True), [], ""
        for word in msg.split():
            if f.size((cur + " " + word).strip())[0] > r.w - 32 and cur:
                lines.append(cur)
                cur = word
            else:
                cur = (cur + " " + word).strip()
        lines.append(cur)
        for k, ln in enumerate(lines[:2]):
            self.text(ln, 15, col, r.x + 16, r.y + 7 + k * 21, bold=True, maxw=r.w - 28)

    def draw_panel(self):
        th, s = self.th, self.screen
        self.text("Speed", 16, th["sub"], PX + 252, 267)
        lv = SPEEDS[self.speed_i]
        self.text("instant" if lv == 0 else f"{lv} events/s", 16, th["ink"], PX + 306, 267, bold=True)
        box = pygame.Rect(PX, 352, PW, 132)
        pygame.draw.rect(s, th["panel"], box, border_radius=10)
        a = self.ai
        x, y = box.x + 16, box.y + 10
        if a:
            T = a.T
            self.text(a.phase(), 18, th["accent"], x, y, bold=True)
            rows = [("Values pruned", f"{a.cnt['remove']} / {T.removed}"),
                    ("Guesses", f"{a.cnt['guess']} / {T.guesses}"),
                    ("Backtracks", f"{a.cnt['backtrack']} / {T.backtracks}"),
                    ("Arcs revised", f"{T.arcs}"),
                    ("Solver time", f"{T.seconds * 1000:.2f} ms")]
            for k, (lab, val) in enumerate(rows):
                self.text(lab, 15, th["sub"], x + (k % 2) * 240, y + 30 + (k // 2) * 24)
                self.text(val, 15, th["ink"], x + 118 + (k % 2) * 240, y + 30 + (k // 2) * 24, bold=True)
            frac = a.idx / max(1, len(T.events))
            bar = pygame.Rect(x, box.bottom - 22, PW - 32, 8)
            pygame.draw.rect(s, th["btn"], bar, border_radius=4)
            pygame.draw.rect(s, th["accent"], (bar.x, bar.y, int(bar.w * frac), bar.h), border_radius=4)
        else:
            g = self.grid()
            self.text("Board" if self.editing else "Puzzle", 18, th["accent"], x, y, bold=True)
            given = sum(1 for v in self.givens if v)
            filled = sum(1 for i in range(81) if self.user[i])
            el = int((self.t_done or time.time()) - self.t0)
            rows = [("Givens", str(given)), ("Your entries", str(filled)), ("Empty", str(81 - sum(1 for v in g if v))),
                    ("Violations", str(len(self.conflicts))), ("Play time", "-" if self.editing else f"{el // 60}:{el % 60:02d}")]
            for k, (lab, val) in enumerate(rows):
                self.text(lab, 15, th["sub"], x + (k % 2) * 240, y + 30 + (k // 2) * 24)
                self.text(val, 15, th["ink"], x + 118 + (k % 2) * 240, y + 30 + (k // 2) * 24, bold=True)
        # event log
        log = pygame.Rect(PX, 498, PW, H - 498 - 24)
        pygame.draw.rect(s, th["panel"], log, border_radius=10)
        self.text("Solver log", 16, th["sub"], log.x + 16, log.y + 10, bold=True)
        if a:
            col = {"given": th["given"], "remove": th["ink"], "single": th["single"], "wipe": th["bad"],
                   "guess": th["guess"], "backtrack": th["warn"], "solved": th["ok"], "unsolvable": th["bad"]}
            for k, ev in enumerate(list(a.log)[-11:]):
                self.text(core.event_text(ev), 15, col.get(ev[0], th["ink"]), log.x + 16, log.y + 36 + k * 19,
                          maxw=log.w - 32)
        else:
            tips = ["Press Solve (AI) to watch arc consistency work:",
                    "  white cells show their remaining candidates (the domain)",
                    "  yellow = cell being revised, orange = the arc's other cell",
                    "  green = singleton found, purple = guess, red = wipe-out",
                    "Candidates button shows live pencil marks on your own board.",
                    "",
                    "Keys: 1-9 enter, Backspace clear, arrows move, Space play/pause,",
                    "Enter step, S solve, N new puzzle, C candidates, T theme"]
            for k, t in enumerate(tips):
                self.text(t, 15, th["sub"], log.x + 16, log.y + 36 + k * 20, maxw=log.w - 32)

    # ======[ Main loop ]=========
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
