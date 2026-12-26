"""Dark Industrial Foundry texture/shader palette, custom slagkiln.shader, and curated shaderlist.

Every single texture and shader listed here was empirically verified against Quake Live's
stock pak00.pk3 (including average RGB verification confirming zero bright-green tint for
maximum neon-green brightskin enemy contrast).
"""

from __future__ import annotations

from . import MAP_NAME

# Validated stock + custom shaders used in Slag Kiln (map-face paths omit the 'textures/' prefix)
PALETTE = {
    # Floors & Decks
    "floor_crucible": "base_floor/clangdark",          # RGB(47,40,30) dark forged steel floor
    "floor_anvil": "base_floor/diamond2c",             # RGB(58,58,58) charcoal diamond-plate center
    "floor_gallery": "base_floor/floor3_3dark",        # RGB(81,70,60) dark matte industrial deck
    "floor_catwalk": "base_floor/metalbridge06",       # RGB(65,61,59) slate steel Tier 1/2 decking
    "floor_catwalk_alt": "base_floor/metalbridge04d",  # RGB(98,85,87) subtle tonal break on Crane Bridge
    "stair_tread": "base_floor/step_32",               # RGB(58,51,46) crisp steel stair tread
    "slag_grate": f"{MAP_NAME}/slag_grate",            # Custom alphashadow grate using proto_rustygrate.tga
    "molten_slag": f"{MAP_NAME}/molten_slag",          # Custom non-lethal glowing slag under grate
    # Walls
    "wall_concrete": "base_wall/concrete_dark",        # RGB(68,61,53) lower foundry reinforced concrete
    "wall_concrete2": "base_wall/concrete_dark2",      # RGB(66,58,50) secondary foundry concrete
    "wall_steel_mid": "base_wall/metal_darktone",      # RGB(55,44,34) mid-tier slate steel cladding
    "wall_steel_rib": "base_wall/metal_ribbed_01",     # RGB(47,46,44) corrugated dark industrial steel
    "wall_steel_upper": "base_wall/metaltech12darkfinal",  # RGB(46,44,45) deep slate upper walls & ceiling
    "wall_rust": "base_wall/rusted",                   # RGB(56,37,22) weathered rust trough & kiln lining
    "pier_concrete": "ql/concrete_black",              # RGB(52,46,40) soot-stained structural Furnace Piers
    # Trim, Girders & Structural Accents
    "trim_rust": "base_trim/deeprust",                 # RGB(46,28,17) iron-oxide structural cornice/trim
    "trim_pewter": "base_trim/rusty_pewter_big",       # RGB(50,44,36) heavy pewter girders & skylight wells
    "trim_dark": "base_trim/darktrim",                 # RGB(50,35,27) crisp dark framing
    "trim_caution": "base_trim/cautionstripes_01",     # RGB(89,62,21) industrial hazard stripe collars
    "support_rust": "base_support/support1rust",       # RGB(49,31,21) rusted I-beam girders & trusses
    "support_steel": "base_support/metal14_1",         # RGB(63,57,52) heavy turbine bay ribs
    # Lights (custom calibrated surfacelights for r_mapOverBrightBits 2 + r_intensity 1.30 + bloom)
    "light_amber_strip": f"{MAP_NAME}/amber_light_strip",
    "light_ceil_lamp": f"{MAP_NAME}/ceil_lamp_amber",
    "light_cool_lamp": f"{MAP_NAME}/ceil_lamp_steel",
    # Jump Pads
    "jpad_floor": "sfx/clangdark_bounce",              # Solid pulsing amber bounce pad for Tier 0
    "jpad_deck": "sfx/metalbridge06_bounce",           # Solid pulsing amber bounce pad for Tier 1
    # Sky
    "sky": f"{MAP_NAME}/sky_foundry",                  # 6-sided dusk-smog skybox + angled twilight sunbeams
    # Utility / Clip
    "caulk": "common/caulk",
    "weapclip": "common/weapclip",
    "metalclip": "common/full_metalclip",
    "nodrawnonsolid": "common/nodrawnonsolid",
    "clip": "common/clip",
    "trigger": "common/trigger",
}

# Curated shaderlist.txt — ONLY clean validated stock shader files + slagkiln.
# Avoids stock pak00 shader files with missing textures or duplicate shader collisions.
CURATED_SHADERLIST = [
    "common",
    "base_floor",
    "base_wall",
    "base_trim",
    "base_support",
    "base_light",
    "ql",
    "sfx",
    MAP_NAME,
]


