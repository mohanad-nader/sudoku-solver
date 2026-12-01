"""
core.py - Sudoku as a Constraint Satisfaction Problem.

Variables : the 81 cells (index = row * 9 + col)
Domains   : subsets of {1..9}, stored as 9-bit integers (bit k-1 set <=> value k allowed)
Constraints: binary "!=" between every pair of cells that share a row, column or 3x3 box

Everything the solver needs (peers, units) is precomputed once at import time.
"""
import time
from collections import deque

# ======[ Geometry (built once) ]=========
ALL = 0x1FF                                   # domain {1..9}
ROW = [i // 9 for i in range(81)]
COL = [i % 9 for i in range(81)]
BOX = [(i // 27) * 3 + (i % 9) // 3 for i in range(81)]

UNITS = (
    [[r * 9 + c for c in range(9)] for r in range(9)]                        # 9 rows
    + [[r * 9 + c for r in range(9)] for c in range(9)]                      # 9 columns
    + [[(br * 3 + r) * 9 + bc * 3 + c for r in range(3) for c in range(3)]   # 9 boxes
       for br in range(3) for bc in range(3)]
)

PEERS = []
for _i in range(81):
    _p = {c for u in UNITS if _i in u for c in u}
    _p.discard(_i)
    PEERS.append(tuple(sorted(_p)))           # always 20 peers per cell
NUM_ARCS = sum(len(p) for p in PEERS)         # 1620 directed arcs (810 pairs)

POP = [bin(i).count("1") for i in range(512)]  # popcount table, faster than bin().count
VAL = {1 << k: k + 1 for k in range(9)}        # single-bit mask -> digit


def name(i):
    """Cell label used in logs and trees, e.g. R3C7."""
    return f"R{ROW[i] + 1}C{COL[i] + 1}"


# ======[ Parsing / printing ]=========
def parse(text):
    """81 chars of digits (0 . _ for empty). Whitespace and | - + are ignored."""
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


# ======[ Direct rule violations (no search) ]=========
def find_conflicts(grid):
    """Return (set of violating cells, first message or None)."""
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


# ======[ Domains + AC-3 ]=========
def build(grid):
    """Initial domain reduction: givens become singletons, empties get {1..9}."""
    dom = [ALL] * 81
    todo = []
    for i, v in enumerate(grid):
        if v:
            dom[i] = 1 << (v - 1)
            todo.append(i)
    return dom, todo


def propagate(dom, todo):
    """
    Fast AC-3 for the != constraint (modifies dom in place).

    For X_i != X_j an arc (X_i, X_j) can only remove a value when D(X_j) is a
    singleton {v}: then v has to leave D(X_i). So instead of queueing 1620 arcs
    and testing every value pair, we queue only cells that just became singletons
    and strip their bit from the 20 peers. Same fixed point as textbook AC-3,
    far less work. Returns False on a domain wipe-out.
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
                if not di & (di - 1):          # became a singleton
                    todo.append(i)
    return True


def revise(dom, i, j):
    """Textbook REVISE(X_i, X_j) with the != constraint."""
    changed = False
    for k in range(9):
        b = 1 << k
        if dom[i] & b and not dom[j] & ~b:     # no w in D(j) with w != k
            dom[i] &= ~b
            changed = True
    return changed


def ac3_textbook(dom):
    """Reference AC-3 over all 1620 arcs. Used by tests/benchmark only."""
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
    """Singleton domains -> digits, everything else 0."""
    return [VAL.get(d, 0) for d in dom]


# ======[ Backtracking search with MAC + MRV ]=========
def _search(dom, limit, sols, st, rng=None):
    """
    Backtracking. After every guess we re-run AC (maintaining arc consistency, MAC)
    and always branch on the cell with the Minimum Remaining Values.
    Stops once `limit` solutions are stored in sols. st[0] counts branching nodes.
    """
    best, bp = -1, 10
    for c in range(81):
        p = POP[dom[c]]
        if 1 < p < bp:
            best, bp = c, p
            if p == 2:                         # cannot do better than 2
                break
    if best < 0:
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
        nd = dom[:]                            # 81 ints, copying is cheap
        nd[best] = b
        if propagate(nd, [best]) and _search(nd, limit, sols, st, rng):
            return True
    return False


def solve(grid, limit=1, rng=None):
    """Return (list of solutions as grids, branching nodes). Empty list => unsolvable."""
    dom, todo = build(grid)
    st, sols = [0], []
    if propagate(dom, todo):
        _search(dom, limit, sols, st, rng)
    return [to_grid(s) for s in sols], st[0]


def validate(grid):
    """
    Check an input board. Returns (status, message, conflict_cells).
    status: 'unique' | 'multiple' | 'conflict' | 'unsolvable' | 'empty'
    """
    bad, msg = find_conflicts(grid)
    if bad:
        return "conflict", "Rule violation: " + msg, bad
    if not any(grid):
        return "empty", "The board is empty", set()
    sols, _ = solve(grid, limit=2)
    if not sols:
        return "unsolvable", "No solution exists (backtracking exhausted every branch)", set()
    if len(sols) == 1:
        return "unique", "Valid puzzle, exactly one solution", set()
    return "multiple", "Solvable, but has more than one solution", set()


# ======[ Baselines for the benchmark ]=========
class GaveUp(Exception):
    pass


def solve_naive(grid, node_cap=3_000_000, time_cap=20.0):
    """
    Plain backtracking: fixed row-major order, no inference.
    Row/col/box used-masks make the legality check O(1). Returns (grid|None, nodes, timed_out).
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
    """Forward checking only: strip b from the peers of c, no cascade."""
    for p in PEERS[c]:
        d = dom[p]
        if d & b:
            d &= ~b
            if not d:
                return False
            dom[p] = d
    return True


def solve_fc(grid, node_cap=3_000_000, time_cap=20.0):
    """Backtracking + MRV + forward checking (one level of pruning). Returns (grid|None, nodes, timed_out)."""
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


# ======[ Traced solve (GUI replay, report, trees) ]=========
class Result:
    """Outcome of solve_traced: events, stats and the solution grid (or None)."""
    def __init__(self):
        self.events = []
        self.solution = None
        self.eid = 0
        self.arcs = self.removed = self.singles = self.guesses = self.backtracks = 0
        self.ac_only = False        # True when arc consistency alone filled the board
        self.seconds = 0.0

    def stats(self):
        return {"arcs revised": self.arcs, "values pruned": self.removed,
                "singletons found": self.singles, "guesses": self.guesses,
                "backtracks": self.backtracks, "solved by AC-3 alone": self.ac_only,
                "solver time (ms)": round(self.seconds * 1000, 3)}


def _prop_traced(dom, cause, todo, T):
    """Same fixed point as propagate(), but BFS order and every change is logged."""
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
    The assignment's loop, recorded event by event:
      given -> AC-3 (remove / single / wipe) -> if cells remain: guess + AC-3 + backtrack.
    Event tuples:
      ("given", cell, v)                       ("remove", cell, v, via_cell, id, parent_id)
      ("single", cell, v, id)                  ("wipe", cell, via_cell)
      ("guess", cell, v, depth, id)            ("backtrack", cell, v, depth)
      ("solved",) / ("unsolvable",)
    parent_id < 0 means the reason is the given cell (-parent_id - 1).
    """
    T = Result()
    t0 = time.perf_counter()
    dom, cause, todo = [ALL] * 81, [0] * 81, deque()
    for i, v in enumerate(grid):
        if v:
            dom[i] = 1 << (v - 1)
            cause[i] = -1 - i
            todo.append(i)
            T.events.append(("given", i, v))
    ok = _prop_traced(dom, cause, todo, T)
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


# ======[ Trees and text report ]=========
def event_text(ev):
    t = ev[0]
    if t == "given":
        return f"{name(ev[1])} = {ev[2]}  (given)"
    if t == "remove":
        return f"{name(ev[1])} loses {ev[2]}  via arc ({name(ev[1])}, {name(ev[3])})"
    if t == "single":
        return f"{name(ev[1])} -> {ev[2]}  (singleton domain)"
    if t == "wipe":
        return f"WIPE-OUT at {name(ev[1])} (via {name(ev[2])})"
    if t == "guess":
        return f"GUESS {name(ev[1])} = {ev[2]}  (depth {ev[3]})"
    if t == "backtrack":
        return f"BACKTRACK {name(ev[1])} = {ev[2]}  (depth {ev[3]})"
    return "SOLVED" if t == "solved" else "NO SOLUTION"


def _phase1(events):
    """Events before the first guess = the pure arc consistency phase."""
    for k, e in enumerate(events):
        if e[0] in ("guess", "solved", "unsolvable"):
            return events[:k]
    return events


def _walk(kids, start_children, line):
    """Iterative pre-order print of a tree with |-- / `-- branches."""
    out = []
    stack = [(c, "", k == len(start_children) - 1) for k, c in reversed(list(enumerate(start_children)))]
    while stack:
        node, pre, last = stack.pop()
        out.append(pre + ("`-- " if last else "|-- ") + line(node))
        ch = kids.get(node[1] if isinstance(node, tuple) else node, [])
        npre = pre + ("    " if last else "|   ")
        for k in range(len(ch) - 1, -1, -1):
            stack.append((ch[k], npre, k == len(ch) - 1))
    return out


def arc_tree_text(T):
    """
    Event tree. Roots are the givens. A child 'X_i loses v via (X_i, X_j)' hangs under the
    event that made D(X_j) a singleton, so a branch read top-down is the full cause chain.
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
    kid_of_event = {k: v for k, v in kids.items()}

    def line(e):
        tag = f"  => {name(e[1])} = {singles[e[4]][2]}" if e[4] in singles else ""
        return f"#{e[4]} {name(e[1])} loses {e[2]} via {name(e[3])}{tag}"

    for g in givens:
        root = -1 - g[1]
        if root not in kids:
            continue
        out.append(f"{name(g[1])} = {g[2]}  (given)")
        # children are keyed by event id (index 4); map so _walk can find them
        stack = [(c, "", k == len(kids[root]) - 1) for k, c in reversed(list(enumerate(kids[root])))]
        while stack:
            e, pre, last = stack.pop()
            out.append(pre + ("`-- " if last else "|-- ") + line(e))
            ch = kid_of_event.get(e[4], [])
            npre = pre + ("    " if last else "|   ")
            for k in range(len(ch) - 1, -1, -1):
                stack.append((ch[k], npre, k == len(ch) - 1))
    return "\n".join(out)


def cell_tree(T):
    """Compact tree over cells: parent -> child means 'the arc from parent finished child's domain'."""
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
    out = ["CELL TREE (compact view: the parent's arc finished the child's domain)",
           f"{len(parent)} cells solved by arc consistency", ""]
    for g in givens:
        if g not in kids:
            continue
        out.append(f"{name(g)} = {val[g]}  (given)")
        stack = [(c, "", k == len(kids[g]) - 1) for k, c in reversed(list(enumerate(kids[g])))]
        while stack:
            c, pre, last = stack.pop()
            out.append(pre + ("`-- " if last else "|-- ") + f"{name(c)} = {val[c]}")
            ch = kids.get(c, [])
            npre = pre + ("    " if last else "|   ")
            for k in range(len(ch) - 1, -1, -1):
                stack.append((ch[k], npre, k == len(ch) - 1))
    return "\n".join(out)


def cell_tree_dot(T):
    """Graphviz source for the compact tree:  dot -Tpng tree.dot -o tree.png"""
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
        return "SEARCH PHASE\nnot needed: arc consistency filled the board"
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
    parts = ["PUZZLE", fmt(grid), "", "STATS"]
    parts += [f"  {k}: {v}" for k, v in T.stats().items()]
    parts += ["", "SOLUTION" if T.solution else "NO SOLUTION", fmt(T.solution) if T.solution else "",
              "", arc_tree_text(T), "", cell_tree_text(T), "", search_outline_text(T)]
    return "\n".join(parts)
