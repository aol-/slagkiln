"""High-DPI 2D multi-tier floorplan & elevation cross-section blueprint renderer (pycairo)."""

from __future__ import annotations

import math
from pathlib import Path

import cairo

from .geometry import MapDocument
from .layout import HALF_X, HALF_Y, SLAG_FLOOR_Z, Z_ROOF, Z_SKY, Z_T0, Z_T1, Z_T2
from .validator import simulate_jumppad

# Dark Industrial Foundry blueprint color palette (RGB 0..1)
BG_DARK = (0.075, 0.086, 0.102)
PANEL_BG = (0.102, 0.118, 0.141)
GRID_MINOR = (0.16, 0.185, 0.22, 0.45)
GRID_MAJOR = (0.24, 0.28, 0.33, 0.70)
FLOOR_T0 = (0.17, 0.19, 0.22)
ANVIL_FILL = (0.24, 0.26, 0.30)
DECK_T1 = (0.24, 0.30, 0.37)
DECK_T2 = (0.35, 0.28, 0.22)
SLAG_GLOW = (0.92, 0.36, 0.08)
PIER_FILL = (0.11, 0.12, 0.14)
PIER_STROKE = (0.78, 0.48, 0.24)
STAIR_FILL = (0.32, 0.36, 0.42)
CLIP_STROKE = (0.25, 0.85, 0.55)
SKY_STROKE = (0.45, 0.75, 0.98)
JPAD_GOLD = (1.0, 0.78, 0.22)
SPAWN_DM = (0.20, 0.95, 0.42)
SPAWN_RED = (0.95, 0.28, 0.24)
SPAWN_BLUE = (0.28, 0.62, 1.0)
TEXT_BRIGHT = (0.93, 0.94, 0.96)
TEXT_MUTED = (0.64, 0.69, 0.75)
ACCENT_AMBER = (0.95, 0.62, 0.22)


def _draw_arrow(ctx: cairo.Context, x0: float, y0: float, x1: float, y1: float, head_len: float = 9.0) -> None:
    ctx.move_to(x0, y0)
    ctx.line_to(x1, y1)
    ctx.stroke()
    ang = math.atan2(y1 - y0, x1 - x0)
    for sign in (-1, 1):
        a = ang + math.pi - sign * 0.45
        ctx.move_to(x1, y1)
        ctx.line_to(x1 + head_len * math.cos(a), y1 + head_len * math.sin(a))
        ctx.stroke()


def _draw_octagon(ctx: cairo.Context, cx: float, cy: float, half_s: float, bevel: float) -> None:
    h, b = half_s, half_s - bevel
    pts = [
        (cx + h, cy - b), (cx + h, cy + b),
        (cx + b, cy + h), (cx - b, cy + h),
        (cx - h, cy + b), (cx - h, cy - b),
        (cx - b, cy - h), (cx + b, cy - h),
    ]
    ctx.move_to(*pts[0])
    for p in pts[1:]:
        ctx.line_to(*p)
    ctx.close_path()


