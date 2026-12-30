"""Multi-tier arena connectivity, reachability graph, and bottleneck analyzer for Slag Kiln."""

from __future__ import annotations

import heapq
import math
import re
from collections import Counter, defaultdict
from typing import Any

from . import MAP_LONGNAME, MAP_NAME, __version__
from .config import ProjectConfig
from .geometry import MapDocument, Vec3, v_len, v_sub
from .validator import simulate_jumppad

WALK_SPEED_UPS = 320.0
PICKUP_CLASSES = frozenset(
    {
        "item_armor_body",
        "item_armor_combat",
        "item_health_mega",
        "item_health",
        "weapon_railgun",
        "weapon_rocketlauncher",
        "weapon_lightning",
        "weapon_plasmagun",
        "weapon_shotgun",
    }
)


def _classify_tier(z: float) -> int:
    if z < 100.0:
        return 0
    if z < 260.0:
        return 1
    return 2


def _dijkstra(adj: dict[str, list[tuple[str, float, str]]], start: str) -> tuple[dict[str, float], dict[str, tuple[str, str]]]:
    dist: dict[str, float] = {start: 0.0}
    prev: dict[str, tuple[str, str]] = {}
    pq: list[tuple[float, str]] = [(0.0, start)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, math.inf):
            continue
        for v, w, label in adj.get(u, ()):
            nd = d + w
            if nd < dist.get(v, math.inf):
                dist[v] = nd
                prev[v] = (u, label)
                heapq.heappush(pq, (nd, v))
    return dist, prev


