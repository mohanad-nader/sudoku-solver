"""
core.py - Sudoku as a CSP (all the solving logic, no GUI here)

variables   : the 81 cells, index = row * 9 + col
domains     : stored as a 9 bit number, bit (k-1) is set when digit k is still possible
constraints : "!=" between every two cells in the same row, column or 3x3 box
"""
import time
from collections import deque

# ---------- board geometry (built once when the file is imported) ----------

ALL = 0x1FF                                   # domain {1..9}
ROW = [i // 9 for i in range(81)]
COL = [i % 9 for i in range(81)]
BOX = [(i // 27) * 3 + (i % 9) // 3 for i in range(81)]

# 27 units: 9 rows, then 9 columns, then 9 boxes
UNITS = (
    [[r * 9 + c for c in range(9)] for r in range(9)]
    + [[r * 9 + c for r in range(9)] for c in range(9)]
    + [[(br * 3 + r) * 9 + bc * 3 + c for r in range(3) for c in range(3)]
       for br in range(3) for bc in range(3)]
)

# peers = every cell that shares a unit with this one (always 20)
PEERS = []
for _i in range(81):
    _p = {c for u in UNITS if _i in u for c in u}
    _p.discard(_i)
    PEERS.append(tuple(sorted(_p)))
NUM_ARCS = sum(len(p) for p in PEERS)         # 1620 directed arcs (810 pairs)

POP = [bin(i).count("1") for i in range(512)]  # how many digits a domain has
VAL = {1 << k: k + 1 for k in range(9)}        # single bit -> the digit


def name(i):
    """Cell label like R3C7 (row 3, column 7)."""
    return f"R{ROW[i] + 1}C{COL[i] + 1}"


def dom_text(d):
    """Domain as text, e.g. {1,4,9}."""
    return "{" + ",".join(str(k + 1) for k in range(9) if d >> k & 1) + "}"


# ---------- reading and printing boards ----------

def parse(text):
    """Turn 81 characters into a list of digits. 0 . _ mean empty, everything else is ignored."""
    out = []
    for ch in text:
        if ch in "0._":
            out.append(0)
        elif ch in "123456789":
            out.append(int(ch))
    if len(out) != 81:
        raise ValueError(f"expected 81 cells, got {len(out)}")
    return out


def fmt(grid):
    """Board as text with the 3x3 boxes separated."""
    lines = []
    for r in range(9):
        if r in (3, 6):
            lines.append("------+-------+------")
        row = []
        for c in range(9):
            if c in (3, 6):
                row.append("|")
            v = grid[r * 9 + c]
            row.append(str(v) if v else ".")
        lines.append(" ".join(row))
    return "\n".join(lines)


# ---------- plain rule check (no search) ----------

def find_conflicts(grid):
    """Returns (set of cells that break a rule, message for the first problem or None)."""
    bad, msg = set(), None
    for ui, unit in enumerate(UNITS):
        seen = {}
        for c in unit:
            v = grid[c]
            if not v:
                continue
            if v in seen:
                bad.add(c)
                bad.add(seen[v])
                if msg is None:
                    kind = "row" if ui < 9 else "column" if ui < 18 else "box"
                    msg = f"{v} appears twice in {kind} {ui % 9 + 1}"
            else:
                seen[v] = c
    return bad, msg


# ---------- domains and arc consistency (AC-3) ----------

def build(grid):
    """Initial domain reduction: a given gets only its digit, an empty cell gets 1..9."""
    dom = [ALL] * 81
    todo = []
    for i, v in enumerate(grid):
        if v:
            dom[i] = 1 << (v - 1)
            todo.append(i)
    return dom, todo


def propagate(dom, todo):
    """
    Fast AC-3 for the != constraint, changes dom in place.

    An arc (Xi, Xj) can only remove something when Xj has exactly one value left,
    because then that value must leave Xi. So instead of keeping all 1620 arcs in a
    queue we keep the cells that just became singletons and remove their digit from
    their 20 peers. It ends at the same fixed point as the textbook version.
    Returns False if some domain becomes empty.
    """
    while todo:
        j = todo.pop()
        bj = dom[j]
        for i in PEERS[j]:
            di = dom[i]
            if di & bj:
                di &= ~bj
                if not di:
                    return False
                dom[i] = di
                if not di & (di - 1):          # only one digit left in i
                    todo.append(i)
    return True


def revise(dom, i, j):
    """Textbook REVISE(Xi, Xj) for !=: drop a value from D(i) if D(j) has nothing different from it."""
    changed = False
    for k in range(9):
        b = 1 << k
        if dom[i] & b and not dom[j] & ~b:
            dom[i] &= ~b
            changed = True
    return changed


def ac3_textbook(dom):
    """Plain AC-3 over all 1620 arcs. Only the tests and the benchmark use it."""
    queue = deque((i, j) for i in range(81) for j in PEERS[i])
    revisions = 0
    while queue:
        i, j = queue.popleft()
        revisions += 1
        if revise(dom, i, j):
            if not dom[i]:
                return False, revisions
            for k in PEERS[i]:
                if k != j:
                    queue.append((k, i))
    return True, revisions


def to_grid(dom):
    """Cells with one value left become that digit, the others 0."""
    return [VAL.get(d, 0) for d in dom]


# ---------- backtracking search (MAC + MRV) ----------

def _search(dom, limit, sols, st, rng=None):
    """
    Backtracking. After every guess arc consistency runs again (MAC) and the next
    cell to guess is the one with the fewest values left (MRV).
    Stops when `limit` solutions were found. st[0] counts the nodes where we branched.
    """
    # pick the cell with the smallest domain bigger than 1
    best, bp = -1, 10
    for c in range(81):
        p = POP[dom[c]]
        if 1 < p < bp:
            best, bp = c, p
            if p == 2:                         # 2 is the smallest possible, stop looking
                break
    if best < 0:                               # nothing left to guess, board is solved
        sols.append(dom)
        return len(sols) >= limit
    st[0] += 1
    m, bits = dom[best], []
    while m:
        b = m & -m
        bits.append(b)
        m ^= b
    if rng:
        rng.shuffle(bits)
    for b in bits:
        nd = dom[:]                            # copy of 81 numbers, cheap to undo by just dropping it
        nd[best] = b
        if propagate(nd, [best]) and _search(nd, limit, sols, st, rng):
            return True
    return False


def solve(grid, limit=1, rng=None):
    """Returns (list of solution grids, number of branching nodes). Empty list = no solution."""
    dom, todo = build(grid)
    st, sols = [0], []
    if propagate(dom, todo):
        _search(dom, limit, sols, st, rng)
    return [to_grid(s) for s in sols], st[0]


def validate(grid):
    """
    Checks a board the user typed. Returns (status, message, bad cells).
    status is one of: unique, multiple, conflict, unsolvable, empty
    """
    bad, msg = find_conflicts(grid)
    if bad:
        return "conflict", "Rule violation: " + msg, bad
    if not any(grid):
        return "empty", "The board is empty", set()
    sols, _ = solve(grid, limit=2)             # asking for 2 tells us if it is unique
    if not sols:
        return "unsolvable", "No solution exists", set()
    if len(sols) == 1:
        return "unique", "Valid puzzle, exactly one solution", set()
    return "multiple", "Solvable, but has more than one solution", set()


# ---------- the two weaker solvers used in the benchmark ----------

class GaveUp(Exception):
    pass


def solve_naive(grid, node_cap=3_000_000, time_cap=20.0):
    """
    Plain backtracking, cells in fixed order, no inference at all.
    The row / column / box masks only make the "is this digit legal" check fast.
    Returns (grid or None, nodes, timed_out).
    """
    rows, cols, boxes = [0] * 9, [0] * 9, [0] * 9
    g = grid[:]
    for i, v in enumerate(g):
        if v:
            b = 1 << (v - 1)
            if rows[ROW[i]] & b or cols[COL[i]] & b or boxes[BOX[i]] & b:
                return None, 0, False
            rows[ROW[i]] |= b
            cols[COL[i]] |= b
            boxes[BOX[i]] |= b
    empties = [i for i in range(81) if not g[i]]
    n, t0, total = len(empties), time.perf_counter(), [0]

    def rec(k):
        if k == n:
            return True
        c = empties[k]
        r, cc, bx = ROW[c], COL[c], BOX[c]
        avail = ~(rows[r] | cols[cc] | boxes[bx]) & ALL
        while avail:
            b = avail & -avail
            avail ^= b
            total[0] += 1
            if total[0] & 4095 == 0 and (total[0] > node_cap or time.perf_counter() - t0 > time_cap):
                raise GaveUp
            rows[r] |= b; cols[cc] |= b; boxes[bx] |= b
            g[c] = VAL[b]
            if rec(k + 1):
                return True
            rows[r] ^= b; cols[cc] ^= b; boxes[bx] ^= b
            g[c] = 0
        return False

    try:
        ok = rec(0)
    except GaveUp:
        return None, total[0], True
    return (g if ok else None), total[0], False


def _fc_assign(dom, c, b):
    """Forward checking: remove digit b from the peers of c, one level only."""
    for p in PEERS[c]:
        d = dom[p]
        if d & b:
            d &= ~b
            if not d:
                return False
            dom[p] = d
    return True


def solve_fc(grid, node_cap=3_000_000, time_cap=20.0):
    """Backtracking + MRV + forward checking. Returns (grid or None, nodes, timed_out)."""
    dom, assigned = [ALL] * 81, [False] * 81
    for i, v in enumerate(grid):
        if v:
            b = 1 << (v - 1)
            if not dom[i] & b:
                return None, 0, False
            dom[i] = b
            if not _fc_assign(dom, i, b):
                return None, 0, False
            assigned[i] = True
    t0, total = time.perf_counter(), [0]

    def rec(dom):
        best, bp = -1, 10
        for c in range(81):
            if not assigned[c]:
                p = POP[dom[c]]
                if p < bp:
                    best, bp = c, p
                    if p == 1:
                        break
        if best < 0:
            return dom
        assigned[best] = True
        m = dom[best]
        while m:
            b = m & -m
            m ^= b
            total[0] += 1
            if total[0] & 1023 == 0 and (total[0] > node_cap or time.perf_counter() - t0 > time_cap):
                raise GaveUp
            nd = dom[:]
            nd[best] = b
            if _fc_assign(nd, best, b):
                r = rec(nd)
                if r:
                    return r
        assigned[best] = False
        return None

    try:
        res = rec(dom)
    except GaveUp:
        return None, total[0], True
    return (to_grid(res) if res else None), total[0], False


# ---------- solving with a recorded trace (GUI replay and the step log) ----------

class Result:
    """What solve_traced gives back: the event list, some counters and the solution."""

    def __init__(self):
        self.events = []
        self.solution = None
        self.eid = 0                # id counter for removals and guesses
        self.arcs = self.removed = self.singles = self.guesses = self.backtracks = 0
        self.ac_arcs = 0            # arcs revised by the AC-3 phase only
        self.ac_only = False        # True when arc consistency alone filled the board
        self.seconds = 0.0

    def stats(self):
        return {"arcs revised": self.arcs, "values pruned": self.removed,
                "singletons found": self.singles, "guesses": self.guesses,
                "backtracks": self.backtracks, "solved by AC-3 alone": self.ac_only,
                "solver time (ms)": round(self.seconds * 1000, 3)}


def _ac3_traced(dom, cause, T):
    """
    Textbook AC-3 with a queue of arcs, logging every arc it revises.
    Runs once at the start, on the givens.

    Each step pops an arc (Xi, Xj) and revises D(Xi). If D(Xi) changed, the arcs
    (Xk, Xi) for the other neighbours Xk go to the queue (unless already waiting).
    Events written:
      ("arc", i, j, old_domain, new_domain, added_cells)   one per arc, added_cells = the k of each new arc (k, i)
      ("remove" ...) / ("single" ...) / ("wipe" ...)       follow their arc when the domain changed
    cause[j] is the event that fixed Xj, it is used to build the trees.
    Returns False on a wipe-out.
    """
    queue = deque((i, j) for i in range(81) for j in PEERS[i])
    waiting = set(queue)
    while queue:
        i, j = queue.popleft()
        waiting.discard((i, j))
        T.arcs += 1
        T.ac_arcs += 1
        old, dj = dom[i], dom[j]
        new = old
        if not dj & (dj - 1) and old & dj:     # D(j) has one value and it is also in D(i)
            new = old & ~dj
        added = ()
        if new != old:
            added = tuple(k for k in PEERS[i] if k != j and (k, i) not in waiting)
        T.events.append(("arc", i, j, old, new, added))
        if new == old:
            continue
        T.eid += 1
        e = T.eid
        T.events.append(("remove", i, VAL[dj], j, e, cause[j]))
        T.removed += 1
        dom[i] = new
        if not new:
            T.events.append(("wipe", i, j))
            return False
        if not new & (new - 1):
            cause[i] = e
            T.singles += 1
            T.events.append(("single", i, VAL[new], e))
        for k in added:
            queue.append((k, i))
            waiting.add((k, i))
    return True


def _prop_traced(dom, cause, todo, T):
    """Same fixed point as propagate() but in BFS order and every change is logged (used inside the search)."""
    while todo:
        j = todo.popleft()
        bj, pj = dom[j], cause[j]
        v = VAL[bj]
        for i in PEERS[j]:
            T.arcs += 1
            di = dom[i]
            if di & bj:
                T.eid += 1
                e = T.eid
                T.events.append(("remove", i, v, j, e, pj))
                T.removed += 1
                di &= ~bj
                dom[i] = di
                if not di:
                    T.events.append(("wipe", i, j))
                    return False
                if not di & (di - 1):
                    cause[i] = e
                    T.singles += 1
                    T.events.append(("single", i, VAL[di], e))
                    todo.append(i)
    return True


def _search_traced(dom, cause, depth, T):
    best, bp = -1, 10
    for c in range(81):
        p = POP[dom[c]]
        if 1 < p < bp:
            best, bp = c, p
            if p == 2:
                break
    if best < 0:
        return dom
    m = dom[best]
    while m:
        b = m & -m
        m ^= b
        T.eid += 1
        gid = T.eid
        T.guesses += 1
        T.events.append(("guess", best, VAL[b], depth, gid))
        nd, nc = dom[:], cause[:]
        nd[best], nc[best] = b, gid
        if _prop_traced(nd, nc, deque([best]), T):
            r = _search_traced(nd, nc, depth + 1, T)
            if r:
                return r
        T.backtracks += 1
        T.events.append(("backtrack", best, VAL[b], depth))
    return None


def solve_traced(grid):
    """
    Follows the assignment's loop and records every step:
      givens -> AC-3 (arc by arc) -> if cells are still open: guess, AC-3, backtrack

    Event tuples:
      ("given", cell, v)
      ("arc", i, j, old_dom, new_dom, added_cells)
      ("remove", cell, v, via_cell, id, parent_id)
      ("single", cell, v, id)
      ("wipe", cell, via_cell)
      ("guess", cell, v, depth, id)
      ("backtrack", cell, v, depth)
      ("solved",) or ("unsolvable",)
    A negative parent_id means the reason is a given cell (-parent_id - 1).
    """
    T = Result()
    t0 = time.perf_counter()
    dom, cause = [ALL] * 81, [0] * 81
    for i, v in enumerate(grid):
        if v:
            dom[i] = 1 << (v - 1)
            cause[i] = -1 - i
            T.events.append(("given", i, v))
    ok = _ac3_traced(dom, cause, T)
    if ok:
        T.ac_only = all(POP[d] == 1 for d in dom)
        res = dom if T.ac_only else _search_traced(dom, cause, 1, T)
    else:
        res = None
    T.seconds = time.perf_counter() - t0
    if res:
        T.solution = to_grid(res)
        T.events.append(("solved",))
    else:
        T.events.append(("unsolvable",))
    return T


# ---------- text output: step log, trees, report ----------

def event_text(ev, short=False):
    """One line for an event. short=True is for the narrow GUI log."""
    t = ev[0]
    if t == "given":
        return f"{name(ev[1])} = {ev[2]}  (given)"
    if t == "arc":
        i, j, old, new, added = ev[1:]
        arc = f"arc ({name(i)}, {name(j)})"
        if old == new:
            return f"{arc}: no change, D({name(i)}) = {dom_text(old)}"
        if short:
            return f"{arc}: D({name(i)}) -> {dom_text(new)}   +{len(added)} arcs"
        queued = " ".join(f"({name(k)},{name(i)})" for k in added) or "none"
        return (f"{arc}: D({name(i)}) {dom_text(old)} -> {dom_text(new)}   "
                f"arcs added: {queued}")
    if t == "remove":
        return f"{name(ev[1])} loses {ev[2]}  via arc ({name(ev[1])}, {name(ev[3])})"
    if t == "single":
        return f"{name(ev[1])} -> {ev[2]}  (only one value left)"
    if t == "wipe":
        return f"WIPE-OUT at {name(ev[1])} (via {name(ev[2])})"
    if t == "guess":
        return f"GUESS {name(ev[1])} = {ev[2]}  (depth {ev[3]})"
    if t == "backtrack":
        return f"BACKTRACK {name(ev[1])} = {ev[2]}  (depth {ev[3]})"
    return "SOLVED" if t == "solved" else "NO SOLUTION"


def _phase1(events):
    """The events before the first guess, which is the arc consistency part."""
    for k, e in enumerate(events):
        if e[0] in ("guess", "solved", "unsolvable"):
            return events[:k]
    return events


def arc_steps_text(T):
    """
    The AC-3 step log the lab asks for. One numbered line per arc that was revised:
    did the domain change, what is the new domain, which arcs were added to the queue.
    """
    ev = _phase1(T.events)
    arcs = [e for e in ev if e[0] == "arc"]
    changed = sum(1 for e in arcs if e[3] != e[4])
    out = ["ARC CONSISTENCY STEPS (AC-3)",
           f"{len(arcs)} arcs revised, {changed} changed a domain, {len(arcs) - changed} changed nothing",
           ""]
    out += [f"givens: {', '.join(f'{name(e[1])}={e[2]}' for e in ev if e[0] == 'given')}", ""]
    n = 0
    for e in ev:
        if e[0] == "arc":
            n += 1
            out.append(f"{n:>5}. " + event_text(e))
        elif e[0] == "single":
            out.append("       " + event_text(e))
        elif e[0] == "wipe":
            out.append("       " + event_text(e))
    return "\n".join(out)


def _tree_lines(roots, kids, line):
    """Prints a tree with |-- and `-- branches. Walks with a stack instead of recursion."""
    out = []
    stack = [(c, "", k == len(roots) - 1) for k, c in reversed(list(enumerate(roots)))]
    while stack:
        node, pre, last = stack.pop()
        out.append(pre + ("`-- " if last else "|-- ") + line(node))
        ch = kids(node)
        npre = pre + ("    " if last else "|   ")
        for k in range(len(ch) - 1, -1, -1):
            stack.append((ch[k], npre, k == len(ch) - 1))
    return out


def arc_tree_text(T):
    """
    Cause tree of the removals. Roots are the givens. A line "X loses v via Y" hangs
    under the event that left Y with a single value, so reading a branch from the top
    gives the whole chain of reasons. (The lab only needs the step log above, this is extra.)
    """
    ev = _phase1(T.events)
    kids, singles = {}, {}
    for e in ev:
        if e[0] == "remove":
            kids.setdefault(e[5], []).append(e)
        elif e[0] == "single":
            singles[e[3]] = e
    givens = [e for e in ev if e[0] == "given"]
    out = ["ARC CONSISTENCY TREE (AC-3 phase)",
           f"roots = {len(givens)} given cells, nodes = {sum(1 for e in ev if e[0] == 'remove')} domain reductions", ""]

    def line(e):
        tag = f"  => {name(e[1])} = {singles[e[4]][2]}" if e[4] in singles else ""
        return f"#{e[4]} {name(e[1])} loses {e[2]} via {name(e[3])}{tag}"

    for g in givens:
        root = -1 - g[1]
        if root not in kids:
            continue
        out.append(f"{name(g[1])} = {g[2]}  (given)")
        out += _tree_lines(kids[root], lambda e: kids.get(e[4], []), line)
    return "\n".join(out)


def cell_tree(T):
    """parent[child] = the cell whose arc finished the child's domain, val[cell] = its digit."""
    ev = _phase1(T.events)
    rem = {e[4]: e for e in ev if e[0] == "remove"}
    parent, val = {}, {}
    for e in ev:
        if e[0] == "given":
            val[e[1]] = e[2]
        elif e[0] == "single":
            val[e[1]] = e[2]
            parent[e[1]] = rem[e[3]][3]
    return parent, val


def cell_tree_text(T):
    parent, val = cell_tree(T)
    kids = {}
    for c, p in parent.items():
        kids.setdefault(p, []).append(c)
    givens = [e[1] for e in _phase1(T.events) if e[0] == "given"]
    out = ["CELL TREE (the parent's arc finished the child's domain)",
           f"{len(parent)} cells solved by arc consistency", ""]
    for g in givens:
        if g not in kids:
            continue
        out.append(f"{name(g)} = {val[g]}  (given)")
        out += _tree_lines(kids[g], lambda c: kids.get(c, []), lambda c: f"{name(c)} = {val[c]}")
    return "\n".join(out)


def cell_tree_dot(T):
    """Graphviz source of the cell tree. Draw it with:  dot -Tpng tree.dot -o tree.png"""
    parent, val = cell_tree(T)
    givens = {e[1] for e in _phase1(T.events) if e[0] == "given"}
    lines = ["digraph AC3 {", "  rankdir=TB; node [shape=box, fontname=Helvetica];"]
    for c in sorted(set(parent) | set(parent.values())):
        fill = "#dbe7ff" if c in givens else "#dff5e1"
        lines.append(f'  {name(c)} [label="{name(c)}={val[c]}", style="rounded,filled", fillcolor="{fill}"];')
    for c, p in parent.items():
        lines.append(f"  {name(p)} -> {name(c)};")
    lines.append("}")
    return "\n".join(lines)


def search_outline_text(T):
    ev = T.events
    first = next((k for k, e in enumerate(ev) if e[0] == "guess"), None)
    if first is None:
        return "SEARCH PHASE\nnot needed, arc consistency filled the board"
    out = ["SEARCH PHASE (backtracking + MAC + MRV)"]
    depth = 1
    for e in ev[first:]:
        if e[0] in ("guess", "backtrack"):
            depth = e[3]
            out.append("  " * (depth - 1) + event_text(e))
        elif e[0] == "wipe":
            out.append("  " * depth + event_text(e))
    return "\n".join(out)


def report_text(grid, T):
    """Everything about one run as plain text: puzzle, stats, solution, step log, search."""
    parts = ["PUZZLE", fmt(grid), "", "STATS"]
    parts += [f"  {k}: {v}" for k, v in T.stats().items()]
    parts += ["", "SOLUTION" if T.solution else "NO SOLUTION", fmt(T.solution) if T.solution else "",
              "", arc_steps_text(T), "", search_outline_text(T)]
    return "\n".join(parts)
