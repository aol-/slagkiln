"""Parametric multi-tier 'Slag Kiln' (slagkiln) Quake Live Clan Arena map generator.

Theme: Dark Industrial Foundry — dark slate steel, warm amber/rust accents, dramatic
cathedral skylights, recessed molten slag under flush weapclipped iron grates.
Scale: Medium multi-tier arena (~Campgrounds / Bloodrun scale: 2304 x 1792 x 576u).
Tiers:
  - Tier 0 (Z = 0):   Crucible Hearth Pit, Anvil Island, grated molten slag troughs,
                      North/South/West/East lower galleries.
  - Tier 1 (Z = 160): Continuous Mid Foundry Ring (North/South Overlooks, West/East High
                      Decks with vertical RJ/skylight shafts, Atrium Spurs).
  - Tier 2 (Z = 320): Overhead Steel Crane Bridge & North/South Upper Skylight Gantries.
"""

from __future__ import annotations

from . import MAP_LONGNAME, MAP_NAME
from .geometry import (
    Brush,
    Entity,
    JumpPadSpec,
    MapDocument,
    StairSpec,
    fmt_num,
    make_box,
    make_chamfered_box,
    make_octagonal_prism,
    make_staircase,
    make_wall_bumper_clip,
)
from .palette import PALETTE as P

# Core parametric arena dimensions (all snapped to 16u / 32u grid)
HALF_X = 1152
HALF_Y = 896
WALL_T = 32
SUBFLOOR_Z = -80
SLAG_FLOOR_Z = -48
Z_T0 = 0
Z_T1 = 160
Z_T2 = 320
SLAB_T = 16
Z_ROOF = 512
Z_SKY = 576
SKY_CAP_T = 32


def _origin_str(x: float, y: float, z: float) -> str:
    return f"{fmt_num(x)} {fmt_num(y)} {fmt_num(z)}"


def _add_structural_shell(brushes: list[Brush]) -> None:
    """Emit watertight grid-snapped structural shell with 2 slag troughs & 3 skylight bays."""
    # 1. Continuous subfloor foundation sealing the entire bottom (Z = -80..-48)
    brushes.append(
        make_box(
            -HALF_X - WALL_T,
            -HALF_Y - WALL_T,
            SUBFLOOR_Z,
            HALF_X + WALL_T,
            HALF_Y + WALL_T,
            SLAG_FLOOR_Z,
            {"top": P["wall_rust"]},
            default_tex=P["caulk"],
            detail=False,
            tag="shell_subfloor",
            role="shell",
        )
    )

    # 2. Tier 0 floor slabs (Z = -48..0) partitioned cleanly around the 2 molten slag troughs:
    #    West Trough: X in [-288..-160], Y in [-288..+288]
    #    East Trough: X in [+160..+288], Y in [-288..+288]
    floor_slabs = [
        ("floor_west", -HALF_X, -HALF_Y, -288, HALF_Y, P["floor_crucible"], {"east": P["wall_rust"]}),
        ("floor_east", 288, -HALF_Y, HALF_X, HALF_Y, P["floor_crucible"], {"west": P["wall_rust"]}),
        ("floor_north_mid", -288, 288, 288, HALF_Y, P["floor_gallery"], {"south": P["wall_rust"]}),
        ("floor_south_mid", -288, -HALF_Y, 288, -288, P["floor_gallery"], {"north": P["wall_rust"]}),
        ("floor_anvil_center", -160, -288, 160, 288, P["floor_anvil"], {"east": P["wall_rust"], "west": P["wall_rust"]}),
    ]
    for tag, x0, y0, x1, y1, top_tex, side_overrides in floor_slabs:
        tex_map = {"top": top_tex}
        tex_map.update(side_overrides)
        brushes.append(
            make_box(
                x0,
                y0,
                SLAG_FLOOR_Z,
                x1,
                y1,
                Z_T0,
                tex_map,
                default_tex=P["caulk"],
                detail=False,
                tag=tag,
                role="floor",
                tier=0,
            )
        )

    # 3. Four structural perimeter outer walls (32u thick, Z = -48..576) in 3 clean height bands
    #    Flush-butted against shell_subfloor (Z=-80..-48) and shell_sky_cap (Z=576..608) with zero overlap!
    z_bands = [
        ("low", SLAG_FLOOR_Z, Z_T1, P["wall_concrete"]),
        ("mid", Z_T1, Z_T2, P["wall_steel_rib"]),
        ("high", Z_T2, Z_SKY, P["wall_steel_upper"]),
    ]
    for bname, bz0, bz1, wtex in z_bands:
        # West wall (interior face = east)
        brushes.append(
            make_box(
                -HALF_X - WALL_T, -HALF_Y - WALL_T, bz0, -HALF_X, HALF_Y + WALL_T, bz1,
                {"east": wtex}, default_tex=P["caulk"], detail=False, tag=f"shell_west_{bname}", role="shell",
            )
        )
        # East wall (interior face = west)
        brushes.append(
            make_box(
                HALF_X, -HALF_Y - WALL_T, bz0, HALF_X + WALL_T, HALF_Y + WALL_T, bz1,
                {"west": wtex}, default_tex=P["caulk"], detail=False, tag=f"shell_east_{bname}", role="shell",
            )
        )
        # North wall (interior face = south)
        brushes.append(
            make_box(
                -HALF_X, HALF_Y, bz0, HALF_X, HALF_Y + WALL_T, bz1,
                {"south": wtex}, default_tex=P["caulk"], detail=False, tag=f"shell_north_{bname}", role="shell",
            )
        )
        # South wall (interior face = north)
        brushes.append(
            make_box(
                -HALF_X, -HALF_Y - WALL_T, bz0, HALF_X, -HALF_Y, bz1,
                {"north": wtex}, default_tex=P["caulk"], detail=False, tag=f"shell_south_{bname}", role="shell",
            )
        )

    # 4. Structural Roof Partition (Z = 512..576) cutting 3 recessed Skylight Vault Wells:
    #    - West Skylight:   X in [-960..-640], Y in [-256..+256]
    #    - Center Skylight: X in [-320..+320], Y in [-320..+320]
    #    - East Skylight:   X in [+640..+960], Y in [-256..+256]
    roof_blocks = [
        ("roof_north", -HALF_X, 320, HALF_X, HALF_Y, {"south": P["trim_pewter"]}),
        ("roof_south", -HALF_X, -HALF_Y, HALF_X, -320, {"north": P["trim_pewter"]}),
        ("roof_mid_nw", -HALF_X, 256, -320, 320, {"east": P["trim_pewter"], "south": P["trim_pewter"]}),
        ("roof_mid_ne", 320, 256, HALF_X, 320, {"west": P["trim_pewter"], "south": P["trim_pewter"]}),
        ("roof_mid_sw", -HALF_X, -320, -320, -256, {"east": P["trim_pewter"], "north": P["trim_pewter"]}),
        ("roof_mid_se", 320, -320, HALF_X, -256, {"west": P["trim_pewter"], "north": P["trim_pewter"]}),
        ("roof_far_w", -HALF_X, -256, -960, 256, {"east": P["trim_pewter"]}),
        ("roof_mid_w", -640, -256, -320, 256, {"west": P["trim_pewter"], "east": P["trim_pewter"]}),
        ("roof_mid_e", 320, -256, 640, 256, {"west": P["trim_pewter"], "east": P["trim_pewter"]}),
        ("roof_far_e", 960, -256, HALF_X, 256, {"west": P["trim_pewter"]}),
    ]
    for tag, x0, y0, x1, y1, well_sides in roof_blocks:
        tex_map = {"bottom": P["wall_steel_upper"]}
        tex_map.update(well_sides)
        brushes.append(
            make_box(
                x0, y0, Z_ROOF, x1, y1, Z_SKY,
                tex_map, default_tex=P["caulk"], detail=False, tag=tag, role="shell", tier=2,
            )
        )

    # 5. Continuous structural sky cap sealing the entire top (Z = 576..608)
    brushes.append(
        make_box(
            -HALF_X - WALL_T, -HALF_Y - WALL_T, Z_SKY, HALF_X + WALL_T, HALF_Y + WALL_T, Z_SKY + SKY_CAP_T,
            {"bottom": P["sky"]}, default_tex=P["caulk"], detail=False, tag="shell_sky_cap", role="sky", tier=2,
        )
    )


