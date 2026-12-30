"""Generate crisp Quake Live levelshots (1920x1080 & 256x256 JPEG) from real map geometry."""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import time
from pathlib import Path

import cairo

from . import MAP_LONGNAME, MAP_NAME
from .config import ProjectConfig
from .geometry import MapDocument
from .layout import Z_SKY, Z_T0
from .validator import _jpeg_dimensions


def _iso_project(x: float, y: float, z: float, cx: float, cy: float, scale: float) -> tuple[float, float]:
    """Isometric architectural projection viewing from South-East elevated vantage toward North-West."""
    ang = math.radians(32.0)
    ca, sa = math.cos(ang), math.sin(ang)
    # Rotate around Z by -38 degrees: camera lies toward (+0.616, -0.788, +Z) (South-East)
    yaw = math.radians(-38.0)
    rx = x * math.cos(yaw) - y * math.sin(yaw)
    ry = x * math.sin(yaw) + y * math.cos(yaw)
    px = cx + rx * scale
    py = cy - (ry * sa + z * ca * 1.15) * scale
    return (px, py)


def _draw_iso_box(
    ctx: cairo.Context,
    x0: float,
    y0: float,
    z0: float,
    x1: float,
    y1: float,
    z1: float,
    cx: float,
    cy: float,
    scale: float,
    top_col: tuple[float, float, float],
    south_col: tuple[float, float, float],
    east_col: tuple[float, float, float],
    alpha: float = 1.0,
) -> None:
    def p(x: float, y: float, z: float) -> tuple[float, float]:
        return _iso_project(x, y, z, cx, cy, scale)

    # Visible front faces from South-East elevated camera (+0.616, -0.788, +Z):
    # South face (y = y0), East face (x = x1), and Top face (z = z1).
    pts_south = [p(x0, y0, z0), p(x1, y0, z0), p(x1, y0, z1), p(x0, y0, z1)]
    pts_east = [p(x1, y0, z0), p(x1, y1, z0), p(x1, y1, z1), p(x1, y0, z1)]
    pts_top = [p(x0, y0, z1), p(x1, y0, z1), p(x1, y1, z1), p(x0, y1, z1)]

    for pts, col in [(pts_south, south_col), (pts_east, east_col), (pts_top, top_col)]:
        ctx.move_to(*pts[0])
        for pt in pts[1:]:
            ctx.line_to(*pt)
        ctx.close_path()
        ctx.set_source_rgba(col[0], col[1], col[2], alpha)
        ctx.fill_preserve()
        ctx.set_source_rgba(0.05, 0.06, 0.08, 0.45 * alpha)
        ctx.set_line_width(1.0)
        ctx.stroke()


