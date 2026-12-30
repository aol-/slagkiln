# Slag Kiln (`slagkiln`) — Quake Live Clan Arena Map & Parametric Build Pipeline

**Slag Kiln** is a ground-up, original **Quake Live Clan Arena** map set in a **Dark Industrial Foundry**, generated and compiled via a parametric Python CSG pipeline + **NetRadiant-Custom** (`q3map2` / `mbspc`).

## Design Highlights

- **Primary Mode**: Clan Arena (`ca`), with full spawn, bot navigation (`.aas`), and pickup support for `ffa`, `duel`, `tdm`, `ft`, and `rr`.
- **Theme & Visual Clarity**: Dark slate steel, charcoal foundry concrete, iron-oxide rust trim, and warm molten-amber slag glow under flush-clipped iron grates, crowned by 3 recessed cathedral skylights (`textures/skies/env/strato` + raking twilight sunbeams). Zero bright-green surfaces so neon-green enemy brightskins (`0x00FF00`) pop instantaneously across every sightline.
- **Scale & Verticality (~Campgrounds / Bloodrun scale)**: `2304 × 1792 × 576u` across **3 interconnected tiers** (`Z = 0 / 160 / 320`, roof `Z = 512`, skylight vaults `Z = 576`):
  - **Tier 0 (`Z = 0`)**: Central Crucible Pit & Anvil Island flanked by recessed glowing molten slag troughs, plus wide `192u–256u` West Kiln, East Turbine, and North/South Lower Galleries (`144u` min headroom under decks).
  - **Tier 1 (`Z = 160`, `+1 single RJ`)**: Continuous Mid Foundry Ring — North & South Overlooks with jumpable low steel cover parapets, West & East High Decks with open `192 × 256u` vertical RJ/skylight shafts, and Atrium Spurs.
  - **Tier 2 (`Z = 320`, `+2 single RJs`)**: Overhead Steel Crane Bridge (`256u` wide, `256u` skylight vault headroom) linking North & South Upper Skylight Gantries.
- **Zero Splash-Eating Stairs or Pillars**:
  - All 4 broad `192u`-wide industrial staircases (`10 × 16u` steps, `26.6°` slope) are shielded by exact nose-tangent continuous `common/full_metalclip` ramps (using parallel sloped slabs on open-underneath upper stairs so the space underneath stays 100% unobstructed, with authentic metallic stair footsteps).
  - All 4 octagonal Furnace Piers, 4 under-deck support columns, and all 6 West/East wall flue ribs are flush-clipped with `common/weapclip` (using 45° flush-to-wall trapezoidal bumpers on wall flues), and both central iron slag grates use seamless `common/full_metalclip` sheets so rockets never snag seams or lose splash damage.
- **4 Physics-Verified Jump Pads**:
  - `jp_nw_low` / `jp_se_low`: Tier 0 corner wells → Tier 1 West/East High Decks.
  - `jp_sw_mid` / `jp_ne_mid`: Tier 1 High Decks → Tier 2 South/North Upper Gantries.
  - Verified against exact Quake III/QL ballistic gravity (`800 u/s²`) and `30×30×56` player AABB collision checks, and solved natively by `mbspc` bot AI (`4 jump pad` + `27 rocket jump` reachabilities).
- **Deterministic Seed Replay Manifest, Connectivity Graph Analyzer & Hardened Validator/Levelshots (`v1.1.0`)**:
  - **Deterministic Seed Replay Manifest (`replay_manifest.json`)**: `generate --seed <N>` and `manifest [--seed <N>] [--out <path>] [--verify <manifest.json>] [--json]` compute canonical order-independent `geometry_sha256`, per-source SHA-256 checksums, replay IDs, and compiled artifact digests with atomic `fsync` writes and tamper detection.
  - **Connectivity & Reachability Graph Analyzer (`--analyze [--json]` / `analyze [--json]`)**: Builds a directed multi-tier navigation graph across all spawns, pickups, callout hubs, staircases, ballistic jump pads, and drop-down shafts; verifies Tarjan strong connectivity (1 SCC, 0 dead ends, 0 unreachable pairs), computes graph diameter and choke-point centrality, and cross-checks compiled `aas.log` bot routes.
  - **Validator & Levelshot Hardening**: Stacked gameplay entity detection, BSP lump-bounds validation, malformed JPEG SOF segment guard, `validate --json`, dynamic levelshot metadata headers with corner framing ticks, and atomic JPEG levelshot conversion with immediate `1920x1080` / `256x256` dimension verification.

## Quick Start

### Prerequisites
- Quake Live installed via Steam (auto-detected or set `--ql-dir` / `QL_DIR`)
- NetRadiant-Custom (`q3map2` & `mbspc`, auto-detected in `~/.local/opt/netradiant-custom` or set `--nrc-bin-dir` / `NRC_BIN_DIR`)
- Python 3.11+ with `pycairo` and `ffmpeg` (for 2D blueprint PNGs and JPEG levelshots)

### Build, Analyze, Manifest & Deploy

```bash
# Connectivity & reachability graph analysis (human-readable or JSON)
python3 slagkiln_cli.py --analyze --json

# Generate deterministic sources + replay_manifest.json and verify replay integrity
python3 slagkiln_cli.py generate --seed 1337
python3 slagkiln_cli.py manifest --verify build/replay_manifest.json --json

# Machine-readable validation report
python3 slagkiln_cli.py validate --json

# Run the complete pipeline: generate -> schematics -> compile (BSP/VIS/LIGHT/AAS) -> PK3 -> validate -> deploy
python3 slagkiln_cli.py all

# Fast draft lighting pass for rapid layout iteration
python3 slagkiln_cli.py build --fast-light
```

### Launch in Quake Live

Open the in-game console (`~`):

```text
/sv_pure 0; devmap slagkiln ca
```

Or under `sv_pure 1` (loading the deployed `<Quake Live>/baseq3/slagkiln.pk3`):

```text
/map slagkiln ca
```

To test bots in Clan Arena or FFA:

```text
/addbot sarge 4
```

## Running Automated Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

Licensed under `GPL-3.0-or-later`. See [LICENSE](LICENSE).