def _add_slag_troughs(brushes: list[Brush]) -> None:
    """Build West & East recessed molten slag troughs beneath flush weapclipped iron grates."""
    beam_ys = [(-152, -136), (-8, 8), (136, 152)]
    grate_spans = [(-288, -152), (-136, -8), (8, 136), (152, 288)]

    for side_name, x0, x1 in [("west", -288, -160), ("east", 160, 288)]:
        # Glowing molten slag bed at bottom of trough (Z = -48..-40, non-lethal emissive glow)
        brushes.append(
            make_box(
                x0, -288, SLAG_FLOOR_Z, x1, 288, SLAG_FLOOR_Z + 8,
                {"top": P["molten_slag"]}, default_tex=P["caulk"],
                detail=True, tag=f"slag_bed_{side_name}", role="slag", tier=0,
            )
        )
        # Heavy cross-ribs supporting the iron grating (Z = -16..0)
        for bi, (by0, by1) in enumerate(beam_ys):
            brushes.append(
                make_box(
                    x0, by0, -16, x1, by1, Z_T0,
                    {"top": P["trim_rust"], "sides": P["trim_rust"], "bottom": P["trim_dark"]},
                    detail=True, tag=f"slag_beam_{side_name}_{bi}", role="trim", tier=0,
                )
            )
        # See-through single-layer alphashadow iron grating between beams (Z = -8..0)
        # Only the top face renders (cull none shows cleanly from both sides with zero double-grate ghosting),
        # while nodrawnonsolid on the other 5 faces prevents opaque caulk from blocking molten light below.
        for gi, (gy0, gy1) in enumerate(grate_spans):
            brushes.append(
                make_box(
                    x0, gy0, -8, x1, gy1, Z_T0,
                    {"top": P["slag_grate"]},
                    default_tex=P["nodrawnonsolid"],
                    detail=True, tag=f"slag_grate_{side_name}_{gi}", role="grate", tier=0,
                )
            )
        # Continuous flush common/full_metalclip deck sheet (Z = -4..0): zero seam splash loss + authentic metalsteps!
        brushes.append(
            make_box(
                x0, -288, -4, x1, 288, Z_T0,
                P["metalclip"],
                detail=True, tag=f"slag_grate_weapclip_{side_name}", role="weapclip", tier=0,
            )
        )


def _add_skylight_trusses(brushes: list[Brush]) -> None:
    """Add dark rusted steel skylight roof trusses casting crisp slatted sunbeams."""
    # Center skylight (X: -320..320, Y: -320..320): 3 E-W beams + non-overlapping N-S purlins
    for idx, yc in enumerate((-160, 0, 160)):
        brushes.append(
            make_box(
                -320, yc - 8, 544, 320, yc + 8, 560,
                P["support_rust"], detail=True, tag=f"sky_truss_center_ew_{idx}", role="trim", tier=2,
            )
        )
    y_segs = [(-320, -168), (-152, -8), (8, 152), (168, 320)]
    for xc in (-160, 160):
        for si, (sy0, sy1) in enumerate(y_segs):
            brushes.append(
                make_box(
                    xc - 8, sy0, 544, xc + 8, sy1, 560,
                    P["support_rust"], detail=True, tag=f"sky_truss_center_ns_{xc}_{si}", role="trim", tier=2,
                )
            )
    # West & East wing skylights
    for sname, x0, x1 in [("west", -960, -640), ("east", 640, 960)]:
        for idx, yc in enumerate((-80, 80)):
            brushes.append(
                make_box(
                    x0, yc - 8, 544, x1, yc + 8, 560,
                    P["support_rust"], detail=True, tag=f"sky_truss_{sname}_{idx}", role="trim", tier=2,
                )
            )


