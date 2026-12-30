"""Comprehensive automated verification suite for Slag Kiln (.map, assets, physics, BSP, AAS, PK3)."""

from __future__ import annotations

import math
import re
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .config import (
    GRAVITY,
    PLAYER_HALF_XY,
    PLAYER_MAXS_Z,
    PLAYER_MINS_Z,
    STEPSIZE,
    ProjectConfig,
)
from .geometry import Brush, JumpPadSpec, MapDocument, Vec3, v_dot, v_len, v_sub
from .palette import CURATED_SHADERLIST, build_custom_shader_text


@dataclass
class CheckResult:
    name: str
    passed: bool
    summary: str
    details: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "passed": self.passed,
            "summary": self.summary,
            "details": list(self.details),
        }


def checks_to_dict(results: list[CheckResult]) -> dict[str, object]:
    passed_n = sum(1 for r in results if r.passed)
    return {
        "passed": all(r.passed for r in results),
        "total": len(results),
        "passed_count": passed_n,
        "failed_count": len(results) - passed_n,
        "checks": [r.to_dict() for r in results],
    }


@dataclass
class TrajectoryReport:
    pad: JumpPadSpec
    launch_velocity: Vec3
    apex_time: float
    apex_pos: Vec3
    landing_pos: Vec3 | None
    landing_time: float | None
    samples: list[Vec3]
    collisions: list[str]
    min_ceiling_clearance: float


def simulate_jumppad(
    pad: JumpPadSpec,
    solid_brushes: list[Brush],
    *,
    dt: float = 0.015,
    max_time: float = 2.5,
    entry_dx: float = 0.0,
    entry_dy: float = 0.0,
    start_z: float | None = None,
    horiz_mult: float = 1.0,
) -> TrajectoryReport:
    """Simulate exact Quake III / Quake Live trigger_push -> target_position ballistic arc.

    Matches g_trigger.c AimAtTarget():
      origin = 0.5 * (trigger_min + trigger_max)
      height = target.z - origin.z
      time   = sqrt(height / (0.5 * g))
      vz     = time * g
      vxy    = (target.xy - origin.xy) / time

    Optional `entry_dx`, `entry_dy`, `start_z`, and `horiz_mult` stress-test off-center
    pad touches, jump-entries onto the pad, and strafe-in/bot momentum.
    """
    origin = (
        0.5 * (pad.trigger_min[0] + pad.trigger_max[0]),
        0.5 * (pad.trigger_min[1] + pad.trigger_max[1]),
        0.5 * (pad.trigger_min[2] + pad.trigger_max[2]),
    )
    height = pad.target_pos[2] - origin[2]
    if height <= 0:
        return TrajectoryReport(
            pad=pad,
            launch_velocity=(0.0, 0.0, 0.0),
            apex_time=0.0,
            apex_pos=origin,
            landing_pos=None,
            landing_time=None,
            samples=[origin],
            collisions=[f"target.z ({pad.target_pos[2]}) <= trigger center z ({origin[2]})"],
            min_ceiling_clearance=0.0,
        )

    apex_time = math.sqrt(height / (0.5 * GRAVITY))
    vz = apex_time * GRAVITY
    vx = horiz_mult * (pad.target_pos[0] - origin[0]) / apex_time
    vy = horiz_mult * (pad.target_pos[1] - origin[1]) / apex_time

    sx = origin[0] + entry_dx
    sy = origin[1] + entry_dy
    sz = origin[2] if start_z is None else start_z

    # Ignore the pad plinth/collar itself during initial launch lift-off
    pad_prefix = f"{pad.name}_"

    samples: list[Vec3] = []
    collisions: list[str] = []
    landing_pos: Vec3 | None = None
    landing_time: float | None = None
    min_ceiling = 9999.0

    t = 0.0
    while t <= max_time:
        x = sx + vx * t
        y = sy + vy * t
        z = sz + vz * t - 0.5 * GRAVITY * t * t
        samples.append((x, y, z))

        # Player AABB centered horizontally at (x, y) with feet at z + PLAYER_MINS_Z and head at z + PLAYER_MAXS_Z
        bmin = (x - PLAYER_HALF_XY, y - PLAYER_HALF_XY, z + PLAYER_MINS_Z)
        bmax = (x + PLAYER_HALF_XY, y + PLAYER_HALF_XY, z + PLAYER_MAXS_Z)

        # Measure ceiling clearance above head across the full 30x30 player footprint
        for b in solid_brushes:
            if b.role == "weapclip":
                continue
            if (
                b.bounds_max[0] > bmin[0]
                and b.bounds_min[0] < bmax[0]
                and b.bounds_max[1] > bmin[1]
                and b.bounds_min[1] < bmax[1]
                and b.bounds_min[2] >= bmax[2] - 1.0
            ):
                min_ceiling = min(min_ceiling, b.bounds_min[2] - bmax[2])

        # Check collisions after leaving trigger pad surface (t >= 0.05s)
        if t >= 0.05:
            vz_now = vz - GRAVITY * t
            for b in solid_brushes:
                if b.tag.startswith(pad_prefix):
                    continue
                if b.intersects_aabb(bmin, bmax, eps=0.5):
                    # If descending and feet are near the top face of a walkable deck/floor, that's a landing!
                    if (
                        vz_now < 0
                        and b.role in ("deck", "floor", "stair", "weapclip")
                        and abs(bmin[2] - b.bounds_max[2]) <= 14.0
                    ):
                        landing_pos = (x, y, b.bounds_max[2])
                        landing_time = t
                        break
                    else:
                        collisions.append(
                            f"t={t:.3f}s pos=({x:.1f},{y:.1f},{z:.1f}) feet={bmin[2]:.1f} head={bmax[2]:.1f} hit brush '{b.tag}' ({b.role} z={b.bounds_min[2]}..{b.bounds_max[2]})"
                        )
            if landing_pos is not None or collisions:
                break
        t += dt

    return TrajectoryReport(
        pad=pad,
        launch_velocity=(vx, vy, vz),
        apex_time=apex_time,
        apex_pos=(sx + vx * apex_time, sy + vy * apex_time, sz + height),
        landing_pos=landing_pos,
        landing_time=landing_time,
        samples=samples,
        collisions=collisions,
        min_ceiling_clearance=min_ceiling if min_ceiling < 9000 else 0.0,
    )


