"""Optional solver-independent Dijkstra certificate from archived pairwise precedence votes."""

import collections, sys, heapq, math
from collections import Counter
from devices import sim


def guard(t, path, last):
    # Inspect the simulator's history on return only to avoid merging distinct states.
    snap = []

    def monitor(frame, event, arg):
        if event == "return" and frame.f_code == sim.evaluate.__code__:
            snap.append(frozenset(frame.f_locals["h"]))

    sys.setprofile(monitor)
    try:
        r = sim.evaluate(t, path, goal={"branches": []})
    finally:
        sys.setprofile(None)
    e = r["conflict"]
    if e and (last or e["rule"] != "G.reopen_before_end"):
        return None
    return tuple(sorted(r["final"].items())), snap[0]


class Limit(Exception):
    pass


def graph(bags, t, votes):
    edges = []
    ids = 2
    if sum(math.prod(n + 1 for n in b.values()) for b in bags) > 16384:
        raise Limit("count_limit")
    for bag in bags:
        acts = sorted(bag)
        start = tuple(bag[a] for a in acts)

        idx = {}
        todo = collections.deque([(0, start, [], False)])
        while todo:
            src, rem, path, dead = todo.popleft()
            for i, a in enumerate(acts):
                if not rem[i]:
                    continue
                inv = sum(
                    n * (start[j] - rem[j]) for (h, j), n in votes.items() if h == i
                )
                rest = rem[:i] + (rem[i] - 1,) + rem[i + 1 :]
                last = not any(rest)
                state = None if dead else guard(t, path + [a], last)
                c = (int(not dead and state is None), 0, inv, 1)
                if last:
                    dest = 1
                else:
                    key = (rest, state)
                    if key not in idx:
                        idx[key] = ids
                        ids += 1
                        todo.append((idx[key], rest, path + [a], state is None))
                    dest = idx[key]
                edges.append((src, dest, a, c))
                if ids > 80000 or len(edges) > 250000:
                    raise Limit("graph_limit")
    L = max(sum(b.values()) for b in bags)
    P = L * max(e[3][2] for e in edges)

    def weight(c):
        return (c[0] * (P + 1) + c[2]) * (L + 1) + c[3]

    return ids, [(s, t, a, weight(c), c) for s, t, a, c in edges]


def independent(n, edges):
    adj = collections.defaultdict(list)
    for s, t, a, w, c in edges:
        adj[s].append((t, w))
    d = {0: 0}
    q = [(0, 0)]
    while q:
        u, k = heapq.heappop(q)
        if k == 1:
            return u
        if u != d[k]:
            continue
        for t, w in adj[k]:
            if u + w < d.get(t, 10**18):
                d[t] = u + w
                heapq.heappush(q, (u + w, t))
    raise RuntimeError("no path")


def certify(record, task, bag):
    votes = {(i, j): n for i, j, n in record["votes"]}
    n, edges = graph([Counter(bag)], task, votes)
    assert n == record["states"] and len(edges) == record["edges"]
    shortest = independent(n, edges)
    steps = [edges[j] for j in record["path"]]
    assert (
        steps[0][0] == 0
        and steps[-1][1] == 1
        and all(a[1] == b[0] for a, b in zip(steps, steps[1:]))
    )
    assert [v[2] for v in steps] == record["plan"]
    assert sum(v[3] for v in steps) == shortest == record["optimum"]