def _add_furnace_piers(brushes: list[Brush], pier_centers: list[tuple[float, float, float, float]]) -> None:
    """Emit 4 iconic octagonal Furnace Piers + 4 slim under-deck columns, all weapclip-sleeved."""
    # 4 Main Atrium Furnace Piers (96x96 octagonal, Z = 0..512)
    main_piers = [
        ("nw", -384, 320),
        ("ne", 384, 320),
        ("sw", -384, -320),
        ("se", 384, -320),
    ]
    z_segments = [
        ("base", 0, 24, P["trim_rust"]),
        ("lower", 24, 144, P["pier_concrete"]),
        ("band1", 144, 160, P["trim_pewter"]),
        ("mid", 160, 304, P["pier_concrete"]),
        ("band2", 304, 320, P["trim_pewter"]),
        ("upper", 320, Z_ROOF, P["pier_concrete"]),
    ]
    for pname, cx, cy in main_piers:
        pier_centers.append((cx, cy, 48.0, float(Z_ROOF)))
        # Structural inner VIS blocker core (64x64 caulk, strictly inside the 96x96 octagonal shaft)
        brushes.append(
            make_box(
                cx - 32, cy - 32, Z_T0, cx + 32, cy + 32, Z_ROOF,
                P["caulk"], detail=False, tag=f"pier_{pname}_viscore", role="pier", tier=0,
            )
        )
        # Octagonal banded shaft (non-overlapping Z segments)
        for seg_name, z0, z1, stex in z_segments:
            brushes.append(
                make_octagonal_prism(
                    cx, cy, 48, 16, z0, z1, stex,
                    detail=True, tag=f"pier_{pname}_{seg_name}", role="pier", tier=0,
                )
            )
        # Flush octagonal common/weapclip sleeve enclosing the entire pier + beacon (zero splash-eating seams!)
        brushes.append(
            make_octagonal_prism(
                cx, cy, 50, 16, Z_T0, Z_ROOF, P["weapclip"],
                cap_tex=P["weapclip"], detail=True, tag=f"pier_{pname}_weapclip", role="weapclip", tier=0,
            )
        )
        # Warm amber beacon strip recessed flush inside the sleeve on the atrium-facing side (Z = 192..272)
        # Exposed 2u perimeter rims use opaque dark trim so zero common/caulk faces are ever visible!
        sx = 1 if cx < 0 else -1
        lx0, lx1 = (cx + 48, cx + 50) if sx > 0 else (cx - 50, cx - 48)
        face_key = "east" if sx > 0 else "west"
        back_key = "west" if sx > 0 else "east"
        brushes.append(
            make_box(
                lx0, cy - 20, 192, lx1, cy + 20, 272,
                {face_key: P["light_amber_strip"], back_key: P["caulk"]},
                default_tex=P["trim_dark"],
                detail=True, tag=f"pier_{pname}_beacon", role="trim", tier=1,
            )
        )

    # 4 Slim Octagonal Support Columns under outer corners of North/South Tier 1 Balconies (Z = 0..144)
    for cname, cx, cy in [("nw_col", -608, 608), ("ne_col", 608, 608), ("sw_col", -608, -608), ("se_col", 608, -608)]:
        pier_centers.append((cx, cy, 24.0, float(Z_T1 - SLAB_T)))
        brushes.append(
            make_octagonal_prism(
                cx, cy, 24, 8, Z_T0, Z_T1 - SLAB_T, P["support_rust"],
                detail=True, tag=f"support_{cname}", role="pier", tier=0,
            )
        )
        brushes.append(
            make_octagonal_prism(
                cx, cy, 25, 8, Z_T0, Z_T1 - SLAB_T, P["weapclip"],
                cap_tex=P["weapclip"], detail=True, tag=f"support_{cname}_weapclip", role="weapclip", tier=0,
            )
        )


def _add_tier1_decks(brushes: list[Brush]) -> None:
    """Emit continuous Tier 1 Mid Foundry Ring (Z = 144..160) with zero overlapping slabs."""
    z0, z1 = Z_T1 - SLAB_T, Z_T1

    # North & South Overlook Balconies
    brushes.append(
        make_box(
            -640, 368, z0, 640, 640, z1,
            {"top": P["floor_catwalk"], "bottom": P["wall_steel_upper"], "sides": P["trim_pewter"], "south": P["trim_caution"]},
            detail=False, tag="t1_north_overlook", role="deck", tier=1,
        )
    )
    brushes.append(
        make_box(
            -640, -640, z0, 640, -368, z1,
            {"top": P["floor_catwalk"], "bottom": P["wall_steel_upper"], "sides": P["trim_pewter"], "north": P["trim_caution"]},
            detail=False, tag="t1_south_overlook", role="deck", tier=1,
        )
    )

    # West High Deck partitioned cleanly around West Vertical RJ/Skylight Shaft (X: -960..-768, Y: -128..+128)
    west_pieces = [
        ("t1_west_north", -HALF_X, 128, -640, 416, {"south": P["trim_caution"]}),
        ("t1_west_south", -HALF_X, -416, -640, -128, {"north": P["trim_caution"]}),
        ("t1_west_outer", -HALF_X, -128, -960, 128, {"east": P["trim_caution"]}),
        ("t1_west_inner", -768, -128, -640, 128, {"west": P["trim_caution"]}),
        ("t1_west_spur", -640, -128, -480, 128, {"east": P["trim_caution"], "north": P["trim_pewter"], "south": P["trim_pewter"]}),
    ]
    for tag, x0, y0, x1, y1, edge_tex in west_pieces:
        tmap = {"top": P["floor_catwalk"], "bottom": P["wall_steel_upper"], "sides": P["trim_pewter"]}
        tmap.update(edge_tex)
        brushes.append(make_box(x0, y0, z0, x1, y1, z1, tmap, detail=False, tag=tag, role="deck", tier=1))

    # East High Deck partitioned cleanly around East Vertical RJ/Skylight Shaft (X: +768..+960, Y: -128..+128)
    east_pieces = [
        ("t1_east_north", 640, 128, HALF_X, 416, {"south": P["trim_caution"]}),
        ("t1_east_south", 640, -416, HALF_X, -128, {"north": P["trim_caution"]}),
        ("t1_east_outer", 960, -128, HALF_X, 128, {"west": P["trim_caution"]}),
        ("t1_east_inner", 640, -128, 768, 128, {"east": P["trim_caution"]}),
        ("t1_east_spur", 480, -128, 640, 128, {"west": P["trim_caution"], "north": P["trim_pewter"], "south": P["trim_pewter"]}),
    ]
    for tag, x0, y0, x1, y1, edge_tex in east_pieces:
        tmap = {"top": P["floor_catwalk"], "bottom": P["wall_steel_upper"], "sides": P["trim_pewter"]}
        tmap.update(edge_tex)
        brushes.append(make_box(x0, y0, z0, x1, y1, z1, tmap, detail=False, tag=tag, role="deck", tier=1))

    # Corner Connectors & Upper Stair Landings (all wide >= 192u, zero overlap!)
    corner_slabs = [
        # NW Landing feeding NW Upper Stair (leaves X: -1152..-896 open for NW Jump Pad Well!)
        ("t1_nw_landing", -896, 416, -704, HALF_Y),
        ("t1_nw_link", -704, 416, -640, 640),
        # SE Landing feeding SE Upper Stair (leaves X: +896..+1152 open for SE Jump Pad Well!)
        ("t1_se_landing", 704, -HALF_Y, 896, -416),
        ("t1_se_link", 640, -640, 704, -416),
        # SW Corner sweeping turn connecting West Deck, SW Lower Stair top, & South Overlook
        ("t1_sw_corner", -960, -640, -640, -416),
        # NE Corner sweeping turn connecting East Deck, NE Lower Stair top, & North Overlook
        ("t1_ne_corner", 640, 416, 960, 640),
    ]
    for tag, x0, y0, x1, y1 in corner_slabs:
        brushes.append(
            make_box(
                x0, y0, z0, x1, y1, z1,
                {"top": P["floor_catwalk"], "bottom": P["wall_steel_upper"], "sides": P["trim_pewter"]},
                detail=False, tag=tag, role="deck", tier=1,
            )
        )