def _segment_intersects_aabb(a: Vec3, b: Vec3, bmin: Vec3, bmax: Vec3) -> bool:
    """Slab test for line segment a->b vs AABB."""
    tmin, tmax = 0.0, 1.0
    d = v_sub(b, a)
    for i in range(3):
        if abs(d[i]) < 1e-9:
            if a[i] < bmin[i] or a[i] > bmax[i]:
                return False
        else:
            inv = 1.0 / d[i]
            t1 = (bmin[i] - a[i]) * inv
            t2 = (bmax[i] - a[i]) * inv
            if t1 > t2:
                t1, t2 = t2, t1
            tmin = max(tmin, t1)
            tmax = min(tmax, t2)
            if tmin > tmax:
                return False
    return True


_INVISIBLE_LOS_TEXTURES = frozenset(
    {
        "common/caulk",
        "common/clip",
        "common/weapclip",
        "common/full_metalclip",
        "common/nodraw",
        "common/nodrawnonsolid",
        "common/trigger",
    }
)


def _segment_intersects_brush(
    a: Vec3,
    b: Vec3,
    br: Brush,
    *,
    min_penetration: float = 0.5,
) -> bool:
    """Exact Cyrus-Beck ray-segment intersection against a convex brush's half-spaces.

    Requires at least `min_penetration` units of interior traversal so razor-thin grazing
    touches do not falsely count as solid occlusion, while thin slabs (e.g. 16u decks)
    and short segments strictly buried inside solid geometry are never missed.
    """
    if not _segment_intersects_aabb(a, b, br.bounds_min, br.bounds_max):
        return False
    d = v_sub(b, a)
    seg_len = v_len(d)
    if seg_len < 1e-9:
        return br.contains_point(a, eps=-0.25)
    t_enter, t_exit = 0.0, 1.0
    for face in br.faces:
        n = face.normal()
        da = v_dot(n, v_sub(a, face.p0))
        denom = v_dot(n, d)
        if abs(denom) < 1e-9:
            if da >= 0.0:
                return False
        else:
            t = -da / denom
            if denom < 0.0:
                t_enter = max(t_enter, t)
            else:
                t_exit = min(t_exit, t)
            if t_enter > t_exit:
                return False
    if (t_exit - t_enter) * seg_len > min_penetration:
        return True
    if t_enter == 0.0 and t_exit == 1.0:
        mid = (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]), 0.5 * (a[2] + b[2]))
        return br.contains_point(mid, eps=-1e-4)
    return False


def has_clear_los(a: Vec3, b: Vec3, solid_brushes: list[Brush]) -> bool:
    """Exact 3D line-of-sight check between two points against opaque visible brushes."""
    for br in solid_brushes:
        if br.role in ("weapclip", "grate", "trigger", "slag"):
            continue
        if all(f.texture in _INVISIBLE_LOS_TEXTURES for f in br.faces):
            continue
        if _segment_intersects_brush(a, b, br):
            return False
    return True


def _parse_shader_blocks(txt: str) -> dict[str, str]:
    lines = []
    for ln in txt.splitlines():
        idx = ln.find("//")
        lines.append(ln[:idx] if idx != -1 else ln)
    clean = "\n".join(lines)
    out: dict[str, str] = {}
    i = 0
    n = len(clean)
    while i < n:
        m = re.search(r"(\S+)\s*\{", clean[i:])
        if not m:
            break
        name = m.group(1).lower()
        start = i + m.end()
        depth = 1
        j = start
        while j < n and depth > 0:
            if clean[j] == "{":
                depth += 1
            elif clean[j] == "}":
                depth -= 1
            j += 1
        out[name] = clean[start : j - 1]
        i = j
    return out


def _extract_shader_image_refs(body: str, *, include_editorimage: bool = False) -> list[str]:
    """Strictly parse runtime/compiler image references in a Q3 shader block.

    Note: `qer_editorimage` is an editor-only preview directive stripped from stock
    pak00.pk3 shaders (e.g., common/weapclip.tga, metal_darktone_ed.tga), so we
    enforce it on our custom slagkiln.shader while checking runtime stages (`map`,
    `clampmap`, `animmap`, `skyparms`, `q3map_lightimage`) on all shaders.
    """
    refs: list[str] = []
    allowed_single = {"map", "clampmap", "q3map_lightimage"}
    if include_editorimage:
        allowed_single.add("qer_editorimage")
    for raw in body.splitlines():
        ln = raw.strip()
        if not ln:
            continue
        tokens = ln.split()
        cmd = tokens[0].lower()
        if cmd in allowed_single and len(tokens) >= 2:
            ref = tokens[1]
            if not ref.startswith("$") and ref.lower() not in ("*white", "white", "none"):
                refs.append(ref)
        elif cmd == "animmap" and len(tokens) >= 3:
            refs.extend(tokens[2:])
        elif cmd == "skyparms" and len(tokens) >= 2 and tokens[1] != "-":
            pref = tokens[1]
            for side in ("ft", "bk", "lf", "rt", "up", "dn"):
                refs.append(f"{pref}_{side}")
    return refs