def _render_levelshot_png(doc: MapDocument, out_png: Path, width: int, height: int, compact: bool) -> None:
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)

    # Moody dark industrial slate gradient background
    bg_grad = cairo.LinearGradient(0, 0, 0, height)
    bg_grad.add_color_stop_rgb(0.0, 0.055, 0.068, 0.090)
    bg_grad.add_color_stop_rgb(0.55, 0.085, 0.092, 0.108)
    bg_grad.add_color_stop_rgb(1.0, 0.145, 0.078, 0.045)
    ctx.set_source(bg_grad)
    ctx.paint()

    # Warm molten foundry radial glow behind central Crucible (framed cleanly above bottom banner)
    cx = width * 0.50
    cy = height * (0.51 if not compact else 0.46)
    scale = (width / 3650.0) if not compact else (width / 3200.0)

    glow = cairo.RadialGradient(cx, cy, 10, cx, cy, width * 0.44)
    glow.add_color_stop_rgba(0.0, 1.0, 0.46, 0.12, 0.34)
    glow.add_color_stop_rgba(0.5, 0.78, 0.32, 0.08, 0.12)
    glow.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.0)
    ctx.set_source(glow)
    ctx.paint()

    # Angled skylight sunbeam shafts from upper right into Crucible
    for ox in (-240, 0, 240):
        s_top = _iso_project(ox + 180, 120, Z_SKY + 60, cx, cy, scale)
        s_bot = _iso_project(ox - 120, -140, Z_T0, cx, cy, scale)
        beam_w = 110 * scale
        ctx.move_to(s_top[0] - beam_w, s_top[1])
        ctx.line_to(s_top[0] + beam_w, s_top[1])
        ctx.line_to(s_bot[0] + beam_w * 1.4, s_bot[1])
        ctx.line_to(s_bot[0] - beam_w * 1.4, s_bot[1])
        ctx.close_path()
        bgrad = cairo.LinearGradient(s_top[0], s_top[1], s_bot[0], s_bot[1])
        bgrad.add_color_stop_rgba(0.0, 0.96, 0.76, 0.48, 0.15)
        bgrad.add_color_stop_rgba(1.0, 0.96, 0.58, 0.25, 0.0)
        ctx.set_source(bgrad)
        ctx.fill()

    # Exact back-to-front painter's depth along South-East camera view axis (-0.616, +0.788):
    # Larger (0.616*x - 0.788*y) = closer to camera = drawn LATER.
    def cam_depth(x: float, y: float) -> float:
        return 0.61566 * x - 0.78801 * y

    # Build unified draw list: consolidate multi-segment Furnace Piers into cohesive monolithic columns
    # so piers render crisply without floating horizontal band artifacts!
    items: list[tuple[tuple[int, float, float], tuple[float, float, float, float, float, float], tuple, tuple, tuple, float]] = []

    for b in doc.worldspawn.brushes:
        if b.role not in ("floor", "slag", "deck", "stair", "pier", "trim"):
            continue
        if (
            b.tag.endswith("_viscore")
            or b.tag.endswith("_clip")
            or b.tag.startswith("pier_")  # handled as consolidated monolithic columns below
            or b.tag.startswith("sky_truss_")
            or b.tag.startswith("cornice_")
            or b.tag.startswith("west_kiln_flue")
            or b.tag.startswith("east_turbine_rib")
            or b.tag.startswith("lamp_fixture_")
            or b.tag.startswith("slag_beam_")
        ):
            continue
        x0, y0, z0 = b.bounds_min
        x1, y1, z1 = b.bounds_max
        c = b.center
        d = cam_depth(c[0], c[1])

        if b.role == "floor":
            items.append(((0, d, z0), (x0, y0, z0, x1, y1, z1), (0.19, 0.21, 0.24), (0.12, 0.13, 0.15), (0.14, 0.16, 0.18), 1.0))
        elif b.role == "slag":
            items.append(((0, d, z0 + 1), (x0, y0, z0, x1, y1, z1 + 12), (1.0, 0.44, 0.10), (0.80, 0.28, 0.06), (0.85, 0.32, 0.08), 1.0))
        elif b.tag.startswith("cover_anvil_"):
            items.append(((1, d, z0), (x0, y0, z0, x1, y1, z1), (0.44, 0.30, 0.20), (0.24, 0.20, 0.18), (0.30, 0.24, 0.20), 1.0))
        elif b.tag.startswith("bulkhead_t0_"):
            items.append(((1, d, z0), (x0, y0, z0, x1, y1, z1), (0.38, 0.32, 0.28), (0.20, 0.18, 0.17), (0.26, 0.23, 0.21), 1.0))
        elif b.tag.startswith("support_"):
            items.append(((1, d, z0), (x0, y0, z0, x1, y1, z1), (0.38, 0.26, 0.18), (0.20, 0.15, 0.12), (0.26, 0.19, 0.14), 1.0))
        elif b.role == "stair" and b.tier == 0:
            items.append(((1, d, z0), (x0, y0, z0, x1, y1, z1), (0.36, 0.38, 0.42), (0.22, 0.23, 0.26), (0.27, 0.28, 0.31), 1.0))
        elif b.tag.endswith("_pad") and b.tier == 0:
            items.append(((1, d, z0 + 2), (x0, y0, z0, x1, y1, z1 + 4), (1.0, 0.78, 0.22), (0.75, 0.52, 0.14), (0.85, 0.62, 0.18), 1.0))
        elif b.role == "deck" and b.tier == 1:
            items.append(((2, d, z0), (x0, y0, z0, x1, y1, z1), (0.28, 0.33, 0.40), (0.18, 0.21, 0.26), (0.22, 0.26, 0.31), 1.0))
        elif b.tag.startswith("parapet_"):
            items.append(((3, d, z0), (x0, y0, z0, x1, y1, z1), (0.46, 0.32, 0.22), (0.26, 0.20, 0.16), (0.33, 0.25, 0.20), 1.0))
        elif b.tag.endswith("_pad") and b.tier == 1:
            items.append(((3, d, z0 + 2), (x0, y0, z0, x1, y1, z1 + 4), (1.0, 0.78, 0.22), (0.75, 0.52, 0.14), (0.85, 0.62, 0.18), 1.0))
        elif b.role == "stair" and b.tier == 1:
            items.append(((3, d, z0), (x0, y0, z0, x1, y1, z1), (0.38, 0.40, 0.45), (0.24, 0.25, 0.28), (0.29, 0.30, 0.34), 1.0))
        elif b.role == "deck" and b.tier == 2:
            items.append(((4, d, z0), (x0, y0, z0, x1, y1, z1), (0.44, 0.34, 0.25), (0.26, 0.20, 0.15), (0.32, 0.25, 0.19), 1.0))
        elif b.tag.startswith("shield_t2_"):
            items.append(((5, d, z0), (x0, y0, z0, x1, y1, z1), (0.50, 0.34, 0.22), (0.28, 0.22, 0.18), (0.36, 0.27, 0.21), 1.0))
        elif b.tag.startswith("crane_arch_"):
            items.append(((5, d, z0), (x0, y0, z0, x1, y1, min(z1, 460.0)), (0.50, 0.32, 0.20), (0.30, 0.19, 0.12), (0.37, 0.24, 0.15), 1.0))

    # Add 4 monolithic Furnace Piers cleanly split at Tier 1/2 deck heights only where needed,
    # rendered solid (alpha=1.0) in true back-to-front depth order with glowing amber atrium beacons!
    for pcx, pcy, hs, z_top in doc.pier_centers:
        if z_top < 400:
            continue
        d = cam_depth(pcx, pcy)
        # Single continuous column per pier (Z = 0..384 cutaway) sorted in Tier 2 band (4) by true camera depth
        # so North Gantry (-580) renders behind NW Pier (-489) and SW Pier (+16) renders behind South Gantry (+580)!
        items.append((
            (4, d, 0.0),
            (pcx - hs, pcy - hs, 0.0, pcx + hs, pcy + hs, 384.0),
            (0.38, 0.30, 0.23),
            (0.18, 0.16, 0.17),
            (0.24, 0.21, 0.19),
            1.0,
        ))
        # Amber beacon accent strip on the atrium-facing side of each pier
        if pcx < 0:
            items.append((
                (4, d + 1.0, 192.0),
                (pcx + hs, pcy - 18, 192.0, pcx + hs + 4, pcy + 18, 272.0),
                (1.0, 0.72, 0.28),
                (0.95, 0.56, 0.16),
                (1.0, 0.68, 0.22),
                1.0,
            ))

    items.sort(key=lambda it: it[0])
    for _, (x0, y0, z0, x1, y1, z1), top_c, south_c, east_c, alpha in items:
        _draw_iso_box(ctx, x0, y0, z0, x1, y1, z1, cx, cy, scale, top_c, south_c, east_c, alpha=alpha)

    # Industrial frame & typography
    if not compact:
        # Subtle vignette bars top & bottom
        ctx.set_source_rgba(0.03, 0.04, 0.05, 0.72)
        ctx.rectangle(0, 0, width, 110)
        ctx.rectangle(0, height - 135, width, 135)
        ctx.fill()

        # Amber industrial accent stripe
        ctx.set_source_rgb(0.95, 0.52, 0.14)
        ctx.rectangle(64, height - 110, 8, 72)
        ctx.fill()

        ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_source_rgb(0.96, 0.96, 0.97)
        ctx.set_font_size(64)
        ctx.move_to(90, height - 62)
        ctx.show_text(MAP_LONGNAME.upper())

        ctx.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_source_rgb(0.95, 0.66, 0.30)
        ctx.set_font_size(22)
        ctx.move_to(92, height - 30)
        ctx.show_text("CLAN ARENA  •  DARK INDUSTRIAL FOUNDRY  •  MULTI-TIER VERTICAL COMBAT")

        ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_source_rgba(0.75, 0.80, 0.86, 0.78)
        ctx.set_font_size(20)
        tag = (
            f"MAP: {MAP_NAME}   |   3 TIERS   |   {len(doc.jump_pads)} JUMP PADS   |   "
            f"{len(doc.stairs)} SMOOTH WEAPCLIP STAIRS"
        )
        ext = ctx.text_extents(tag)
        ctx.move_to(width - 64 - ext.width, 64)
        ctx.show_text(tag)

        # Subtle architectural corner registration ticks for framing polish
        ctx.set_source_rgba(0.95, 0.52, 0.14, 0.45)
        ctx.set_line_width(2.0)
        for rx, ry, dx, dy in (
            (32, 32, 24, 24),
            (width - 32, 32, -24, 24),
            (32, height - 32, 24, -24),
            (width - 32, height - 32, -24, -24),
        ):
            ctx.move_to(rx, ry + dy)
            ctx.line_to(rx, ry)
            ctx.line_to(rx + dx, ry)
            ctx.stroke()
    else:
        # Clean compact 256x256 browser tile
        ctx.set_source_rgba(0.03, 0.04, 0.05, 0.78)
        ctx.rectangle(0, height - 52, width, 52)
        ctx.fill()
        ctx.set_source_rgb(0.95, 0.52, 0.14)
        ctx.rectangle(0, height - 52, width, 3)
        ctx.fill()
        ctx.select_font_face("DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_source_rgb(0.97, 0.97, 0.98)
        ctx.set_font_size(24)
        ext = ctx.text_extents(MAP_LONGNAME.upper())
        ctx.move_to((width - ext.width) / 2.0, height - 20)
        ctx.show_text(MAP_LONGNAME.upper())

    out_png.parent.mkdir(parents=True, exist_ok=True)
    tmp_png = out_png.parent / f".{out_png.name}.tmp.{os.getpid()}.{time.monotonic_ns()}"
    try:
        surface.write_to_png(str(tmp_png))
        os.replace(tmp_png, out_png)
    except Exception:
        tmp_png.unlink(missing_ok=True)
        raise


def _png_to_jpg(src_png: Path, dst_jpg: Path, expected_wh: tuple[int, int] | None = None) -> None:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg binary not found in PATH; required for JPEG levelshot conversion")
    dst_jpg.parent.mkdir(parents=True, exist_ok=True)
    tmp_jpg = dst_jpg.parent / f".{dst_jpg.stem}.tmp.{os.getpid()}.{time.monotonic_ns()}.jpg"
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v", "error",
                "-i", str(src_png),
                "-q:v", "2",
                str(tmp_jpg),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0 or not tmp_jpg.is_file():
            raise RuntimeError(f"ffmpeg JPEG conversion failed: {proc.stderr}")
        if expected_wh is not None:
            wh = _jpeg_dimensions(tmp_jpg.read_bytes())
            if wh != expected_wh:
                raise RuntimeError(f"Rendered JPEG {dst_jpg.name} dimensions {wh} != expected {expected_wh}")
        os.replace(tmp_jpg, dst_jpg)
    except Exception:
        tmp_jpg.unlink(missing_ok=True)
        raise


def generate_levelshots(doc: MapDocument, cfg: ProjectConfig) -> tuple[Path, Path]:
    """Generate 1920x1080 full levelshot and 256x256 preview JPEG atomically for the .pk3."""
    tmp_dir = cfg.build_dir / "levelshots_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    full_png = tmp_dir / f"{cfg.map_name}_1920x1080.png"
    prev_png = tmp_dir / f"{cfg.map_name}_256x256.png"

    _render_levelshot_png(doc, full_png, 1920, 1080, compact=False)
    _render_levelshot_png(doc, prev_png, 256, 256, compact=True)

    _png_to_jpg(full_png, cfg.levelshot_path, expected_wh=(1920, 1080))
    _png_to_jpg(prev_png, cfg.preview_levelshot_path, expected_wh=(256, 256))
    return cfg.levelshot_path, cfg.preview_levelshot_path