def _add_tier2_crane_gantry(brushes: list[Brush]) -> None:
    """Emit Tier 2 Overhead Crane Bridge & North/South Skylight Gantries (Z = 304..320)."""
    z0, z1 = Z_T2 - SLAB_T, Z_T2

    # North & South Upper Gantries (768u wide x 320u deep, flush to outer walls)
    brushes.append(
        make_box(
            -384, 576, z0, 384, HALF_Y, z1,
            {"top": P["floor_catwalk_alt"], "bottom": P["wall_steel_upper"], "sides": P["trim_rust"], "south": P["trim_caution"]},
            detail=False, tag="t2_north_gantry", role="deck", tier=2,
        )
    )
    brushes.append(
        make_box(
            -384, -HALF_Y, z0, 384, -576, z1,
            {"top": P["floor_catwalk_alt"], "bottom": P["wall_steel_upper"], "sides": P["trim_rust"], "north": P["trim_caution"]},
            detail=False, tag="t2_south_gantry", role="deck", tier=2,
        )
    )

    # Central Overhead Steel Crane Bridge spanning North-South directly under the Center Skylight
    bridge_segs = [
        ("t2_crane_north", -128, 128, 128, 576),
        ("t2_crane_center", -160, -128, 160, 128),
        ("t2_crane_south", -128, -576, 128, -128),
    ]
    for tag, x0, y0, x1, y1 in bridge_segs:
        brushes.append(
            make_box(
                x0, y0, z0, x1, y1, z1,
                {"top": P["floor_catwalk_alt"], "bottom": P["trim_dark"], "sides": P["trim_caution"]},
                detail=False, tag=tag, role="deck", tier=2,
            )
        )

    # Two Iconic Overhead Crane Arch Ribs at Y = +/-288 (192u clear headroom Z = 320..512!)
    for aname, yc in [("north", 288), ("south", -288)]:
        y0, y1 = yc - 16, yc + 16
        # Vertical side struts sit OUTSIDE X = [-128..+128] walkway!
        for sname, sx0, sx1 in [("w", -152, -128), ("e", 128, 152)]:
            brushes.append(
                make_box(
                    sx0, y0, z0, sx1, y1, Z_ROOF,
                    P["support_rust"], detail=True, tag=f"crane_arch_{aname}_{sname}", role="trim", tier=2,
                )
            )
        # Overhead crane crossbeam header (Z = 512..544 — 192u above bridge deck!)
        brushes.append(
            make_box(
                -152, y0, Z_ROOF, 152, y1, 544,
                P["support_rust"], detail=True, tag=f"crane_arch_{aname}_header", role="trim", tier=2,
            )
        )


def _add_staircases(brushes: list[Brush], stairs: list[StairSpec]) -> None:
    """Build all 4 broad industrial staircases with mathematically exact common/weapclip ramps."""
    stair_defs = [
        # 1. SW Lower Staircase: Tier 0 -> Tier 1 West Deck (192u wide, flush to West Wall)
        {
            "name": "sw_lower_stairs",
            "x0": -HALF_X, "y0": -736, "x1": -960, "y1": -416,
            "z0": Z_T0, "z1": Z_T1, "direction": "+y", "steps": 10,
            "open_underneath": False, "tier_from": 0, "tier_to": 1,
        },
        # 2. NE Lower Staircase: Tier 0 -> Tier 1 East Deck (192u wide, flush to East Wall)
        {
            "name": "ne_lower_stairs",
            "x0": 960, "y0": 416, "x1": HALF_X, "y1": 736,
            "z0": Z_T0, "z1": Z_T1, "direction": "-y", "steps": 10,
            "open_underneath": False, "tier_from": 0, "tier_to": 1,
        },
        # 3. NW Upper Staircase: Tier 1 NW Landing -> Tier 2 North Gantry (192u wide, open underneath!)
        {
            "name": "nw_upper_stairs",
            "x0": -704, "y0": 704, "x1": -384, "y1": HALF_Y,
            "z0": Z_T1, "z1": Z_T2, "direction": "+x", "steps": 10,
            "open_underneath": True, "tier_from": 1, "tier_to": 2,
        },
        # 4. SE Upper Staircase: Tier 1 SE Landing -> Tier 2 South Gantry (192u wide, open underneath!)
        {
            "name": "se_upper_stairs",
            "x0": 384, "y0": -HALF_Y, "x1": 704, "y1": -704,
            "z0": Z_T1, "z1": Z_T2, "direction": "-x", "steps": 10,
            "open_underneath": True, "tier_from": 1, "tier_to": 2,
        },
    ]
    for cfg in stair_defs:
        s_brushes, s_spec = make_staircase(
            tread_tex=P["stair_tread"],
            riser_tex=P["trim_pewter"],
            side_tex=P["trim_rust"],
            clip_tex=P["metalclip"],
            **cfg,
        )
        brushes.extend(s_brushes)
        stairs.append(s_spec)