def validate_map_document(doc: MapDocument, cfg: ProjectConfig) -> list[CheckResult]:
    """Run geometry, winding, clipping, jump-pad physics, spawn, and asset checks on MapDocument."""
    results: list[CheckResult] = []
    solid_brushes = doc.solid_player_brushes()

    # 1. Map Name Collision Check (pak00.pk3 + Workshop .pk3s)
    collisions: list[str] = []
    total_checked = 0
    if cfg.pak00_path.is_file():
        try:
            with zipfile.ZipFile(cfg.pak00_path, "r") as zf:
                for n in zf.namelist():
                    low = n.lower()
                    if low.startswith("maps/") and low.endswith(".bsp"):
                        total_checked += 1
                        if Path(low).stem == cfg.map_name.lower():
                            collisions.append(f"pak00.pk3:{n}")
        except (zipfile.BadZipFile, OSError) as exc:
            collisions.append(f"Corrupt pak00.pk3 ({cfg.pak00_path}): {exc}")
    if cfg.workshop_dir and cfg.workshop_dir.is_dir():
        for pk3 in sorted(cfg.workshop_dir.rglob("*.pk3")):
            try:
                with zipfile.ZipFile(pk3, "r") as zf:
                    for n in zf.namelist():
                        low = n.lower()
                        if low.startswith("maps/") and low.endswith(".bsp"):
                            total_checked += 1
                            if Path(low).stem == cfg.map_name.lower():
                                collisions.append(f"{pk3.name}:{n}")
            except zipfile.BadZipFile:
                pass
    results.append(
        CheckResult(
            name="map_name_collision",
            passed=len(collisions) == 0,
            summary=f"Checked '{cfg.map_name}' against {total_checked} stock + Workshop maps ({len(collisions)} collisions)",
            details=collisions,
        )
    )

    # 2. Brush Winding, Convexity & Bounds Check
    winding_errs: list[str] = []
    all_brushes = list(doc.all_brushes())
    for b in all_brushes:
        winding_errs.extend(b.validate_winding())
    results.append(
        CheckResult(
            name="brush_winding_and_bounds",
            passed=len(winding_errs) == 0,
            summary=f"Validated {len(all_brushes)} brushes ({len(winding_errs)} winding/bounds errors)",
            details=winding_errs[:20],
        )
    )

    # 3. Staircase Splash-Clip & Metrics Audit
    stair_errs: list[str] = []
    weapclip_brushes = [b for b in doc.worldspawn.brushes if b.role == "weapclip"]
    valid_clip_textures = {"common/weapclip", "common/full_metalclip"}
    for st in doc.stairs:
        dz = (st.z1 - st.z0) / st.steps
        if dz > STEPSIZE + 1e-6:
            stair_errs.append(f"{st.name}: step rise {dz:.1f}u > STEPSIZE ({STEPSIZE}u)")
        span = (st.y1 - st.y0) if st.direction in ("+y", "-y") else (st.x1 - st.x0)
        width = (st.x1 - st.x0) if st.direction in ("+y", "-y") else (st.y1 - st.y0)
        if width < 128.0:
            stair_errs.append(f"{st.name}: width {width:.1f}u < 128u")
        slope_deg = math.degrees(math.atan2(st.z1 - st.z0, span))
        if slope_deg > 40.0:
            stair_errs.append(f"{st.name}: slope {slope_deg:.1f}° > 40°")
        matching_clip = [b for b in weapclip_brushes if b.tag == f"{st.name}_weapclip_ramp"]
        if not matching_clip:
            stair_errs.append(f"{st.name}: missing weapon-clip continuous ramp brush")
        else:
            clip_b = matching_clip[0]
            if not all(f.texture in valid_clip_textures for f in clip_b.faces):
                stair_errs.append(f"{st.name}: ramp clip not textured with weapclip/full_metalclip")
            # Verify EVERY step nose lies inside/on the clip ramp!
            dr = span / st.steps
            for i in range(st.steps):
                nz = st.z0 + (i + 1) * dz
                if st.direction == "+y":
                    nose = (0.5 * (st.x0 + st.x1), st.y0 + i * dr, nz)
                elif st.direction == "-y":
                    nose = (0.5 * (st.x0 + st.x1), st.y1 - i * dr, nz)
                elif st.direction == "+x":
                    nose = (st.x0 + i * dr, 0.5 * (st.y0 + st.y1), nz)
                else:
                    nose = (st.x1 - i * dr, 0.5 * (st.y0 + st.y1), nz)
                if not clip_b.contains_point(nose, eps=0.5):
                    stair_errs.append(f"{st.name}: step {i} nose {nose} protrudes outside weapon-clip ramp!")
            # For open-underneath stairs, verify clip ramp does NOT form a solid invisible wall in air below elevated steps!
            if st.open_underneath and st.steps >= 4:
                i_high = st.steps - 2
                mid_z = st.z0 + 0.5 * (i_high * dz)
                if st.direction == "+y":
                    under_pt = (0.5 * (st.x0 + st.x1), st.y0 + (i_high + 0.5) * dr, mid_z)
                elif st.direction == "-y":
                    under_pt = (0.5 * (st.x0 + st.x1), st.y1 - (i_high + 0.5) * dr, mid_z)
                elif st.direction == "+x":
                    under_pt = (st.x0 + (i_high + 0.5) * dr, 0.5 * (st.y0 + st.y1), mid_z)
                else:
                    under_pt = (st.x1 - (i_high + 0.5) * dr, 0.5 * (st.y0 + st.y1), mid_z)
                if clip_b.contains_point(under_pt, eps=0.5):
                    stair_errs.append(
                        f"{st.name}: open_underneath clip ramp blocks open air below step {i_high} at {under_pt}!"
                    )
    results.append(
        CheckResult(
            name="staircase_weapclip_audit",
            passed=len(stair_errs) == 0 and len(doc.stairs) >= 4,
            summary=f"Audited {len(doc.stairs)} smooth-clipped staircases ({len(stair_errs)} issues)",
            details=stair_errs,
        )
    )

    # 4. Pier & Grate Splash-Clip Audit
    clip_errs: list[str] = []
    for cx, cy, half_s, _ in doc.pier_centers:
        # Must have a weapclip sleeve enclosing (cx, cy) with bounds >= half_s
        covered = any(
            b.bounds_min[0] <= cx - half_s + 0.5
            and b.bounds_max[0] >= cx + half_s - 0.5
            and b.bounds_min[1] <= cy - half_s + 0.5
            and b.bounds_max[1] >= cy + half_s - 0.5
            for b in weapclip_brushes
        )
        if not covered:
            clip_errs.append(f"Pier at ({cx},{cy}) lacks enclosing common/weapclip sleeve")
    for side in ("west", "east"):
        if not any(b.tag == f"slag_grate_weapclip_{side}" for b in weapclip_brushes):
            clip_errs.append(f"Missing flush common/weapclip over {side} slag grate")
    results.append(
        CheckResult(
            name="pier_and_grate_splash_clip",
            passed=len(clip_errs) == 0,
            summary=f"Audited {len(doc.pier_centers)} piers + 2 slag grates for splash-safe weapclip ({len(clip_errs)} issues)",
            details=clip_errs,
        )
    )

    # 5. Jump Pad Ballistic Trajectory Physics Simulation (center + 18 edge/corner/jump entries per pad)
    jpad_errs: list[str] = []
    jpad_notes: list[str] = []
    for pad in doc.jump_pads:
        rep = simulate_jumppad(pad, solid_brushes)
        v_horiz = math.hypot(rep.launch_velocity[0], rep.launch_velocity[1])
        if rep.collisions:
            jpad_errs.extend(f"{pad.name} (center): {c}" for c in rep.collisions)
        if rep.landing_pos is None:
            jpad_errs.append(f"{pad.name}: failed to land on any walkable deck within 2.5s")
        elif abs(rep.landing_pos[2] - pad.expected_landing_z) > 2.0:
            jpad_errs.append(
                f"{pad.name}: landed at z={rep.landing_pos[2]:.1f} instead of expected z={pad.expected_landing_z:.1f}"
            )
        # Stress-test all 18 edge/corner standing (+24u) & jump (+56u) entries
        edge_fails = 0
        for dx in (-48.0, 0.0, 48.0):
            for dy in (-48.0, 0.0, 48.0):
                for dz_entry in (24.0, 56.0):
                    srep = simulate_jumppad(
                        pad,
                        solid_brushes,
                        dt=0.01,
                        entry_dx=dx,
                        entry_dy=dy,
                        start_z=pad.pad_center[2] + dz_entry,
                    )
                    if srep.collisions or srep.landing_pos is None or abs(srep.landing_pos[2] - pad.expected_landing_z) > 2.0:
                        edge_fails += 1
                        if edge_fails <= 3:
                            reason = srep.collisions[0] if srep.collisions else f"bad land={srep.landing_pos}"
                            jpad_errs.append(f"{pad.name} entry ({dx:+.0f},{dy:+.0f},+{dz_entry:.0f}): {reason}")
        if not rep.collisions and rep.landing_pos is not None and edge_fails == 0:
            jpad_notes.append(
                f"{pad.name}: v_h={v_horiz:.0f} v_z={rep.launch_velocity[2]:.0f} apex_t={rep.apex_time:.2f}s "
                f"land=({rep.landing_pos[0]:.0f},{rep.landing_pos[1]:.0f},{rep.landing_pos[2]:.0f}) "
                f"min_ceil_clr={rep.min_ceiling_clearance:.0f}u (18/18 edge+jump entries OK)"
            )
    results.append(
        CheckResult(
            name="jumppad_ballistic_physics",
            passed=len(jpad_errs) == 0 and len(doc.jump_pads) == 4,
            summary=f"Simulated {len(doc.jump_pads)} jump pads (72 edge/jump stress cases, {len(jpad_errs)} faults)",
            details=jpad_errs if jpad_errs else jpad_notes,
        )
    )

    # 6. Spawn Clearance, Full-Footprint Floor Support, Headroom & LOS Sanity
    spawn_classes = {"info_player_deathmatch", "team_CTF_redplayer", "team_CTF_blueplayer"}
    spawns = [e for e in doc.entities if e.classname in spawn_classes]
    spawn_errs: list[str] = []
    dm_origins: list[Vec3] = []
    red_origins: list[Vec3] = []
    blue_origins: list[Vec3] = []
    for idx, sp in enumerate(spawns):
        orig = sp.origin_vec()
        if orig is None:
            spawn_errs.append(f"Spawn #{idx} ({sp.classname}) missing valid origin")
            continue
        if sp.classname == "info_player_deathmatch":
            dm_origins.append(orig)
        elif sp.classname == "team_CTF_redplayer":
            red_origins.append(orig)
        elif sp.classname == "team_CTF_blueplayer":
            blue_origins.append(orig)
        bmin = (orig[0] - PLAYER_HALF_XY, orig[1] - PLAYER_HALF_XY, orig[2] + PLAYER_MINS_Z)
        bmax = (orig[0] + PLAYER_HALF_XY, orig[1] + PLAYER_HALF_XY, orig[2] + PLAYER_MAXS_Z)
        # Must not intersect any solid brush
        for b in solid_brushes:
            if b.intersects_aabb(bmin, bmax, eps=0.25):
                spawn_errs.append(f"{sp.classname} at {orig} intersects solid brush '{b.tag}'")
        # All 4 corners of the 30x30 player footprint must have solid walkable support within 16u below feet
        feet_z = orig[2] + PLAYER_MINS_Z
        for cx, cy in (
            (bmin[0], bmin[1]),
            (bmax[0], bmin[1]),
            (bmin[0], bmax[1]),
            (bmax[0], bmax[1]),
        ):
            supported = any(
                b.role in ("floor", "deck")
                and b.bounds_min[0] <= cx <= b.bounds_max[0]
                and b.bounds_min[1] <= cy <= b.bounds_max[1]
                and -1.0 <= feet_z - b.bounds_max[2] <= 16.0
                for b in solid_brushes
            )
            if not supported:
                spawn_errs.append(
                    f"{sp.classname} at {orig} corner ({cx:.0f},{cy:.0f}) lacks solid floor/deck support (feet_z={feet_z})"
                )
                break
        # Headroom >= 72u above head across full 30x30 player footprint
        min_headroom = 9999.0
        for b in solid_brushes:
            if b.role == "weapclip":
                continue
            if (
                b.bounds_max[0] > bmin[0]
                and b.bounds_min[0] < bmax[0]
                and b.bounds_max[1] > bmin[1]
                and b.bounds_min[1] < bmax[1]
                and b.bounds_min[2] >= bmax[2] - 0.5
            ):
                min_headroom = min(min_headroom, b.bounds_min[2] - bmax[2])
        if min_headroom < 72.0:
            spawn_errs.append(f"{sp.classname} at {orig} low headroom above head: {min_headroom:.1f}u < 72u")

    # Pairwise DM spawn spacing check + close face-to-face LOS warning check
    min_pair_dist = 9999.0
    los_close_pairs: list[str] = []
    for i in range(len(dm_origins)):
        for j in range(i + 1, len(dm_origins)):
            d = v_len(v_sub(dm_origins[i], dm_origins[j]))
            min_pair_dist = min(min_pair_dist, d)
            if d < 224.0:
                spawn_errs.append(f"DM spawns {dm_origins[i]} and {dm_origins[j]} too close ({d:.0f}u < 224u)")
            elif d < 512.0:
                eye_a = (dm_origins[i][0], dm_origins[i][1], dm_origins[i][2] + 26.0)
                eye_b = (dm_origins[j][0], dm_origins[j][1], dm_origins[j][2] + 26.0)
                if has_clear_los(eye_a, eye_b, solid_brushes):
                    los_close_pairs.append(f"Close LOS ({d:.0f}u): {dm_origins[i]} <-> {dm_origins[j]}")
    # Intra-team spacing check (>= 160u so CA teams don't spawn telefragging/stacked)
    for tname, grp in (("Red", red_origins), ("Blue", blue_origins)):
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                d = v_len(v_sub(grp[i], grp[j]))
                if d < 160.0:
                    spawn_errs.append(f"{tname} team spawns {grp[i]} and {grp[j]} too close ({d:.0f}u < 160u)")
    results.append(
        CheckResult(
            name="spawn_clearance_and_los",
            passed=len(spawn_errs) == 0 and len(los_close_pairs) == 0,
            summary=(
                f"Checked {len(spawns)} spawns ({len(dm_origins)} DM, {len(red_origins)}R/{len(blue_origins)}B, "
                f"min DM spacing={min_pair_dist:.0f}u, close LOS={len(los_close_pairs)}, errs={len(spawn_errs)})"
            ),
            details=spawn_errs + los_close_pairs,
        )
    )

    # 6b. Cross-Team Clan Arena Spawn Line-of-Sight Audit
    #     Checks all Red-vs-Blue pairs at spawn origin eye (+26u), resting-on-floor eye (+18u),
    #     and across full 30x30x56 standing player hitboxes against all opaque brushes (incl. brush entities).
    ca_los_errs: list[str] = []
    if len(red_origins) < 8 or len(blue_origins) < 8:
        ca_los_errs.append(
            f"Insufficient CA team spawns: found {len(red_origins)} Red and {len(blue_origins)} Blue (need >= 8 each)"
        )
    los_brushes = [
        b
        for b in doc.all_brushes()
        if b.role not in ("weapclip", "grate", "trigger", "slag")
        and not all(f.texture in _INVISIBLE_LOS_TEXTURES for f in b.faces)
    ]
    total_ca_pairs = len(red_origins) * len(blue_origins)
    open_ca_pairs: list[str] = []
    eye_corners = [
        (dx, dy, dz)
        for dx in (-PLAYER_HALF_XY, PLAYER_HALF_XY)
        for dy in (-PLAYER_HALF_XY, PLAYER_HALF_XY)
        for dz in (18.0, 26.0)
    ]
    body_corners = [
        (dx, dy, dz)
        for dx in (-PLAYER_HALF_XY, PLAYER_HALF_XY)
        for dy in (-PLAYER_HALF_XY, PLAYER_HALF_XY)
        for dz in (-30.0, -16.0, 0.0, 18.0, 26.0)
    ]
    for r_orig in red_origins:
        for b_orig in blue_origins:
            dist = v_len(v_sub(r_orig, b_orig))
            eye_r_origin = (r_orig[0], r_orig[1], r_orig[2] + 26.0)
            eye_b_origin = (b_orig[0], b_orig[1], b_orig[2] + 26.0)
            eye_r_rest = (r_orig[0], r_orig[1], r_orig[2] + 18.0)
            eye_b_rest = (b_orig[0], b_orig[1], b_orig[2] + 18.0)
            if has_clear_los(eye_r_origin, eye_b_origin, los_brushes):
                open_ca_pairs.append(f"Open CA spawn eye LOS (+26u, {dist:.0f}u): Red {r_orig} <-> Blue {b_orig}")
                continue
            if has_clear_los(eye_r_rest, eye_b_rest, los_brushes):
                open_ca_pairs.append(f"Open CA spawn resting eye LOS (+18u, {dist:.0f}u): Red {r_orig} <-> Blue {b_orig}")
                continue
            hitbox_open = False
            for src_o, dst_o in ((r_orig, b_orig), (b_orig, r_orig)):
                for sdx, sdy, sdz in eye_corners:
                    pt_eye = (src_o[0] + sdx, src_o[1] + sdy, src_o[2] + sdz)
                    for ddx, ddy, ddz in body_corners:
                        pt_body = (dst_o[0] + ddx, dst_o[1] + ddy, dst_o[2] + ddz)
                        if has_clear_los(pt_eye, pt_body, los_brushes):
                            open_ca_pairs.append(
                                f"Open CA spawn hitbox LOS ({dist:.0f}u): Red {r_orig} <-> Blue {b_orig}"
                            )
                            hitbox_open = True
                            break
                    if hitbox_open:
                        break
                if hitbox_open:
                    break
    results.append(
        CheckResult(
            name="ca_spawn_los_audit",
            passed=len(ca_los_errs) == 0 and len(open_ca_pairs) == 0,
            summary=(
                f"Audited {len(red_origins)}x{len(blue_origins)} ({total_ca_pairs}) Red-vs-Blue CA spawn pairs "
                f"for eye-to-eye & full-hitbox LOS ({len(open_ca_pairs)}/{total_ca_pairs} open)"
            ),
            details=ca_los_errs + open_ca_pairs[:20],
        )
    )

    # 7. Point Entity Embedding, Stacked Origin & Intermission LOS Audit
    embed_errs: list[str] = []
    opaque_brushes = [b for b in doc.worldspawn.brushes if b.role not in ("weapclip", "trigger", "grate", "slag")]
    seen_gameplay_origins: dict[tuple[float, float, float], str] = {}
    for ent in doc.entities:
        orig = ent.origin_vec()
        if orig is None:
            continue
        if ent.classname.startswith(("item_", "weapon_", "info_player_", "team_CTF_")):
            key = (round(orig[0], 1), round(orig[1], 1), round(orig[2], 1))
            if key in seen_gameplay_origins:
                embed_errs.append(
                    f"Stacked entity origin {key}: {ent.classname} collides with {seen_gameplay_origins[key]}"
                )
            else:
                seen_gameplay_origins[key] = ent.classname
        for b in opaque_brushes:
            if b.contains_point(orig, eps=0.5):
                embed_errs.append(f"{ent.classname} at {orig} is embedded inside solid brush '{b.tag}'")
                break
    inter_cams = [e for e in doc.entities if e.classname == "info_player_intermission"]
    for cam in inter_cams:
        tname = cam.properties.get("target")
        co = cam.origin_vec()
        if tname and co:
            targets = [e for e in doc.entities if e.properties.get("targetname") == tname]
            if not targets or targets[0].origin_vec() is None:
                embed_errs.append(f"info_player_intermission target '{tname}' not found")
            elif not has_clear_los(co, targets[0].origin_vec(), solid_brushes):
                embed_errs.append(f"info_player_intermission at {co} has obstructed LOS to '{tname}'")
    results.append(
        CheckResult(
            name="entity_embedding_audit",
            passed=len(embed_errs) == 0,
            summary=f"Audited {len(doc.entities)} entities for solid embedding & intermission LOS ({len(embed_errs)} issues)",
            details=embed_errs[:20],
        )
    )

    # 8. Exposed common/caulk Face Audit (detects visible nodraw/HOM slits inside playable volume)
    caulk_errs: list[str] = []
    # Compute interior bounds from structural shell brushes
    shell_xs = [b.bounds_min[0] for b in doc.worldspawn.brushes if b.role == "floor"] + [
        b.bounds_max[0] for b in doc.worldspawn.brushes if b.role == "floor"
    ]
    shell_ys = [b.bounds_min[1] for b in doc.worldspawn.brushes if b.role == "floor"] + [
        b.bounds_max[1] for b in doc.worldspawn.brushes if b.role == "floor"
    ]
    if shell_xs and shell_ys:
        min_x, max_x = min(shell_xs), max(shell_xs)
        min_y, max_y = min(shell_ys), max(shell_ys)
        min_z = min(b.bounds_min[2] for b in doc.worldspawn.brushes if b.role == "floor")
        sky_brushes = [b for b in doc.worldspawn.brushes if b.role == "sky"]
        max_z = min(b.bounds_min[2] for b in sky_brushes) if sky_brushes else 576.0
        for b in doc.worldspawn.brushes:
            if b.role in ("weapclip", "trigger") or b.tag.endswith("_viscore"):
                continue
            verts = b.compute_vertices()
            for fi, face in enumerate(b.faces):
                if face.texture != "common/caulk":
                    continue
                fverts = [v for v in verts if abs(face.signed_distance(v)) < 0.05]
                if len(fverts) < 3:
                    continue
                n = face.normal()
                cx = sum(v[0] for v in fverts) / len(fverts)
                cy = sum(v[1] for v in fverts) / len(fverts)
                cz = sum(v[2] for v in fverts) / len(fverts)
                samples = [(cx, cy, cz)] + [
                    (0.25 * cx + 0.75 * v[0], 0.25 * cy + 0.75 * v[1], 0.25 * cz + 0.75 * v[2])
                    for v in fverts
                ]
                for sx, sy, sz in samples:
                    probe = (sx + 0.5 * n[0], sy + 0.5 * n[1], sz + 0.5 * n[2])
                    if not (min_x < probe[0] < max_x and min_y < probe[1] < max_y and min_z < probe[2] < max_z):
                        continue
                    covered = any(o is not b and o.contains_point(probe, eps=0.05) for o in opaque_brushes)
                    if not covered:
                        caulk_errs.append(f"Brush '{b.tag}' face {fi} exposes common/caulk at {tuple(round(c, 1) for c in probe)}")
                        break
    results.append(
        CheckResult(
            name="exposed_caulk_audit",
            passed=len(caulk_errs) == 0,
            summary=f"Audited all non-clip brushes for exposed common/caulk faces ({len(caulk_errs)} exposed)",
            details=caulk_errs[:20],
        )
    )

    # 9. Texture, Shader (Curated shaderlist!) & Audio Asset Validation against pak00.pk3 + custom slagkiln.shader
    asset_errs: list[str] = []
    used_textures = sorted({f.texture for b in all_brushes for f in b.faces})
    if not cfg.pak00_path.is_file():
        asset_errs.append(f"pak00.pk3 not found at {cfg.pak00_path}")
    else:
        curated_stems = {s.lower() for s in CURATED_SHADERLIST}
        pak_lower: set[str] | None = None
        stock_shaders: dict[str, str] = {}
        try:
            with zipfile.ZipFile(cfg.pak00_path, "r") as zf:
                pak_lower = {n.lower() for n in zf.namelist()}
                # Load ONLY stock shaders listed in CURATED_SHADERLIST (matching q3map2's exact shaderlist.txt!)
                for sname in zf.namelist():
                    low = sname.lower()
                    if low.startswith("scripts/") and low.endswith(".shader") and Path(low).stem in curated_stems:
                        stock_shaders.update(_parse_shader_blocks(zf.read(sname).decode("latin1", errors="replace")))
        except (zipfile.BadZipFile, OSError) as exc:
            asset_errs.append(f"Corrupt pak00.pk3 ({cfg.pak00_path}): {exc}")

        if pak_lower is not None:
            custom_shaders = _parse_shader_blocks(build_custom_shader_text())
            all_shaders = {**stock_shaders, **custom_shaders}

            def image_exists(ref: str) -> bool:
                r = ref.lower().strip()
                base = re.sub(r"\.(tga|jpg|jpeg|png|dds)$", "", r)
                return any((base + ext) in pak_lower for ext in (".tga", ".jpg", ".png", ".jpeg")) or (r in pak_lower)

            def audio_exists(ref: str) -> bool:
                r = ref.lower().replace("\\", "/").strip()
                base = re.sub(r"\.(wav|ogg)$", "", r)
                return any((base + ext) in pak_lower for ext in (".wav", ".ogg")) or (r in pak_lower)

            for tex in used_textures:
                full = f"textures/{tex}".lower()
                if full in all_shaders:
                    is_custom = full in custom_shaders
                    for ref in _extract_shader_image_refs(all_shaders[full], include_editorimage=is_custom):
                        if not image_exists(ref):
                            asset_errs.append(f"Shader '{full}' references missing image '{ref}'")
                elif not image_exists(full):
                    asset_errs.append(f"Texture '{full}' missing from pak00.pk3 and curated/custom shaders")

            # Validate music & target_speaker audio refs
            music = doc.worldspawn.properties.get("music")
            if music and not audio_exists(music):
                asset_errs.append(f"worldspawn music '{music}' missing from pak00.pk3")
            for ent in doc.entities:
                noise = ent.properties.get("noise")
                if noise and not audio_exists(noise):
                    asset_errs.append(f"{ent.classname} noise '{noise}' missing from pak00.pk3")

    results.append(
        CheckResult(
            name="pak00_asset_validation",
            passed=len(asset_errs) == 0,
            summary=f"Validated {len(used_textures)} unique textures/shaders (curated shaderlist) + audio against pak00.pk3 ({len(asset_errs)} missing)",
            details=asset_errs,
        )
    )

    return results


