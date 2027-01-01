"""Qt-independent geometry from 2.3 routing_simple.py, in scene coordinates."""
from collections import defaultdict

W, H = 132, 62
DX, DY = 178, 126


def components(nodes, edges):
    neighbors = defaultdict(set)
    for a, b in edges:
        neighbors[a].add(b)
        neighbors[b].add(a)
    remaining = set(nodes)
    while remaining:
        todo = [min(remaining)]
        group = set()
        while todo:
            n = todo.pop()
            if n in remaining:
                remaining.remove(n)
                group.add(n)
                todo.extend(neighbors[n] & remaining)
        yield group


def place(nodes, edges, outputs):
    """Layer connected groups left to right. Break cycles only for placement."""
    positions = {}
    row = 0
    groups = sorted(components(nodes, edges), key=lambda g: (not g & outputs, -len(g)))
    for group in groups:
        parents = {i: set() for i in group}
        fanout = defaultdict(int)
        for a, b in edges:
            if a in group and b in group and a != b:
                parents[b].add(a)
                fanout[a] += 1
        columns = {}
        spine = {}
        remaining = set(group)
        while remaining:
            # Prefer a cycle entry already reached from upstream.
            n = min(remaining, key=lambda i: (
                len(parents[i] & remaining), not parents[i] & columns.keys(), not fanout[i], fanout[i], i))
            upstream = parents[n] & columns.keys()
            columns[n] = 1 + max((columns[i] for i in upstream), default=-1)
            # Keep the shortest route to a physical output on the first row.
            prior = min((spine[i] for i in upstream), key=lambda path: (len(path), path), default=[])
            spine[n] = prior + [n]
            remaining.remove(n)
        end = max(group, key=lambda i: (i in outputs, columns[i], -i))
        main = set(spine[end])
        occupied = defaultdict(set)
        for branch in [main, *components(group - main, edges)]:
            lane = 0 if branch is main else 1
            for n in sorted(branch, key=lambda i: (columns[i], i)):
                level = lane
                while columns[n] in occupied[level]:
                    level += 1
                occupied[level].add(columns[n])
                positions[n] = (columns[n], row + level)
        row += len(occupied)
    return positions


def route(start, end, blocked, offset=0, spacing=DX):
    """Use the gutters between cells for detours and the space below for returns."""
    x, y = start
    u, v = end
    right, left = x + W, u
    middle = y + H / 2
    dest = v + H / 2 + offset
    if x == u and y == v:
        return [(right, middle), (right + 19, middle), (right + 19, y + H + 26),
                (x + W / 2, y + H + 26), (x + W / 2, y + H)]
    if y == v and x > u:
        return [(x + W / 2, y + H), (x + W / 2, y + H + 26),
                (u + W / 2 + offset, y + H + 26), (u + W / 2 + offset, v + H)]
    if x == u and not blocked:
        a, b = (y + H, v) if y < v else (y, v + H)
        return [(x + W / 2 + offset, a), (u + W / 2 + offset, b)]
    if x == u:
        side = x - 22
        return [(x, middle), (side, middle), (side, dest), (u, dest)]
    if y == v and not blocked:
        return [(right, dest), (left, dest)]
    if u - x == spacing:
        return [(right, middle), (right + 22, middle), (right + 22, dest), (left, dest)]
    track = y + H + 24 if v >= y else y - 24
    return [(right, middle), (right + 16, middle), (right + 16, track),
            (left - 16, track), (left - 16, dest), (left, dest)]


def diagram(ports, wires, count):
    kinds = defaultdict(set)
    lookup = {}
    for port in ports:
        kinds[port["module"]].add(port["kind"])
        lookup[port["key"]] = port
    audio_modules = {n for n, k in kinds.items() if "audio_out" in k or
                     ("audio_in" in k and "cv_out" not in k)}
    routes = defaultdict(list)
    for row, wire in enumerate(wires):
        a, b = lookup.get(wire["source"]), lookup.get(wire["destination"])
        if a and b and compatible(a, b):
            routes[a["module"], b["module"], a["kind"].split("_")[0]].append(row)
    audio = {(a, b) for a, b, signal in routes if signal == "audio"}
    cv = {(a, b) for a, b, signal in routes if signal == "cv"}
    audio_nodes = {n for edge in audio for n in edge} & audio_modules
    cv_nodes = {n for edge in audio | cv for n in edge} - audio_nodes
    outputs = {b for a, b in audio} - {a for a, b in audio}
    grid = place(audio_nodes, audio, outputs)
    mod = place(cv_nodes, cv, {a for a, b in cv if b in audio_nodes})
    bottom = max((y for _, y in grid.values()), default=-1) + 1
    grid.update({n: (x, y + bottom) for n, (x, y) in mod.items()})
    # Include disconnected modules so an empty graph can be wired from scratch.
    start = max((y for _, y in grid.values()), default=-1) + 1
    for i, n in enumerate(sorted(set(range(count)) - grid.keys())):
        grid[n] = (i % 4, start + i // 4)
    nodes = [dict(module=n, x=x * DX, y=y * DY, audio=n in audio_modules)
             for n, (x, y) in grid.items()]
    occupied = set(grid.values())
    spacing = DX
    incoming = defaultdict(list)
    bottom_inputs = defaultdict(list)
    for edge in routes:
        a, b, signal = edge
        x, y = grid[a]
        u, v = grid[b]
        # Approach audio modules from below when a control has a clear path.
        if (signal == "cv" and y > v and x < u and b in audio_nodes
                and all((i, y) not in occupied for i in range(x + 1, u + 1))
                and all((u, i) not in occupied for i in range(v + 1, y))):
            bottom_inputs[b].append(edge)
        else:
            incoming[b].append(edge)
    # Match incoming arrows to source height so parallel branches don't cross.
    for edges in incoming.values():
        edges.sort(key=lambda e: grid[e[0]][1])
    for edges in bottom_inputs.values():
        edges.sort(key=lambda e: grid[e[0]][1])
    links = []
    for edge, pairs in routes.items():
        a, b, signal = edge
        x, y = grid[a]
        u, v = grid[b]
        blocked = any((i, y) in occupied for i in range(x + 1, u)) if y == v else any(
            (x, i) in occupied for i in range(min(y, v) + 1, max(y, v)))
        if edge in bottom_inputs[b]:
            entries = bottom_inputs[b]
            cx = u * spacing + W * (entries.index(edge) + 1) / (len(entries) + 1)
            cy = y * DY + H / 2
            points = [(x * spacing + W, cy), (cx, cy), (cx, v * DY + H)]
        else:
            entries = incoming[b]
            offset = (entries.index(edge) - (len(entries) - 1) / 2) * min(14, 42 / len(entries))
            points = route((x * spacing, y * DY), (u * spacing, v * DY), blocked, offset, spacing)
        links.append(dict(rows=pairs, points=points, audio=signal == "audio"))
    return nodes, links


def compatible(source, target):
    return source["kind"] in ("audio_out", "cv_out") and target["kind"] == source["kind"].replace("_out", "_in")