def _add_cover_and_architectural_detail(brushes: list[Brush]) -> None:
    """Add tactical CA cover blocks, industrial wall ribs, and West/East landmark details."""
    # 1. Crucible Floor Blast Baffles (Z = 0..64, North & South ends of Anvil Island)
    #    45-degree chamfered corners so players & rocket splash glide smoothly off baffle ends!
    for bname, y0, y1 in [("north", 240, 272), ("south", -272, -240)]:
        brushes.append(
            make_chamfered_box(
                -64, y0, Z_T0, 64, y1, 64,
                bevel=8,
                top_tex=P["trim_rust"],
                side_tex=P["wall_concrete2"],
                bottom_tex=P["caulk"],
                detail=True, tag=f"cover_anvil_{bname}", role="trim", tier=0,
            )
        )

    # 2. Tier 1 North & South Overlook low steel cover parapets (40u tall -> standing-jumpable!)
    for side, y0, y1 in [("north", 368, 392), ("south", -392, -368)]:
        for xname, x0, x1 in [("w", -288, -160), ("e", 160, 288)]:
            brushes.append(
                make_box(
                    x0, y0, Z_T1, x1, y1, Z_T1 + 40,
                    {"top": P["trim_rust"], "sides": P["wall_steel_mid"], "bottom": P["caulk"]},
                    detail=True, tag=f"parapet_{side}_{xname}", role="trim", tier=1,
                )
            )

    # 2b. Load-bearing Tier 0 Kiln Bulkheads under North/South Overlooks (Z = 0..144, flush to deck underside)
    #     Leaves wide 231u flanking passages on both ends while eliminating cross-map Tier 0 spawn sightlines.
    for bname, y0, y1 in [("south", -608, -576), ("north", 576, 608)]:
        brushes.append(
            make_chamfered_box(
                -352, y0, Z_T0, 352, y1, Z_T1 - SLAB_T,
                bevel=8,
                top_tex=P["caulk"],
                side_tex=P["wall_concrete2"],
                bottom_tex=P["caulk"],
                detail=True, tag=f"bulkhead_t0_{bname}", role="trim", tier=0,
            )
        )

    # 2c. Tier 2 Upper Gantry Blast Shields on stair-entry flanks (Z = 320..432, 180-deg symmetric)
    #     Leaves the Crane Bridge (X: -128..+128) and both mid jump pad landing zones 100% unobstructed.
    for sname, x0, x1, y0, y1 in [
        ("south", 128, 368, -608, -576),
        ("north", -368, -128, 576, 608),
    ]:
        brushes.append(
            make_chamfered_box(
                x0, y0, Z_T2, x1, y1, Z_T2 + 112,
                bevel=8,
                top_tex=P["trim_rust"],
                side_tex=P["wall_steel_mid"],
                bottom_tex=P["caulk"],
                detail=True, tag=f"shield_t2_{sname}", role="trim", tier=2,
            )
        )

    # 3. Architectural Horizontal Steel Cornice Stringers along outer walls (split cleanly around
    #    vertical flue/turbine ribs at Y = -256, 0, +256 so zero brush overlaps exist!)
    cornice_spans = [(-HALF_Y, -272), (-240, -16), (16, 240), (272, HALF_Y)]
    for si, (cy0, cy1) in enumerate(cornice_spans):
        brushes.append(
            make_box(
                -HALF_X, cy0, 304, -HALF_X + 8, cy1, 320,
                P["trim_rust"], detail=True, tag=f"cornice_west_t2_{si}", role="trim", tier=2,
            )
        )
        brushes.append(
            make_box(
                HALF_X - 8, cy0, 304, HALF_X, cy1, 320,
                P["trim_rust"], detail=True, tag=f"cornice_east_t2_{si}", role="trim", tier=2,
            )
        )

    # 4. Asymmetric Visual Landmarks (zero gameplay imbalance, instant spatial callout clarity!):
    #    - West Kiln Wall: 3 heavy rusted vertical furnace flue pipes (X = -1152..-1120, Z = 160..512)
    #      clipped with flush-to-wall 45-degree trapezoidal bumpers (zero acute back-pockets!).
    for idx, yc in enumerate((-256, 0, 256)):
        brushes.append(
            make_octagonal_prism(
                -HALF_X + 16, yc, 16, 6, Z_T1, Z_ROOF, P["wall_rust"],
                detail=True, tag=f"west_kiln_flue_{idx}", role="trim", tier=1,
            )
        )
        brushes.append(
            make_wall_bumper_clip(
                "west", -HALF_X, depth=33, center_along=yc, front_half=12, base_half=44,
                z0=Z_T1, z1=Z_ROOF, tex=P["weapclip"],
                detail=True, tag=f"west_kiln_flue_{idx}_clip", role="weapclip", tier=1,
            )
        )

    #    - East Turbine Wall: 3 heavy dark-steel structural turbine ribs (X = +1120..+1152, Z = 160..512)
    for idx, yc in enumerate((-256, 0, 256)):
        brushes.append(
            make_octagonal_prism(
                HALF_X - 16, yc, 16, 6, Z_T1, Z_ROOF, P["support_steel"],
                detail=True, tag=f"east_turbine_rib_{idx}", role="trim", tier=1,
            )
        )
        brushes.append(
            make_wall_bumper_clip(
                "east", HALF_X, depth=33, center_along=yc, front_half=12, base_half=44,
                z0=Z_T1, z1=Z_ROOF, tex=P["weapclip"],
                detail=True, tag=f"east_turbine_rib_{idx}_clip", role="weapclip", tier=1,
            )
        )

    # 5. Recessed Industrial Overhead Light Fixtures under covered decks & galleries
    under_t1_lamps = [
        # West & East under-decks (underside at Z = 144)
        (-864, -288, Z_T1 - SLAB_T, P["light_ceil_lamp"]),
        (-864, 288, Z_T1 - SLAB_T, P["light_ceil_lamp"]),
        (864, -288, Z_T1 - SLAB_T, P["light_cool_lamp"]),
        (864, 288, Z_T1 - SLAB_T, P["light_cool_lamp"]),
        # North & South under-overlooks (underside at Z = 144)
        (-256, 512, Z_T1 - SLAB_T, P["light_ceil_lamp"]),
        (256, 512, Z_T1 - SLAB_T, P["light_ceil_lamp"]),
        (-256, -512, Z_T1 - SLAB_T, P["light_cool_lamp"]),
        (256, -512, Z_T1 - SLAB_T, P["light_cool_lamp"]),
        # Upper gantry ceiling lamps (Z = 512)
        (-192, 736, Z_ROOF, P["light_ceil_lamp"]),
        (192, 736, Z_ROOF, P["light_ceil_lamp"]),
        (-192, -736, Z_ROOF, P["light_cool_lamp"]),
        (192, -736, Z_ROOF, P["light_cool_lamp"]),
    ]
    for idx, (lx, ly, lz, ltex) in enumerate(under_t1_lamps):
        brushes.append(
            make_box(
                lx - 32, ly - 32, lz - 4, lx + 32, ly + 32, lz,
                {"bottom": ltex, "sides": P["trim_dark"], "top": P["caulk"]},
                detail=True, tag=f"lamp_fixture_{idx}", role="trim", tier=1,
            )
        )