def validate_compiled_artifacts(cfg: ProjectConfig) -> list[CheckResult]:
    """Verify compiled BSP (IBSP v47, 0 leaks, lightmaps/vis), AAS (EAAS v5), levelshots & PK3."""
    results: list[CheckResult] = []

    # 1. Leak file check
    leak_exists = cfg.lin_path.exists()
    results.append(
        CheckResult(
            name="zero_leak_check",
            passed=not leak_exists,
            summary="No .lin leak file present (watertight structural shell)" if not leak_exists else f"LEAK DETECTED: {cfg.lin_path}",
        )
    )

    # 2. IBSP v47 header & lump sanity
    bsp_errs: list[str] = []
    bsp_summary = ""
    if not cfg.bsp_path.is_file():
        bsp_errs.append(f"Missing BSP file: {cfg.bsp_path}")
    else:
        data = cfg.bsp_path.read_bytes()
        if len(data) < 152:
            bsp_errs.append("BSP truncated (< 152 bytes)")
        else:
            magic, ver = struct.unpack_from("<4sI", data, 0)
            if magic != b"IBSP" or ver != 47:
                bsp_errs.append(f"Expected IBSP v47, got {magic!r} v{ver}")
            else:
                # Lumps: 0=entities, 1=shaders, 13=drawsurfaces, 14=lightmaps, 16=visdata
                lumps = [struct.unpack_from("<II", data, 8 + i * 8) for i in range(17)]
                lump_bounds_ok = True
                for lidx, (loff, llen) in enumerate(lumps):
                    if loff + llen > len(data):
                        lump_bounds_ok = False
                        bsp_errs.append(f"BSP lump #{lidx} ({loff}+{llen}) exceeds file size ({len(data)})")
                ent_len = lumps[0][1]
                sh_off, sh_len = lumps[1]
                ds_off, ds_len = lumps[13]
                lm_off, lm_len = lumps[14]
                vis_len = lumps[16][1]
                if ent_len == 0:
                    bsp_errs.append("BSP entities lump is empty")
                if lm_len == 0:
                    bsp_errs.append("BSP lightmaps lump is empty (lighting stage missing?)")
                if vis_len == 0:
                    bsp_errs.append("BSP visdata lump is empty (VIS stage missing?)")
                # Confirm zero visible drawsurfaces reference missing 'noshader'
                if (
                    lump_bounds_ok
                    and sh_len > 0
                    and ds_len > 0
                    and (sh_off + sh_len <= len(data))
                    and (ds_off + ds_len <= len(data))
                ):
                    bsp_shaders = [
                        struct.unpack_from("<64sII", data, sh_off + i * 72)[0].split(b"\x00", 1)[0].decode("latin1")
                        for i in range(sh_len // 72)
                    ]
                    noshader_ds = 0
                    for i in range(ds_len // 104):
                        sh_num = struct.unpack_from("<i", data, ds_off + i * 104)[0]
                        if sh_num < 0 or sh_num >= len(bsp_shaders) or bsp_shaders[sh_num] == "noshader":
                            noshader_ds += 1
                    if noshader_ds > 0:
                        bsp_errs.append(f"BSP contains {noshader_ds} drawsurfaces using missing 'noshader'")
                bsp_summary = (
                    f"IBSP v{ver}, size={len(data):,}B, entities={ent_len:,}B, "
                    f"lightmaps={lm_len // (128 * 128 * 3)} pages ({lm_len:,}B), vis={vis_len:,}B"
                )
                # Analyze actual baked lightmap exposure & color balance for vivid.cfg readability
                if lump_bounds_ok and lm_len > 0 and (lm_off + lm_len <= len(data)):
                    lm_bytes = data[lm_off : lm_off + lm_len]
                    # Count non-zero allocated texels (unallocated atlas padding is 0,0,0)
                    r_sum = g_sum = b_sum = active = blown = 0
                    for idx in range(0, len(lm_bytes) - 2, 3):
                        r, g, b = lm_bytes[idx], lm_bytes[idx + 1], lm_bytes[idx + 2]
                        if r or g or b:
                            active += 1
                            r_sum += r
                            g_sum += g
                            b_sum += b
                            if r >= 250 and g >= 250 and b >= 250:
                                blown += 1
                    if active > 0:
                        mr, mg, mb = r_sum / active, g_sum / active, b_sum / active
                        blown_pct = 100.0 * blown / active
                        lm_errs: list[str] = []
                        if (mr + mg + mb) / 3.0 < 20.0:
                            lm_errs.append(f"Baked lightmaps too dark: mean RGB=({mr:.1f},{mg:.1f},{mb:.1f})")
                        if blown_pct > 10.0:
                            lm_errs.append(f"Too many white-clipped lightmap texels ({blown_pct:.1f}% > 10%)")
                        if mg > max(mr, mb) + 8.0:
                            lm_errs.append(f"Unintended green cast in lightmaps: mean RGB=({mr:.1f},{mg:.1f},{mb:.1f})")
                        results.append(
                            CheckResult(
                                name="lightmap_exposure_audit",
                                passed=len(lm_errs) == 0,
                                summary=(
                                    f"Baked lightmaps ({active:,} active texels): mean RGB=({mr:.1f},{mg:.1f},{mb:.1f}), "
                                    f"white-clipped={blown_pct:.2f}% (vivid.cfg contrast OK)"
                                ),
                                details=lm_errs,
                            )
                        )
    results.append(
        CheckResult(
            name="bsp_ibsp_v47_header",
            passed=len(bsp_errs) == 0,
            summary=bsp_summary or "BSP check failed",
            details=bsp_errs,
        )
    )

    # 3. EAAS v5 header & size check
    aas_errs: list[str] = []
    aas_summary = ""
    if not cfg.aas_path.is_file():
        aas_errs.append(f"Missing AAS file: {cfg.aas_path}")
    else:
        adata = cfg.aas_path.read_bytes()
        if len(adata) < 16:
            aas_errs.append("AAS truncated")
        else:
            amagic, aver = struct.unpack_from("<4sI", adata, 0)
            if amagic != b"EAAS" or aver != 5:
                aas_errs.append(f"Expected EAAS v5, got {amagic!r} v{aver}")
            if len(adata) < 4096:
                aas_errs.append(f"AAS suspiciously tiny ({len(adata)} bytes)")
            aas_summary = f"EAAS v{aver}, size={len(adata):,}B"
    results.append(
        CheckResult(
            name="aas_eaas_v5_header",
            passed=len(aas_errs) == 0,
            summary=aas_summary or "AAS check failed",
            details=aas_errs,
        )
    )

    # 4. PK3 Archive Integrity & Levelshot Dimension Check
    pk3_errs: list[str] = []
    required_entries = [
        f"maps/{cfg.map_name}.bsp",
        f"maps/{cfg.map_name}.aas",
        f"scripts/{cfg.map_name}.arena",
        f"scripts/{cfg.map_name}.shader",
        f"levelshots/{cfg.map_name}.jpg",
        f"levelshots/preview/{cfg.map_name}.jpg",
    ]
    if not cfg.pk3_path.is_file():
        pk3_errs.append(f"Missing PK3 archive: {cfg.pk3_path}")
    else:
        try:
            with zipfile.ZipFile(cfg.pk3_path, "r") as zf:
                bad = zf.testzip()
                if bad is not None:
                    pk3_errs.append(f"Corrupt ZIP entry: {bad}")
                names = set(zf.namelist())
                for req in required_entries:
                    if req not in names:
                        pk3_errs.append(f"Missing required PK3 member: {req}")
                # Verify JPEG dimensions from SOF0/SOF2 marker directly (zero external deps!)
                for entry, expected_wh in [
                    (f"levelshots/{cfg.map_name}.jpg", (1920, 1080)),
                    (f"levelshots/preview/{cfg.map_name}.jpg", (256, 256)),
                ]:
                    if entry in names:
                        wh = _jpeg_dimensions(zf.read(entry))
                        if wh != expected_wh:
                            pk3_errs.append(f"{entry}: expected {expected_wh}, got {wh}")
        except (zipfile.BadZipFile, OSError) as exc:
            pk3_errs.append(f"Corrupt PK3 ZIP archive ({cfg.pk3_path.name}): {exc}")
    results.append(
        CheckResult(
            name="pk3_package_integrity",
            passed=len(pk3_errs) == 0,
            summary=(
                f"Verified {cfg.pk3_path.name} ({cfg.pk3_path.stat().st_size:,}B, all {len(required_entries)} required assets + JPEG dimensions OK)"
                if not pk3_errs and cfg.pk3_path.is_file()
                else "PK3 verification failed"
            ),
            details=pk3_errs,
        )
    )

    return results


def _jpeg_dimensions(data: bytes) -> tuple[int, int] | None:
    """Parse JPEG SOF marker to read exact (width, height)."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    n = len(data)
    while i + 4 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if i + 2 > n:
            break
        seg_len = struct.unpack_from(">H", data, i)[0]
        if seg_len < 2:
            return None
        if marker in (0xC0, 0xC1, 0xC2, 0xC3) and i + 7 <= n:
            h, w = struct.unpack_from(">HH", data, i + 3)
            return (w, h) if (w > 0 and h > 0) else None
        i += seg_len
    return None