def render_floorplans(doc: MapDocument, out_path: Path) -> Path:
    """Render 3-tier top-down architectural floorplans (Tier 0, Tier 1, Tier 2)."""
    width, height = 2400, 960
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)

    # Background
    ctx.set_source_rgb(*BG_DARK)
    ctx.paint()

    # Header banner
    ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_source_rgb(*ACCENT_AMBER)
    ctx.set_font_size(24)
    ctx.move_to(36, 44)
    ctx.show_text("SLAG KILN (slagkiln) — MULTI-TIER ARCHITECTURAL FLOORPLANS")

    ctx.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_source_rgb(*TEXT_MUTED)
    ctx.set_font_size(14)
    ctx.move_to(36, 68)
    ctx.show_text(
        "Quake Live Clan Arena  |  2304 x 1792 x 576u  |  Dark Industrial Foundry  |  "
        "Grid = 256u  |  All Stairs & Piers Smooth-Clipped (full_metalclip / weapclip)"
    )

    solid_brushes = doc.solid_player_brushes()
    jpad_reports = [simulate_jumppad(jp, solid_brushes) for jp in doc.jump_pads]

    tiers = [
        (0, "TIER 0 — CRUCIBLE FLOOR (Z = 0u)", "Slag Grates (-48u), Anvil Island, Lower Galleries, Lower Stairs & Jump Pads"),
        (1, "TIER 1 — MID FOUNDRY RING (Z = 160u)", "Overlooks, West/East High Decks, Vertical RJ Shafts, Upper Stairs & Mid Pads"),
        (2, "TIER 2 — OVERHEAD CRANE & SKYLIGHTS (Z = 320u)", "Crane Bridge, North/South Upper Gantries, 3 Recessed Skylights (Z = 576u)"),
    ]

    panel_w = 752
    panel_h = 740
    gap = 28
    top_y = 92
    scale = 0.285  # world units -> px (2304 * 0.285 = 656.6px, 1792 * 0.285 = 510.7px)

    for idx, (tier, title, subtitle) in enumerate(tiers):
        px = 36 + idx * (panel_w + gap)
        py = top_y

        # Panel frame
        ctx.set_source_rgb(*PANEL_BG)
        ctx.rectangle(px, py, panel_w, panel_h)
        ctx.fill()
        ctx.set_source_rgb(0.24, 0.28, 0.34)
        ctx.set_line_width(1.5)
        ctx.rectangle(px, py, panel_w, panel_h)
        ctx.stroke()

        # Panel titles
        ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_source_rgb(*TEXT_BRIGHT)
        ctx.set_font_size(15)
        ctx.move_to(px + 18, py + 28)
        ctx.show_text(title)
        ctx.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_source_rgb(*TEXT_MUTED)
        ctx.set_font_size(11.5)
        ctx.move_to(px + 18, py + 47)
        ctx.show_text(subtitle)

        cx0 = px + panel_w / 2.0
        cy0 = py + 395.0

        def w2p(wx: float, wy: float, *, _cx0: float = cx0, _cy0: float = cy0) -> tuple[float, float]:
            return (_cx0 + wx * scale, _cy0 - wy * scale)

        # Draw world grid (256u)
        ctx.save()
        x_min_p, y_max_p = w2p(-HALF_X, HALF_Y)
        x_max_p, y_min_p = w2p(HALF_X, -HALF_Y)
        ctx.set_source_rgb(*FLOOR_T0 if tier == 0 else (0.085, 0.095, 0.11))
        ctx.rectangle(x_min_p, y_max_p, x_max_p - x_min_p, y_min_p - y_max_p)
        ctx.fill()

        for gx in range(-HALF_X, HALF_X + 1, 128):
            major = (gx % 256 == 0)
            ctx.set_source_rgba(*(GRID_MAJOR if major else GRID_MINOR))
            ctx.set_line_width(1.0 if major else 0.5)
            p1, p2 = w2p(gx, -HALF_Y), w2p(gx, HALF_Y)
            ctx.move_to(*p1)
            ctx.line_to(*p2)
            ctx.stroke()
        for gy in range(-HALF_Y, HALF_Y + 1, 128):
            major = (gy % 256 == 0)
            ctx.set_source_rgba(*(GRID_MAJOR if major else GRID_MINOR))
            ctx.set_line_width(1.0 if major else 0.5)
            p1, p2 = w2p(-HALF_X, gy), w2p(HALF_X, gy)
            ctx.move_to(*p1)
            ctx.line_to(*p2)
            ctx.stroke()

        # Tier-specific walkable geometry
        if tier == 0:
            # Central Anvil Island
            ax0, ay1 = w2p(-160, 288)
            ax1, ay0 = w2p(160, -288)
            ctx.set_source_rgb(*ANVIL_FILL)
            ctx.rectangle(ax0, ay1, ax1 - ax0, ay0 - ay1)
            ctx.fill()
            # Glowing molten slag grated troughs
            for sx0, sx1 in [(-288, -160), (160, 288)]:
                rx0, ry1 = w2p(sx0, 288)
                rx1, ry0 = w2p(sx1, -288)
                ctx.set_source_rgba(SLAG_GLOW[0], SLAG_GLOW[1], SLAG_GLOW[2], 0.45)
                ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                ctx.fill()
                # Grate hatch lines
                ctx.set_source_rgba(0.95, 0.55, 0.20, 0.85)
                ctx.set_line_width(1.0)
                ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                ctx.stroke()
                for hy in range(-256, 288, 32):
                    ga, gb = w2p(sx0, hy), w2p(sx1, hy)
                    ctx.move_to(*ga)
                    ctx.line_to(*gb)
                    ctx.stroke()
            # Ghost outlines of Tier 1 overhead decks
            ctx.set_dash([5, 4])
            ctx.set_source_rgba(0.55, 0.68, 0.82, 0.35)
            ctx.set_line_width(1.0)
            for b in doc.worldspawn.brushes:
                if b.role == "deck" and b.tier == 1:
                    rx0, ry1 = w2p(b.bounds_min[0], b.bounds_max[1])
                    rx1, ry0 = w2p(b.bounds_max[0], b.bounds_min[1])
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.stroke()
            ctx.set_dash([])
            # Crucible blast baffles & under-overlook load-bearing kiln bulkheads
            for b in doc.worldspawn.brushes:
                if (b.tag.startswith("cover_anvil_") or b.tag.startswith("bulkhead_t0_")) and not b.tag.endswith("_clip"):
                    rx0, ry1 = w2p(b.bounds_min[0], b.bounds_max[1])
                    rx1, ry0 = w2p(b.bounds_max[0], b.bounds_min[1])
                    ctx.set_source_rgb(0.50, 0.34, 0.22)
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.fill()

        elif tier == 1:
            # Draw all Tier 1 decks
            for b in doc.worldspawn.brushes:
                if b.role == "deck" and b.tier == 1:
                    rx0, ry1 = w2p(b.bounds_min[0], b.bounds_max[1])
                    rx1, ry0 = w2p(b.bounds_max[0], b.bounds_min[1])
                    ctx.set_source_rgb(*DECK_T1)
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.fill()
                    ctx.set_source_rgb(0.45, 0.55, 0.66)
                    ctx.set_line_width(1.0)
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.stroke()
            # Highlight West & East RJ Vertical Shafts
            for sx0, sx1 in [(-960, -768), (768, 960)]:
                rx0, ry1 = w2p(sx0, 128)
                rx1, ry0 = w2p(sx1, -128)
                ctx.set_source_rgba(0.95, 0.65, 0.15, 0.18)
                ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                ctx.fill()
                ctx.set_source_rgb(*ACCENT_AMBER)
                ctx.set_line_width(1.8)
                ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                ctx.stroke()
                ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                ctx.set_font_size(9.5)
                ctx.move_to(rx0 + 6, (ry0 + ry1) / 2 + 3)
                ctx.show_text("RJ SHAFT")
            # Low cover parapets on Overlooks
            for b in doc.worldspawn.brushes:
                if b.tag.startswith("parapet_"):
                    rx0, ry1 = w2p(b.bounds_min[0], b.bounds_max[1])
                    rx1, ry0 = w2p(b.bounds_max[0], b.bounds_min[1])
                    ctx.set_source_rgb(0.75, 0.45, 0.22)
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.fill()

        elif tier == 2:
            # Faint Tier 1 ghost underneath
            ctx.set_source_rgba(0.24, 0.30, 0.37, 0.28)
            for b in doc.worldspawn.brushes:
                if b.role == "deck" and b.tier == 1:
                    rx0, ry1 = w2p(b.bounds_min[0], b.bounds_max[1])
                    rx1, ry0 = w2p(b.bounds_max[0], b.bounds_min[1])
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.fill()
            # Tier 2 decks
            for b in doc.worldspawn.brushes:
                if b.role == "deck" and b.tier == 2:
                    rx0, ry1 = w2p(b.bounds_min[0], b.bounds_max[1])
                    rx1, ry0 = w2p(b.bounds_max[0], b.bounds_min[1])
                    ctx.set_source_rgb(*DECK_T2)
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.fill()
                    ctx.set_source_rgb(0.82, 0.56, 0.30)
                    ctx.set_line_width(1.3)
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.stroke()
            # 3 Recessed Skylight Vault outlines
            ctx.set_dash([7, 4])
            ctx.set_line_width(2.0)
            for label, x0, y0, x1, y1 in [
                ("WEST SKYLIGHT", -960, -256, -640, 256),
                ("CENTER SKYLIGHT (Z=576)", -320, -320, 320, 320),
                ("EAST SKYLIGHT", 640, -256, 960, 256),
            ]:
                rx0, ry1 = w2p(x0, y1)
                rx1, ry0 = w2p(x1, y0)
                ctx.set_source_rgba(0.45, 0.75, 0.98, 0.10)
                ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                ctx.fill()
                ctx.set_source_rgb(*SKY_STROKE)
                ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                ctx.stroke()
                ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
                ctx.set_font_size(9.5)
                ctx.move_to(rx0 + 6, ry1 + 14)
                ctx.show_text(label)
            ctx.set_dash([])
            # Tier 2 Gantry blast shields
            for b in doc.worldspawn.brushes:
                if b.tag.startswith("shield_t2_"):
                    rx0, ry1 = w2p(b.bounds_min[0], b.bounds_max[1])
                    rx1, ry0 = w2p(b.bounds_max[0], b.bounds_min[1])
                    ctx.set_source_rgb(0.75, 0.45, 0.22)
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.fill()

        # Draw Staircases relevant to this tier (either starting or ending on this tier)
        for st in doc.stairs:
            if tier in (st.tier_from, st.tier_to):
                rx0, ry1 = w2p(st.x0, st.y1)
                rx1, ry0 = w2p(st.x1, st.y0)
                ctx.set_source_rgba(STAIR_FILL[0], STAIR_FILL[1], STAIR_FILL[2], 0.85)
                ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                ctx.fill()
                # Step treads
                ctx.set_source_rgba(0.75, 0.80, 0.86, 0.6)
                ctx.set_line_width(0.8)
                for s in range(1, st.steps):
                    frac = s / st.steps
                    if st.direction in ("+y", "-y"):
                        sy = st.y0 + frac * (st.y1 - st.y0)
                        a, b = w2p(st.x0, sy), w2p(st.x1, sy)
                    else:
                        sx = st.x0 + frac * (st.x1 - st.x0)
                        a, b = w2p(sx, st.y0), w2p(sx, st.y1)
                    ctx.move_to(*a)
                    ctx.line_to(*b)
                    ctx.stroke()
                # Green weapclip ramp border + climb arrow
                ctx.set_source_rgb(*CLIP_STROKE)
                ctx.set_line_width(1.6)
                ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                ctx.stroke()
                mx, my = 0.5 * (st.x0 + st.x1), 0.5 * (st.y0 + st.y1)
                dx_a = 80 if st.direction == "+x" else (-80 if st.direction == "-x" else 0)
                dy_a = 80 if st.direction == "+y" else (-80 if st.direction == "-y" else 0)
                a0, a1 = w2p(mx - dx_a, my - dy_a), w2p(mx + dx_a, my + dy_a)
                _draw_arrow(ctx, a0[0], a0[1], a1[0], a1[1], head_len=8.0)

        # Draw Furnace Piers (visible on all 3 tiers) + under-deck columns on Tier 0
        for cx, cy, hs, z_top in doc.pier_centers:
            if tier == 0 or z_top > Z_T2:
                px_c, py_c = w2p(cx, cy)
                _draw_octagon(ctx, px_c, py_c, hs * scale, (hs / 3.0) * scale)
                ctx.set_source_rgb(*PIER_FILL)
                ctx.fill_preserve()
                ctx.set_source_rgb(*PIER_STROKE)
                ctx.set_line_width(1.8)
                ctx.stroke()

        # Draw Jump Pads & exact simulated trajectory projections
        for rep in jpad_reports:
            jp = rep.pad
            if tier in (jp.tier_from, jp.tier_to):
                # Launch pad box on source tier
                if tier == jp.tier_from:
                    rx0, ry1 = w2p(jp.pad_center[0] - 48, jp.pad_center[1] + 48)
                    rx1, ry0 = w2p(jp.pad_center[0] + 48, jp.pad_center[1] - 48)
                    ctx.set_source_rgba(1.0, 0.78, 0.22, 0.40)
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.fill()
                    ctx.set_source_rgb(*JPAD_GOLD)
                    ctx.set_line_width(2.0)
                    ctx.rectangle(rx0, ry1, rx1 - rx0, ry0 - ry1)
                    ctx.stroke()
                # Trajectory curve & landing dot
                if rep.landing_pos:
                    p_start = w2p(jp.pad_center[0], jp.pad_center[1])
                    p_land = w2p(rep.landing_pos[0], rep.landing_pos[1])
                    ctx.set_source_rgba(1.0, 0.78, 0.22, 0.90 if tier == jp.tier_from else 0.70)
                    ctx.set_line_width(2.0)
                    ctx.set_dash([5, 3] if tier == jp.tier_to else [])
                    _draw_arrow(ctx, p_start[0], p_start[1], p_land[0], p_land[1], head_len=9.0)
                    ctx.set_dash([])
                    if tier == jp.tier_to:
                        ctx.arc(p_land[0], p_land[1], 5.5, 0, 2 * math.pi)
                        ctx.fill()

        # Draw Spawn points belonging to this tier
        tier_z = [Z_T0, Z_T1, Z_T2][tier]
        for ent in doc.entities:
            if ent.classname not in ("info_player_deathmatch", "team_CTF_redplayer", "team_CTF_blueplayer"):
                continue
            orig = ent.origin_vec()
            if orig is None or abs((orig[2] - 32.0) - tier_z) > 24.0:
                continue
            sx, sy = w2p(orig[0], orig[1])
            color = (
                SPAWN_DM if ent.classname == "info_player_deathmatch"
                else (SPAWN_RED if ent.classname == "team_CTF_redplayer" else SPAWN_BLUE)
            )
            r = 5.5 if ent.classname == "info_player_deathmatch" else 4.2
            ctx.set_source_rgb(*color)
            ctx.arc(sx, sy, r, 0, 2 * math.pi)
            ctx.fill()
            # Facing angle tick
            ang = math.radians(float(ent.properties.get("angle", "0")))
            ctx.set_line_width(1.6)
            ctx.move_to(sx, sy)
            ctx.line_to(sx + 11.0 * math.cos(ang), sy - 11.0 * math.sin(ang))
            ctx.stroke()

        # Outer structural wall border
        ctx.set_source_rgb(0.82, 0.85, 0.89)
        ctx.set_line_width(2.5)
        ctx.rectangle(x_min_p, y_max_p, x_max_p - x_min_p, y_min_p - y_max_p)
        ctx.stroke()

        # Compass & callout annotations
        ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(11)
        ctx.set_source_rgb(*TEXT_MUTED)
        ctx.move_to(cx0 - 24, y_max_p - 10)
        ctx.show_text("NORTH (+Y)")
        ctx.move_to(cx0 - 24, y_min_p + 18)
        ctx.show_text("SOUTH (-Y)")

        # Key zone labels
        ctx.set_font_size(10)
        ctx.set_source_rgb(*TEXT_BRIGHT)
        labels = {
            0: [(0, 0, "ANVIL"), (-864, 0, "WEST KILN"), (864, 0, "EAST TURBINE"), (0, 696, "NORTH GALLERY"), (0, -696, "SOUTH GALLERY")],
            1: [(0, 512, "NORTH OVERLOOK"), (0, -512, "SOUTH OVERLOOK"), (-560, 0, "W SPUR"), (560, 0, "E SPUR")],
            2: [(0, 0, "CRANE BRIDGE"), (0, 736, "NORTH GANTRY"), (0, -736, "SOUTH GANTRY")],
        }[tier]
        for lx, ly, ltxt in labels:
            tx, ty = w2p(lx, ly)
            ext = ctx.text_extents(ltxt)
            ctx.move_to(tx - ext.width / 2, ty + ext.height / 2)
            ctx.show_text(ltxt)

        ctx.restore()

    # Legend bar along bottom
    ly = top_y + panel_h + 36
    legend_items = [
        (SPAWN_DM, "DM Spawn (16)"),
        (SPAWN_RED, "Red CA/TDM Spawn (8)"),
        (SPAWN_BLUE, "Blue CA/TDM Spawn (8)"),
        (JPAD_GOLD, "Jump Pad + Verified Arc (4)"),
        (CLIP_STROKE, "Smooth Weapclip Stair Ramp (4)"),
        (SLAG_GLOW, "Grated Molten Slag Trough"),
        (SKY_STROKE, "Recessed Skylight Vault"),
        (PIER_STROKE, "Weapclip Octagonal Pier"),
    ]
    lx = 36.0
    ctx.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(13)
    for color, label in legend_items:
        ctx.set_source_rgb(*color)
        ctx.rectangle(lx, ly - 11, 14, 14)
        ctx.fill()
        ctx.set_source_rgb(*TEXT_BRIGHT)
        ctx.move_to(lx + 22, ly + 1)
        ctx.show_text(label)
        lx += ctx.text_extents(label).width + 58

    # Scale bar
    sb_len = 512 * scale
    ctx.set_source_rgb(*ACCENT_AMBER)
    ctx.set_line_width(3.0)
    ctx.move_to(width - 44 - sb_len, ly)
    ctx.line_to(width - 44, ly)
    ctx.stroke()
    ctx.set_font_size(12)
    ctx.move_to(width - 44 - sb_len, ly - 10)
    ctx.show_text("SCALE: 512 Quake Units")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    surface.write_to_png(str(out_path))
    return out_path