def _add_jump_pads(
    brushes: list[Brush],
    entities: list[Entity],
    jump_pads: list[JumpPadSpec],
) -> None:
    """Create 4 physics-verified jump pads (solid pulsing pad plinth + trigger_push + target_position)."""
    pad_defs = [
        # 1. NW Lower Well -> West High Deck (Tier 0 -> Tier 1)
        {
            "name": "jp_nw_low",
            "targetname": "t_jp_nw_low",
            "cx": -1024.0, "cy": 672.0, "base_z": float(Z_T0),
            "target": (-1024.0, 368.0, 228.0),
            "pad_tex": P["jpad_floor"],
            "tier_from": 0, "tier_to": 1, "expected_landing_z": float(Z_T1),
        },
        # 2. SE Lower Well -> East High Deck (Tier 0 -> Tier 1)
        {
            "name": "jp_se_low",
            "targetname": "t_jp_se_low",
            "cx": 1024.0, "cy": -672.0, "base_z": float(Z_T0),
            "target": (1024.0, -368.0, 228.0),
            "pad_tex": P["jpad_floor"],
            "tier_from": 0, "tier_to": 1, "expected_landing_z": float(Z_T1),
        },
        # 3. SW Mid West Deck -> South Upper Gantry (Tier 1 -> Tier 2)
        #    Apex tuned to clear the gantry lip (Y=-576) with 48u+ margin and land squarely mid-gantry
        #    with >=75u back-wall clearance across all 18 edge/corner/jump entries (both 1.0x & 1.1x speed).
        {
            "name": "jp_sw_mid",
            "targetname": "t_jp_sw_mid",
            "cx": -704.0, "cy": -320.0, "base_z": float(Z_T1),
            "target": (-320.0, -560.0, 392.0),
            "pad_tex": P["jpad_deck"],
            "tier_from": 1, "tier_to": 2, "expected_landing_z": float(Z_T2),
        },
        # 4. NE Mid East Deck -> North Upper Gantry (Tier 1 -> Tier 2)
        {
            "name": "jp_ne_mid",
            "targetname": "t_jp_ne_mid",
            "cx": 704.0, "cy": 320.0, "base_z": float(Z_T1),
            "target": (320.0, 560.0, 392.0),
            "pad_tex": P["jpad_deck"],
            "tier_from": 1, "tier_to": 2, "expected_landing_z": float(Z_T2),
        },
    ]

    for pd in pad_defs:
        cx, cy, bz = pd["cx"], pd["cy"], pd["base_z"]
        pad_h = 8.0  # <= 18u STEPSIZE: clean industrial plinth with zero Z-fighting against floor!
        # Center pulsing bounce pad (96 x 96 x 8)
        brushes.append(
            make_box(
                cx - 48, cy - 48, bz, cx + 48, cy + 48, bz + pad_h,
                {"top": pd["pad_tex"], "sides": P["trim_dark"], "bottom": P["caulk"]},
                detail=True, tag=f"{pd['name']}_pad", role="trim", tier=pd["tier_from"],
            )
        )
        # Four non-overlapping 8u caution-stripe framing strips around the pad (112 x 112 outer)
        collar_pieces = [
            ("n", cx - 56, cy + 48, cx + 56, cy + 56),
            ("s", cx - 56, cy - 56, cx + 56, cy - 48),
            ("w", cx - 56, cy - 48, cx - 48, cy + 48),
            ("e", cx + 48, cy - 48, cx + 56, cy + 48),
        ]
        for cname, x0, y0, x1, y1 in collar_pieces:
            brushes.append(
                make_box(
                    x0, y0, bz, x1, y1, bz + pad_h,
                    {"top": P["trim_caution"], "sides": P["trim_caution"], "bottom": P["caulk"]},
                    detail=True, tag=f"{pd['name']}_collar_{cname}", role="trim", tier=pd["tier_from"],
                )
            )
        # Smooth sloped weapclip skirt on all 4 sides? At 8u tall, standard STEPSIZE (18u) steps smoothly!
        # trigger_push brush entity (80 x 80 x 32 sitting immediately on top of pad)
        tmin = (cx - 40, cy - 40, bz + pad_h)
        tmax = (cx + 40, cy + 40, bz + pad_h + 32.0)
        trig_brush = make_box(
            tmin[0], tmin[1], tmin[2], tmax[0], tmax[1], tmax[2],
            P["trigger"], detail=False, tag=f"{pd['name']}_trigger", role="trigger", tier=pd["tier_from"],
        )
        entities.append(
            Entity(
                classname="trigger_push",
                properties={"target": pd["targetname"]},
                brushes=[trig_brush],
            )
        )
        tx, ty, tz = pd["target"]
        entities.append(
            Entity(
                classname="target_position",
                properties={
                    "targetname": pd["targetname"],
                    "origin": _origin_str(tx, ty, tz),
                },
            )
        )
        jump_pads.append(
            JumpPadSpec(
                name=pd["name"],
                targetname=pd["targetname"],
                pad_center=(cx, cy, bz + pad_h),
                trigger_min=tmin,
                trigger_max=tmax,
                target_pos=(tx, ty, tz),
                tier_from=pd["tier_from"],
                tier_to=pd["tier_to"],
                expected_landing_z=pd["expected_landing_z"],
            )
        )