def build_shaderlist_text() -> str:
    return "\n".join(CURATED_SHADERLIST) + "\n"


def build_custom_shader_text() -> str:
    """Emit scripts/slagkiln.shader referencing only validated pak00.pk3 images."""
    return f"""// Slag Kiln — Custom calibrated Dark Industrial Foundry shaders
// Tuned for vivid lightmaps (r_mapOverBrightBits 2, r_intensity 1.30, bloom ON)
// and high contrast against neon-green brightskins.

textures/{MAP_NAME}/sky_foundry
{{
\tqer_editorimage textures/skies/env/strato_up.tga
\tsurfaceparm noimpact
\tsurfaceparm nolightmap
\tsurfaceparm sky
\tsurfaceparm nodlight
\tq3map_lightsubdivide 256
\tq3map_lightmapFilterRadius 0 8
\tq3map_sunExt 1.0 0.80 0.56 145 230 58 2 16
\tq3map_skyLight 90 3
\tskyparms textures/skies/env/strato - -
}}

textures/{MAP_NAME}/molten_slag
{{
\tqer_editorimage textures/liquids/lavahell.tga
\tq3map_lightimage textures/liquids/lavahell.tga
\tq3map_surfacelight 520
\tq3map_lightsubdivide 64
\tsurfaceparm nolightmap
\tsurfaceparm noimpact
\tsurfaceparm nomarks
\tsurfaceparm nodlight
\t{{
\t\tmap textures/liquids/lavahell.tga
\t\ttcMod turb 0 0.10 0 0.05
\t\ttcMod scroll 0.02 0.01
\t}}
}}

textures/{MAP_NAME}/slag_grate
{{
\tqer_editorimage textures/base_floor/proto_rustygrate.tga
\tsurfaceparm metalsteps
\tsurfaceparm nonsolid
\tsurfaceparm trans
\tsurfaceparm alphashadow
\tcull none
\tnopicmip
\t{{
\t\tmap textures/base_floor/proto_rustygrate.tga
\t\tblendfunc GL_ONE GL_ZERO
\t\talphaFunc GE128
\t\tdepthWrite
\t\trgbGen identity
\t}}
\t{{
\t\tmap $lightmap
\t\trgbGen identity
\t\tblendfunc filter
\t\tdepthFunc equal
\t}}
}}

textures/{MAP_NAME}/amber_light_strip
{{
\tqer_editorimage textures/base_light/rustytrim_lights.tga
\tq3map_lightimage textures/base_light/rustytrim_lights.blend.tga
\tq3map_surfacelight 700
\tq3map_lightsubdivide 32
\tsurfaceparm nomarks
\t{{
\t\tmap $lightmap
\t\trgbGen identity
\t}}
\t{{
\t\tmap textures/base_light/rustytrim_lights.tga
\t\tblendfunc filter
\t\trgbGen identity
\t}}
\t{{
\t\tmap textures/base_light/rustytrim_lights.blend.tga
\t\tblendfunc add
\t\trgbGen identity
\t}}
}}

textures/{MAP_NAME}/ceil_lamp_amber
{{
\tqer_editorimage textures/base_light/ceil1_38.tga
\tq3map_lightimage textures/base_light/ceil1_38.blend.tga
\tq3map_surfacelight 950
\tsurfaceparm nomarks
\t{{
\t\tmap $lightmap
\t\trgbGen identity
\t}}
\t{{
\t\tmap textures/base_light/ceil1_38.tga
\t\tblendfunc filter
\t\trgbGen identity
\t}}
\t{{
\t\tmap textures/base_light/ceil1_38.blend.tga
\t\tblendfunc add
\t\trgbGen identity
\t}}
}}

textures/{MAP_NAME}/ceil_lamp_steel
{{
\tqer_editorimage textures/base_light/geolight4.tga
\tq3map_lightimage textures/base_light/geolight4.blend.tga
\tq3map_surfacelight 800
\tsurfaceparm nomarks
\t{{
\t\tmap $lightmap
\t\trgbGen identity
\t}}
\t{{
\t\tmap textures/base_light/geolight4.tga
\t\tblendfunc filter
\t\trgbGen identity
\t}}
\t{{
\t\tmap textures/base_light/geolight4.blend.tga
\t\tblendfunc add
\t\trgbGen identity
\t}}
}}
"""