def render_elevations(doc: MapDocument, out_path: Path) -> Path:
    """Render East-West (Y=0) & North-South (X=0) vertical cross-sections with physics arcs."""
    width, height = 2200, 1280
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)

    ctx.set_source_rgb(*BG_DARK)
    ctx.paint()

    ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_source_rgb(*ACCENT_AMBER)
    ctx.set_font_size(24)
    ctx.move_to(36, 44)
    ctx.show_text("SLAG KILN (slagkiln) — VERTICAL ELEVATION CROSS-SECTIONS & JUMP PHYSICS")
    ctx.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_source_rgb(*TEXT_MUTED)
    ctx.set_font_size(14)
    ctx.move_to(36, 68)
    ctx.show_text(
        "Tier Spacing = 160u (1 Single Rocket Jump)  |  Min Under-Deck Headroom = 144u  |  "
        "Tier 2 Headroom = 192u-256u  |  Exact Q3 Gravity (800 u/s²) Ballistic Arcs"
    )

    solid_brushes = doc.solid_player_brushes()
    jpad_reports = [simulate_jumppad(jp, solid_brushes) for jp in doc.jump_pads]

    sections = [
        ("SECTION A-A': EAST-WEST ELEVATION THROUGH CRUCIBLE CENTER (Y = 0)", "x", -HALF_X, HALF_X, 96),
        ("SECTION B-B': NORTH-SOUTH ELEVATION THROUGH OVERHEAD CRANE (X = 0)", "y", -HALF_Y, HALF_Y, 680),
    ]

    scale = 0.68  # 2304 * 0.68 = 1566px, 688 * 0.68 = 468px
    for title, axis, amin, amax, top_y in sections:
        px, py = 36, top_y
        pw, ph = width - 72, 550

        ctx.set_source_rgb(*PANEL_BG)
        ctx.rectangle(px, py, pw, ph)
        ctx.fill()
        ctx.set_source_rgb(0.24, 0.28, 0.34)
        ctx.set_line_width(1.5)
        ctx.rectangle(px, py, pw, ph)
        ctx.stroke()

        ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_source_rgb(*TEXT_BRIGHT)
        ctx.set_font_size(15)
        ctx.move_to(px + 20, py + 28)
        ctx.show_text(title)

        origin_x = px + pw / 2.0
        origin_z = py + ph - 78.0  # Z = 0 baseline

        def s2p(coord: float, z: float, *, _ox: float = origin_x, _oz: float = origin_z) -> tuple[float, float]:
            return (_ox + coord * scale, _oz - z * scale)

        # Draw Z elevation reference lines
        for z_ref, z_lbl, z_col in [
            (SLAG_FLOOR_Z, "Z=-48 Slag Bed", (0.85, 0.35, 0.12, 0.55)),
            (Z_T0, "Z=0 Tier 0", (0.65, 0.70, 0.78, 0.65)),
            (Z_T1, "Z=160 Tier 1 (+1 RJ)", (0.45, 0.70, 0.90, 0.65)),
            (Z_T2, "Z=320 Tier 2 (+2 RJ)", (0.95, 0.66, 0.30, 0.65)),
            (Z_ROOF, "Z=512 Main Roof", (0.55, 0.60, 0.68, 0.55)),
            (Z_SKY, "Z=576 Skylight Vault", (0.45, 0.75, 0.98, 0.75)),
        ]:
            p1, p2 = s2p(amin - 64, z_ref), s2p(amax + 64, z_ref)
            ctx.set_source_rgba(*z_col)
            ctx.set_line_width(1.0)
            ctx.set_dash([4, 4])
            ctx.move_to(*p1)
            ctx.line_to(*p2)
            ctx.stroke()
            ctx.set_dash([])
            ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            ctx.set_font_size(11)
            ctx.move_to(px + 18, p1[1] + 4)
            ctx.show_text(z_lbl)

        # Slice solid geometry crossing the cut plane (other axis includes 0)
        for b in doc.worldspawn.brushes:
            if b.role in ("weapclip", "trigger"):
                continue
            crosses = (b.bounds_min[1] <= 0.0 <= b.bounds_max[1]) if axis == "x" else (b.bounds_min[0] <= 0.0 <= b.bounds_max[0])
            if not crosses:
                continue
            c0 = b.bounds_min[0] if axis == "x" else b.bounds_min[1]
            c1 = b.bounds_max[0] if axis == "x" else b.bounds_max[1]
            x0p, z1p = s2p(c0, b.bounds_max[2])
            x1p, z0p = s2p(c1, b.bounds_min[2])
            if b.role == "sky":
                ctx.set_source_rgba(0.35, 0.68, 0.95, 0.55)
            elif b.role == "slag":
                ctx.set_source_rgb(*SLAG_GLOW)
            elif b.role == "grate":
                ctx.set_source_rgb(0.95, 0.65, 0.25)
            elif b.role == "shell":
                ctx.set_source_rgb(0.22, 0.25, 0.30)
            elif b.role == "deck":
                ctx.set_source_rgb(*(DECK_T1 if b.tier == 1 else DECK_T2))
            elif b.role == "floor":
                ctx.set_source_rgb(0.26, 0.29, 0.34)
            else:
                ctx.set_source_rgb(0.42, 0.34, 0.26)
            ctx.rectangle(x0p, z1p, x1p - x0p, z0p - z1p)
            ctx.fill()
            ctx.set_source_rgba(0.85, 0.88, 0.92, 0.55)
            ctx.set_line_width(0.8)
            ctx.rectangle(x0p, z1p, x1p - x0p, z0p - z1p)
            ctx.stroke()

        # Draw projected background Furnace Piers (translucent silhouette)
        for cx, cy, hs, z_top in doc.pier_centers:
            if z_top < Z_ROOF:
                continue
            coord = cx if axis == "x" else cy
            x0p, z1p = s2p(coord - hs, z_top)
            x1p, z0p = s2p(coord + hs, 0)
            ctx.set_source_rgba(0.65, 0.44, 0.26, 0.16)
            ctx.rectangle(x0p, z1p, x1p - x0p, z0p - z1p)
            ctx.fill()
            ctx.set_source_rgba(0.78, 0.52, 0.28, 0.45)
            ctx.set_dash([3, 3])
            ctx.rectangle(x0p, z1p, x1p - x0p, z0p - z1p)
            ctx.stroke()
            ctx.set_dash([])

        # Draw projected Jump Pad Ballistic Trajectories!
        for rep in jpad_reports:
            # Show mid jump pads on Section A (E-W), low jump pads on Section B (N-S)
            show = (axis == "x" and rep.pad.tier_from == 1) or (axis == "y" and rep.pad.tier_from == 0)
            if not show or len(rep.samples) < 2:
                continue
            ctx.set_source_rgb(*JPAD_GOLD)
            ctx.set_line_width(2.5)
            for si, pt in enumerate(rep.samples):
                coord = pt[0] if axis == "x" else pt[1]
                sx, sz = s2p(coord, pt[2])
                if si == 0:
                    ctx.move_to(sx, sz)
                else:
                    ctx.line_to(sx, sz)
            ctx.stroke()
            # Apex marker
            ac = rep.apex_pos[0] if axis == "x" else rep.apex_pos[1]
            axp, azp = s2p(ac, rep.apex_pos[2])
            ctx.arc(axp, azp, 4.5, 0, 2 * math.pi)
            ctx.fill()
            ctx.set_font_size(10.5)
            lbl_apex = f"{rep.pad.name} apex Z={rep.apex_pos[2]:.0f}"
            ext_a = ctx.text_extents(lbl_apex)
            if ac < 0:
                ctx.move_to(axp - ext_a.width - 10, azp - 10)
            else:
                ctx.move_to(axp + 10, azp - 10)
            ctx.show_text(lbl_apex)

        # Draw sample Single Rocket-Jump arc (+176u peak) from Tier 0 -> Tier 1 & Tier 1 -> Tier 2
        if axis == "x":
            rj_arcs = [
                (-380, 0, -520, 160, "Single RJ (+160u)", -50, -10),
                (520, 160, 150, 320, "Single RJ -> Crane", -42, 96),
            ]
        else:
            rj_arcs = [
                (0, 0, 440, 160, "Single RJ -> Overlook", -85, -10),
                (460, 160, 620, 320, "Single RJ -> Gantry", -125, -12),
            ]
        ctx.set_source_rgb(*CLIP_STROKE)
        ctx.set_line_width(2.0)
        ctx.set_dash([6, 4])
        for c_start, z_start, c_end, z_end, lbl, ldx, ldy in rj_arcs:
            p0 = s2p(c_start, z_start + 24)
            p2 = s2p(c_end, z_end + 24)
            pm = s2p(0.5 * (c_start + c_end), max(z_start, z_end) + 84)
            ctx.move_to(*p0)
            ctx.curve_to(p0[0], pm[1], pm[0], pm[1], p2[0], p2[1])
            ctx.stroke()
            ctx.set_dash([])
            ctx.set_font_size(10.5)
            ctx.move_to(pm[0] + ldx, pm[1] + ldy)
            ctx.show_text(lbl)
            ctx.set_dash([6, 4])
        ctx.set_dash([])

        # Headroom dimension callouts
        ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(11)
        ctx.set_source_rgb(*SKY_STROKE)
        if axis == "x":
            callouts = [
                (-864, 72, "144u under"),
                (-864, 340, "WEST RJ SHAFT"),
                (0, 440, "256u SKYLIGHT VAULT"),
                (864, 340, "EAST RJ SHAFT"),
            ]
        else:
            callouts = [
                (0, 440, "256u CENTER SKYLIGHT"),
                (736, 416, "192u headroom"),
                (-736, 416, "192u headroom"),
                (512, 72, "144u under"),
                (-512, 72, "144u under"),
            ]
        for cc, cz, ctxt in callouts:
            tx, tz = s2p(cc, cz)
            ext = ctx.text_extents(ctxt)
            ctx.move_to(tx - ext.width / 2, tz)
            ctx.show_text(ctxt)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    surface.write_to_png(str(out_path))
    return out_path


def generate_all_schematics(doc: MapDocument, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    fp = render_floorplans(doc, out_dir / "slagkiln_floorplans.png")
    el = render_elevations(doc, out_dir / "slagkiln_elevations.png")
    return fp, el