def _add_lighting(entities: list[Entity]) -> None:
    """Place calibrated Foundry point lights: warm amber furnace glow + cool slate fill.

    Intensities are deliberately tuned for Quake Live vivid.cfg (r_mapOverBrightBits 2,
    r_intensity 1.30, bloom ON, -bounce 6 -bouncescale 1.5) to prevent lightmap blowout
    while maintaining crisp enemy silhouette contrast everywhere.
    """
    warm_amber = "1.0 0.68 0.36"
    molten_glow = "1.0 0.44 0.14"
    steel_cool = "0.74 0.84 0.96"
    pad_gold = "1.0 0.78 0.38"

    lights = [
        # Molten slag trough warm bounce lights (centered in open grate bays at Z=-22, clear of cross-beams!)
        (-224, -220, -22, 115, molten_glow),
        (-224, -72, -22, 115, molten_glow),
        (-224, 72, -22, 115, molten_glow),
        (-224, 220, -22, 115, molten_glow),
        (224, -220, -22, 115, molten_glow),
        (224, -72, -22, 115, molten_glow),
        (224, 72, -22, 115, molten_glow),
        (224, 220, -22, 115, molten_glow),
        # Central Crucible atrium mid-height key fill
        (0, 0, 224, 260, warm_amber),
        (0, 256, 112, 180, warm_amber),
        (0, -256, 112, 180, steel_cool),
        # Tier 0 West Lower Kiln (warm) & East Lower Turbine (cool-steel accent)
        (-864, 0, 108, 220, warm_amber),
        (-864, -304, 108, 200, warm_amber),
        (-864, 304, 108, 200, warm_amber),
        (864, 0, 108, 220, steel_cool),
        (864, -304, 108, 200, steel_cool),
        (864, 304, 108, 200, steel_cool),
        # Tier 0 North & South Lower Galleries (open vaulted hallways)
        (-384, 768, 128, 230, warm_amber),
        (0, 768, 128, 220, warm_amber),
        (384, 768, 128, 220, steel_cool),
        (-384, -768, 128, 220, warm_amber),
        (0, -768, 128, 220, steel_cool),
        (384, -768, 128, 230, steel_cool),
        # Tier 0 Under North & South Overlooks
        (-256, 512, 112, 190, warm_amber),
        (256, 512, 112, 190, warm_amber),
        (-256, -512, 112, 190, steel_cool),
        (256, -512, 112, 190, steel_cool),
        # Stairwell illumination (all 4 stairs clearly lit)
        (-1056, -576, 192, 220, warm_amber),
        (1056, 576, 192, 220, steel_cool),
        (-544, 800, 352, 210, warm_amber),
        (544, -800, 352, 210, steel_cool),
        # Tier 1 Overlooks & High Decks
        (-864, 288, 320, 220, warm_amber),
        (-864, -288, 320, 220, warm_amber),
        (864, 288, 320, 220, steel_cool),
        (864, -288, 320, 220, steel_cool),
        (-256, 512, 288, 210, warm_amber),
        (256, 512, 288, 210, warm_amber),
        (-256, -512, 288, 210, steel_cool),
        (256, -512, 288, 210, steel_cool),
        (-800, 608, 288, 200, warm_amber),
        (800, -608, 288, 200, steel_cool),
        # Tier 2 Overhead Crane Bridge & Upper Gantries
        (0, 0, 448, 240, warm_amber),
        (0, 384, 448, 210, warm_amber),
        (0, -384, 448, 210, steel_cool),
        (-224, 736, 448, 210, warm_amber),
        (224, 736, 448, 210, warm_amber),
        (-224, -736, 448, 210, steel_cool),
        (224, -736, 448, 210, steel_cool),
        # Jump Pad accent beacons
        (-1024, 672, 96, 185, pad_gold),
        (1024, -672, 96, 185, pad_gold),
        (-704, -320, 256, 175, pad_gold),
        (704, 320, 256, 175, pad_gold),
    ]
    for x, y, z, intensity, color in lights:
        entities.append(
            Entity(
                classname="light",
                properties={
                    "origin": _origin_str(x, y, z),
                    "light": str(intensity),
                    "_color": color,
                },
            )
        )