def _tarjan_scc(nodes: list[str], adj: dict[str, list[tuple[str, float, str]]]) -> list[list[str]]:
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    sccs: list[list[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal index
        indices[v] = index
        lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)
        for w, _cost, _lbl in adj.get(v, ()):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            sccs.append(sorted(comp))

    for n in nodes:
        if n not in indices:
            strongconnect(n)
    return sccs


def analyze_connectivity_graph(doc: MapDocument, cfg: ProjectConfig | None = None) -> dict[str, Any]:
    """
    Build a directed multi-tier navigation graph over Slag Kiln's spawns, pickups, callout hubs,
    staircases, jump pads, and drop-down shafts; compute strong connectivity, tier reachability,
    graph diameter, vertical choke-point centrality, and cross-check AAS bot reachabilities.
    """
    solid_brushes = doc.solid_player_brushes()
    nodes: dict[str, dict[str, Any]] = {}
    adj: dict[str, list[tuple[str, float, str]]] = defaultdict(list)

    def _add_node(nid: str, pos: Vec3, kind: str, meta: str = "") -> None:
        nodes[nid] = {
            "id": nid,
            "kind": kind,
            "pos": pos,
            "tier": _classify_tier(pos[2]),
            "meta": meta,
        }

    # 1. Spawns, pickups, and callout locations
    counters: Counter[str] = Counter()
    spawn_ids: list[str] = []
    pickup_ids: list[str] = []
    red_origins: list[Vec3] = []
    blue_origins: list[Vec3] = []

    for ent in doc.entities:
        orig = ent.origin_vec()
        if orig is None:
            continue
        cls = ent.classname
        if cls in ("info_player_deathmatch", "team_CTF_redplayer", "team_CTF_blueplayer"):
            counters[cls] += 1
            nid = f"spawn:{cls}:{counters[cls]}"
            _add_node(nid, orig, "spawn", cls)
            spawn_ids.append(nid)
            if cls == "team_CTF_redplayer":
                red_origins.append(orig)
            elif cls == "team_CTF_blueplayer":
                blue_origins.append(orig)
        elif cls in PICKUP_CLASSES:
            counters[cls] += 1
            nid = f"pickup:{cls}:{counters[cls]}"
            _add_node(nid, orig, "pickup", cls)
            pickup_ids.append(nid)
        elif cls == "target_location":
            counters[cls] += 1
            msg = ent.properties.get("message", f"loc_{counters[cls]}")
            nid = f"hub:{counters[cls]}"
            _add_node(nid, orig, "hub", msg)

    # 2. Bidirectional staircases
    stair_edges: list[dict[str, Any]] = []
    for st in doc.stairs:
        mx = 0.5 * (st.x0 + st.x1)
        my = 0.5 * (st.y0 + st.y1)
        if st.direction == "+y":
            lo_p, hi_p = (mx, st.y0, st.z0), (mx, st.y1, st.z1)
        elif st.direction == "-y":
            lo_p, hi_p = (mx, st.y1, st.z0), (mx, st.y0, st.z1)
        elif st.direction == "+x":
            lo_p, hi_p = (st.x0, my, st.z0), (st.x1, my, st.z1)
        else:
            lo_p, hi_p = (st.x1, my, st.z0), (st.x0, my, st.z1)
        n_lo = f"stair:{st.name}:lo"
        n_hi = f"stair:{st.name}:hi"
        _add_node(n_lo, lo_p, "stair", st.name)
        _add_node(n_hi, hi_p, "stair", st.name)
        cost = round(v_len(v_sub(hi_p, lo_p)) / WALK_SPEED_UPS, 3)
        adj[n_lo].append((n_hi, cost, f"stair:{st.name}"))
        adj[n_hi].append((n_lo, cost, f"stair:{st.name}"))
        stair_edges.append({
            "name": st.name,
            "tier_lo": _classify_tier(lo_p[2]),
            "tier_hi": _classify_tier(hi_p[2]),
            "walk_sec": cost,
        })

    # 3. Directed physics-verified jump pads
    jpad_edges: list[dict[str, Any]] = []
    for pad in doc.jump_pads:
        rep = simulate_jumppad(pad, solid_brushes)
        land = rep.landing_pos or pad.target_pos
        flight_t = round(rep.landing_time if rep.landing_time is not None else rep.apex_time * 1.4, 3)
        n_src = f"jpad:{pad.name}:src"
        n_dst = f"jpad:{pad.name}:dst"
        _add_node(n_src, pad.pad_center, "jumppad", pad.name)
        _add_node(n_dst, land, "jumppad", pad.name)
        adj[n_src].append((n_dst, max(0.2, flight_t), f"jpad:{pad.name}"))
        jpad_edges.append({
            "name": pad.name,
            "tier_from": pad.tier_from,
            "tier_to": pad.tier_to,
            "flight_sec": flight_t,
            "clean_arc": len(rep.collisions) == 0 and rep.landing_pos is not None,
        })

    # 4. Same-tier horizontal traversal & downward drop edges
    node_ids = sorted(nodes.keys())
    drop_count = 0
    for i in range(len(node_ids)):
        u = node_ids[i]
        nu = nodes[u]
        for j in range(i + 1, len(node_ids)):
            v = node_ids[j]
            nv = nodes[v]
            horiz = math.hypot(nu["pos"][0] - nv["pos"][0], nu["pos"][1] - nv["pos"][1])
            dz = nv["pos"][2] - nu["pos"][2]
            if nu["tier"] == nv["tier"] and abs(dz) <= 72.0:
                walk_t = round(max(0.05, horiz / WALK_SPEED_UPS), 3)
                adj[u].append((v, walk_t, f"walk:T{nu['tier']}"))
                adj[v].append((u, walk_t, f"walk:T{nu['tier']}"))
            elif horiz <= 576.0:
                if dz < -96.0:
                    drop_t = round(max(0.15, horiz / WALK_SPEED_UPS + math.sqrt(2.0 * abs(dz) / 800.0)), 3)
                    adj[u].append((v, drop_t, f"drop:T{nu['tier']}->T{nv['tier']}"))
                    drop_count += 1
                elif dz > 96.0:
                    drop_t = round(max(0.15, horiz / WALK_SPEED_UPS + math.sqrt(2.0 * abs(dz) / 800.0)), 3)
                    adj[v].append((u, drop_t, f"drop:T{nv['tier']}->T{nu['tier']}"))
                    drop_count += 1

    # 5. Strongly Connected Components & all-pairs reachability / centrality on spawns & pickups
    sccs = _tarjan_scc(node_ids, adj)
    strongly_connected = len(sccs) == 1 and len(node_ids) > 0
    dead_ends = [nid for nid in node_ids if len(adj.get(nid, ())) == 0]

    key_nodes = spawn_ids + pickup_ids
    max_shortest_sec = 0.0
    unreachable_key_pairs = 0
    edge_usage: Counter[str] = Counter()
    tier_reach: dict[str, set[int]] = {"tier_0": set(), "tier_1": set(), "tier_2": set()}

    for src in key_nodes:
        dists, prev = _dijkstra(adj, src)
        src_tier_key = f"tier_{nodes[src]['tier']}"
        for dst in key_nodes:
            if src == dst:
                continue
            if dst not in dists:
                unreachable_key_pairs += 1
                continue
            tier_reach[src_tier_key].add(nodes[dst]["tier"])
            if dists[dst] > max_shortest_sec:
                max_shortest_sec = dists[dst]
            # Trace non-walk vertical connectors on shortest path for choke-point centrality
            cur = dst
            seen_p: set[str] = set()
            while cur in prev and cur not in seen_p:
                seen_p.add(cur)
                parent, lbl = prev[cur]
                if not lbl.startswith("walk:"):
                    edge_usage[lbl] += 1
                cur = parent

    tier_counts = Counter(n["tier"] for n in nodes.values())
    top_connectors = [
        {"connector": name, "shortest_path_uses": cnt}
        for name, cnt in edge_usage.most_common(10)
    ]

    # Symmetry check on CA spawns
    sym_errs = [
        min(v_len(v_sub((-r[0], -r[1], r[2]), b)) for b in blue_origins)
        for r in red_origins
    ] if (red_origins and blue_origins) else []

    # Optional AAS log cross-check
    aas_routes: dict[str, Any] = {"available": False}
    if cfg is not None:
        aas_log = cfg.build_dir / "logs" / "aas.log"
        if aas_log.is_file():
            atxt = aas_log.read_text(encoding="utf-8", errors="ignore")
            aas_routes["available"] = True
            for k, pat in (
                ("walk", r"^\s*(\d+)\s+walk\s*$"),
                ("jump_pad", r"^\s*(\d+)\s+jump pad\s*$"),
                ("rocket_jump", r"^\s*(\d+)\s+rocket jump\s*$"),
            ):
                m = re.search(pat, atxt, re.M)
                if m:
                    aas_routes[k] = int(m.group(1))

    return {
        "schema_version": 1,
        "tool": "slagkiln",
        "version": __version__,
        "map_name": MAP_NAME,
        "map_longname": MAP_LONGNAME,
        "graph": {
            "total_nodes": len(node_ids),
            "total_edges": sum(len(v) for v in adj.values()),
            "spawn_nodes": len(spawn_ids),
            "pickup_nodes": len(pickup_ids),
            "nodes_by_tier": {f"tier_{t}": tier_counts.get(t, 0) for t in (0, 1, 2)},
            "drop_edges": drop_count,
        },
        "reachability": {
            "strongly_connected": strongly_connected,
            "scc_count": len(sccs),
            "dead_end_nodes": dead_ends,
            "unreachable_key_pairs": unreachable_key_pairs,
            "graph_diameter_sec": round(max_shortest_sec, 2),
            "tier_reachability": {k: sorted(v) for k, v in tier_reach.items()},
            "all_tiers_mutually_reachable": all(v == {0, 1, 2} for v in tier_reach.values()),
        },
        "symmetry": {
            "red_spawns": len(red_origins),
            "blue_spawns": len(blue_origins),
            "max_180_symmetry_error_u": round(max(sym_errs), 3) if sym_errs else 0.0,
            "is_180_symmetric": bool(sym_errs) and max(sym_errs) <= 1.0 and len(red_origins) == len(blue_origins),
        },
        "vertical_connectors": {
            "stairs": stair_edges,
            "jump_pads": jpad_edges,
            "top_bottlenecks": top_connectors,
        },
        "aas_routes": aas_routes,
    }


def format_analysis_report(report: dict[str, Any]) -> str:
    """Format a human-readable connectivity & reachability graph report for Slag Kiln."""
    g = report["graph"]
    r = report["reachability"]
    s = report["symmetry"]
    vc = report["vertical_connectors"]
    aas = report["aas_routes"]

    lines = [
        f"Slag Kiln v{report['version']} Connectivity & Reachability Graph Analysis",
        f"  Graph         : {g['total_nodes']} nodes ({g['spawn_nodes']} spawns, {g['pickup_nodes']} pickups) | "
        f"{g['total_edges']} directed edges ({g['drop_edges']} drop-downs)",
        f"  Tier Nodes    : T0={g['nodes_by_tier']['tier_0']} | T1={g['nodes_by_tier']['tier_1']} | T2={g['nodes_by_tier']['tier_2']}",
        f"  Reachability  : strongly_connected={r['strongly_connected']} (SCCs={r['scc_count']}) | "
        f"unreachable_pairs={r['unreachable_key_pairs']} | diameter={r['graph_diameter_sec']}s | "
        f"all_tiers_reachable={r['all_tiers_mutually_reachable']}",
        f"  CA Symmetry   : {s['red_spawns']}R / {s['blue_spawns']}B (180-deg symmetric={s['is_180_symmetric']}, "
        f"max err={s['max_180_symmetry_error_u']}u)",
        f"  Connectors    : {len(vc['stairs'])} stairs | {len(vc['jump_pads'])} jump pads",
    ]
    if vc["top_bottlenecks"]:
        top_str = ", ".join(f"{b['connector']}({b['shortest_path_uses']})" for b in vc["top_bottlenecks"][:5])
        lines.append(f"  Hot Routes    : {top_str}")
    if aas.get("available"):
        lines.append(
            f"  AAS Bot Graph : walk={aas.get('walk', 0)} | jump_pad={aas.get('jump_pad', 0)} | rocket_jump={aas.get('rocket_jump', 0)}"
        )
    return "\n".join(lines)