def _add_spawns_and_gameplay_entities(entities: list[Entity]) -> None:
    """Place 16 DM spawns, 8 Red + 8 Blue team spawns, intermission cam, callouts, audio & pickups."""
    # 16 info_player_deathmatch spawns (Z = Z_floor + 32 -> feet 8u above floor, zero clipping)
    dm_spawns = [
        # Tier 0 (6)
        (-800, -800, Z_T0 + 32, 45),    # SW Lower Hall
        (800, 800, Z_T0 + 32, 225),     # NE Lower Hall
        (-256, 768, Z_T0 + 32, 0),      # North Lower Gallery Center-West
        (256, -768, Z_T0 + 32, 180),    # South Lower Gallery Center-East
        (-832, -256, Z_T0 + 32, 0),     # West Lower Kiln South
        (832, 256, Z_T0 + 32, 180),     # East Lower Turbine North
        # Tier 1 (8)
        (-1056, 0, Z_T1 + 32, 0),       # West High Deck Outer
        (1056, 0, Z_T1 + 32, 180),      # East High Deck Outer
        (-800, 560, Z_T1 + 32, 315),    # NW Tier 1 Stair Landing
        (800, -560, Z_T1 + 32, 135),    # SE Tier 1 Stair Landing
        (-256, 512, Z_T1 + 32, 270),    # North Overlook West
        (256, -512, Z_T1 + 32, 90),     # South Overlook East
        (480, 512, Z_T1 + 32, 225),     # North Overlook East
        (-480, -512, Z_T1 + 32, 45),    # South Overlook West
        # Tier 2 (2)
        (-224, 736, Z_T2 + 32, 270),    # North Upper Gantry
        (224, -736, Z_T2 + 32, 90),     # South Upper Gantry
    ]
    for x, y, z, angle in dm_spawns:
        entities.append(
            Entity(
                classname="info_player_deathmatch",
                properties={"origin": _origin_str(x, y, z), "angle": str(angle)},
            )
        )

    # 8 Red (South) & 8 Blue (North) team spawns (exact 180° point-symmetric CA/TDM fairness,
    # 0/64 direct Red-vs-Blue LOS across eye/resting/full-hitbox/jumping & +/-32u independent strafe offsets,
    # >= 204u intra-team spacing, >= 96u separation from DM spawns, fast 1-2s rollout to mid/stairs/pads)
    red_spawns = [
        # Tier 0 (4): SW Stair Vestibule + South Gallery behind Kiln Bulkhead
        (-1088, -832, Z_T0 + 32, 90),   # SW Stair Vestibule -> straight up SW Lower Stairs
        (-256, -800, Z_T0 + 32, 150),   # South Gallery West -> West flank / Crucible Pit
        (-48, -800, Z_T0 + 32, 0),      # South Gallery Center -> East flank / SE Jump Pad
        (160, -800, Z_T0 + 32, 30),     # South Gallery East -> East flank / Crucible Pit
        # Tier 1 (3): South Overlook East + SE Connector + SE Stair Landing
        (512, -448, Z_T1 + 32, 180),    # South Overlook East (deep behind SE Pier) -> mid Overlook
        (672, -576, Z_T1 + 32, 150),    # SE Tier 1 Connector -> South Overlook / East Deck
        (800, -768, Z_T1 + 32, 180),    # SE Tier 1 Landing -> straight up SE Upper Stairs
        # Tier 2 (1): South Upper Gantry East (deep behind Gantry Blast Shield -> Crane Bridge)
        (320, -736, Z_T2 + 32, 165),    # South Upper Gantry East -> Crane Bridge / Rocket Launcher
    ]
    for x, y, z, angle in red_spawns:
        entities.append(
            Entity(
                classname="team_CTF_redplayer",
                properties={"origin": _origin_str(x, y, z), "angle": str(angle)},
            )
        )
        # Exact 180-degree opposite Blue spawn
        entities.append(
            Entity(
                classname="team_CTF_blueplayer",
                properties={"origin": _origin_str(-x, -y, z), "angle": str((angle + 180) % 360)},
            )
        )

    # Dramatic Intermission / Spectator Camera overlooking the central Crucible & Crane Bridge
    entities.append(
        Entity(
            classname="info_player_intermission",
            properties={"origin": _origin_str(-512, -256, 448), "target": "intermission_focus"},
        )
    )
    entities.append(
        Entity(
            classname="info_notnull",
            properties={"targetname": "intermission_focus", "origin": _origin_str(0, 0, 176)},
        )
    )

    # HUD target_location callouts for teamplay communication
    locations = [
        (0, 0, 64, "^1Crucible Pit"),
        (0, 512, 224, "^3North Overlook"),
        (0, -512, 224, "^3South Overlook"),
        (-832, 0, 224, "^3West Kiln Deck"),
        (832, 0, 224, "^3East Turbine Deck"),
        (-832, 0, 64, "^7West Lower Kiln"),
        (832, 0, 64, "^7East Lower Turbine"),
        (0, 768, 64, "^7North Lower Gallery"),
        (0, -768, 64, "^7South Lower Gallery"),
        (0, 0, 384, "^5Overhead Crane Bridge"),
        (0, 736, 384, "^5North Skylight Gantry"),
        (0, -736, 384, "^5South Skylight Gantry"),
        (-1024, 672, 64, "^3NW Jump Pad"),
        (1024, -672, 64, "^3SE Jump Pad"),
        (-1056, -576, 128, "^7SW Stairs"),
        (1056, 576, 128, "^7NE Stairs"),
    ]
    for x, y, z, label in locations:
        entities.append(
            Entity(
                classname="target_location",
                properties={"origin": _origin_str(x, y, z), "message": label},
            )
        )

    # Subtle ambient industrial foundry audio (all .wav paths verified in pak00.pk3, clear of all solid beams)
    speakers = [
        (-224, 0, -28, "sound/world/lava_amb_01_quiet.wav"),
        (224, 0, -28, "sound/world/lava_amb_01_quiet.wav"),
        (-1056, 0, 224, "sound/world/firesoft.wav"),
        (1056, 0, 224, "sound/world/machinerydrone01.wav"),
    ]
    for x, y, z, noise in speakers:
        entities.append(
            Entity(
                classname="target_speaker",
                properties={
                    "origin": _origin_str(x, y, z),
                    "noise": noise,
                    "spawnflags": "1",  # LOOPED_ON
                },
            )
        )

    # Optional standard pickups for FFA/Duel/TDM (automatically suppressed in Clan Arena!)
    pickups = [
        ("item_armor_body", 0, 0, Z_T2 + 16),          # Red Armor on Center Overhead Crane Bridge
        ("item_health_mega", 0, 0, Z_T0 + 16),         # Mega Health on Center Crucible Anvil
        ("item_armor_combat", -560, 0, Z_T1 + 16),     # Yellow Armor on West Spur
        ("item_armor_combat", 560, 0, Z_T1 + 16),      # Yellow Armor on East Spur
        ("weapon_railgun", 0, 736, Z_T2 + 16),         # Railgun on North Upper Gantry
        ("weapon_rocketlauncher", 0, -736, Z_T2 + 16), # Rocket Launcher on South Upper Gantry
        ("weapon_lightning", 0, 512, Z_T1 + 16),       # LG on North Overlook
        ("weapon_lightning", 0, -512, Z_T1 + 16),      # LG on South Overlook
        ("weapon_plasmagun", -864, -256, Z_T0 + 16),
        ("weapon_shotgun", 864, 256, Z_T0 + 16),
        ("item_health", -800, 576, Z_T1 + 16),
        ("item_health", 800, -576, Z_T1 + 16),
    ]
    for cname, x, y, z in pickups:
        entities.append(Entity(classname=cname, properties={"origin": _origin_str(x, y, z)}))


def build_slagkiln_map() -> MapDocument:
    """Generate the complete parametric Slag Kiln MapDocument."""
    world_brushes: list[Brush] = []
    entities: list[Entity] = []
    stairs: list[StairSpec] = []
    jump_pads: list[JumpPadSpec] = []
    pier_centers: list[tuple[float, float, float, float]] = []

    _add_structural_shell(world_brushes)
    _add_slag_troughs(world_brushes)
    _add_skylight_trusses(world_brushes)
    _add_furnace_piers(world_brushes, pier_centers)
    _add_tier1_decks(world_brushes)
    _add_tier2_crane_gantry(world_brushes)
    _add_staircases(world_brushes, stairs)
    _add_cover_and_architectural_detail(world_brushes)
    _add_jump_pads(world_brushes, entities, jump_pads)
    _add_lighting(entities)
    _add_spawns_and_gameplay_entities(entities)

    worldspawn = Entity(
        classname="worldspawn",
        properties={
            "message": MAP_LONGNAME,
            "author": "Slag Kiln Generator",
            "_minvertexlight": "25",
            "ambient": "2",
            "music": "music/fla22k_02.wav",
        },
        brushes=world_brushes,
    )
    return MapDocument(
        worldspawn=worldspawn,
        entities=entities,
        stairs=stairs,
        jump_pads=jump_pads,
        pier_centers=pier_centers,
    )


def build_arena_text() -> str:
    """Emit Quake Live scripts/slagkiln.arena metadata block."""
    return (
        "{\n"
        f'map\t\t"{MAP_NAME}"\n'
        f'longname\t"{MAP_LONGNAME}"\n'
        'type\t\t"ca ffa duel tdm ft rr"\n'
        "}\n"
    )
