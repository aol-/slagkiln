"""Command-line interface for generating, compiling, validating, and deploying Slag Kiln."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .compiler import (
    compile_bsp_and_aas,
    deploy_to_quakelive,
    package_pk3,
    write_map_sources,
)
from .config import ProjectConfig
from .layout import build_slagkiln_map
from .levelshot import generate_levelshots
from .schematics import generate_all_schematics
from .validator import CheckResult, validate_compiled_artifacts, validate_map_document


def _print_checks(results: list[CheckResult]) -> bool:
    all_ok = True
    for r in results:
        tag = "PASS" if r.passed else "FAIL"
        print(f"  [{tag}] {r.name:28s} — {r.summary}")
        for d in r.details:
            print(f"         {d}")
        if not r.passed:
            all_ok = False
    return all_ok


def _add_common_options(parser: argparse.ArgumentParser, *, suppress_defaults: bool = False) -> None:
    d_none = argparse.SUPPRESS if suppress_defaults else None
    d_false = argparse.SUPPRESS if suppress_defaults else False
    parser.add_argument("--ql-dir", type=Path, default=d_none, help="Quake Live install directory (env: QL_DIR)")
    parser.add_argument("--steam-id", type=str, default=d_none, help="Steam64 profile ID for loose dev deploy (env: QL_STEAM_ID)")
    parser.add_argument("--workshop-dir", type=Path, default=d_none, help="Steam Workshop 282440 directory (env: QL_WORKSHOP_DIR)")
    parser.add_argument("--nrc-bin-dir", type=Path, default=d_none, help="NetRadiant-Custom bin dir with q3map2 & mbspc (env: NRC_BIN_DIR)")
    parser.add_argument("--build-dir", type=Path, default=d_none, help="Output build directory (default: ./build)")
    parser.add_argument("--fast-light", action="store_true", default=d_false, help="Use fast draft lighting instead of full Stage 3 bounce/AO lighting")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="slagkiln",
        description="Slag Kiln — Parametric Quake Live Clan Arena Map Generator & Build Pipeline",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    _add_common_options(p, suppress_defaults=False)

    # Subparser parent uses SUPPRESS defaults so flags work both before AND after the subcommand
    sub_common = argparse.ArgumentParser(add_help=False)
    _add_common_options(sub_common, suppress_defaults=True)

    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("generate", parents=[sub_common], help="Generate .map, .shader, shaderlist.txt, and .arena sources")
    sub.add_parser("schematics", parents=[sub_common], help="Render 2D multi-tier floorplan & elevation cross-section PNGs")
    sub.add_parser("build", parents=[sub_common], help="Generate sources, levelshots, compile BSP/VIS/LIGHT/AAS, and package .pk3")
    sub.add_parser("validate", parents=[sub_common], help="Run full automated geometry, physics, asset, BSP, AAS & PK3 verification")
    sub.add_parser("deploy", parents=[sub_common], help="Deploy loose files to <SteamID>/baseq3/ and .pk3 to <QL_DIR>/baseq3/")
    sub.add_parser("all", parents=[sub_common], help="Run full pipeline: generate -> schematics -> build -> validate -> deploy")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = ProjectConfig.resolve(
        build_dir=args.build_dir,
        ql_dir=args.ql_dir,
        steam_id=args.steam_id,
        workshop_dir=args.workshop_dir,
        nrc_bin_dir=args.nrc_bin_dir,
    )
    cmd = args.command
    doc = build_slagkiln_map()

    if cmd in ("generate", "build", "all"):
        write_map_sources(doc, cfg)
        print(f"Wrote map sources to {cfg.vfs_baseq3}")
        print(f"  Brushes: {len(list(doc.all_brushes()))} | Entities: {len(doc.entities)} | Stairs: {len(doc.stairs)} | JumpPads: {len(doc.jump_pads)}")

    if cmd in ("schematics", "all"):
        fp, el = generate_all_schematics(doc, cfg.schematics_dir)
        print(f"Rendered blueprints:\n  {fp}\n  {el}")

    if cmd in ("build", "all"):
        print("Validating map document before compile...")
        pre_ok = _print_checks(validate_map_document(doc, cfg))
        if not pre_ok:
            print("Aborting build due to pre-compile validation failures.", file=sys.stderr)
            return 1

        full_ls, prev_ls = generate_levelshots(doc, cfg)
        print(f"Generated levelshots:\n  {full_ls}\n  {prev_ls}")

        print(f"Compiling with q3map2 ({cfg.q3map2_path}) and mbspc ({cfg.mbspc_path})...")
        stages = compile_bsp_and_aas(cfg, fast_light=args.fast_light)
        for st in stages:
            print(f"  [{st.stage}] completed cleanly (rc={st.returncode})")

        pk3 = package_pk3(cfg)
        print(f"Packaged PK3: {pk3} ({pk3.stat().st_size:,} bytes)")

    if cmd in ("validate", "all"):
        print("Running full verification suite...")
        doc_checks = validate_map_document(doc, cfg)
        art_checks = validate_compiled_artifacts(cfg)
        ok = _print_checks(doc_checks + art_checks)
        if not ok:
            return 1

    if cmd in ("deploy", "all"):
        try:
            deployed = deploy_to_quakelive(cfg)
        except FileNotFoundError as exc:
            print(f"Deploy failed: {exc}", file=sys.stderr)
            return 1
        print("Deployed to Quake Live:")
        for p in deployed["pk3"]:
            print(f"  [PK3  ] {p}")
        for p in deployed["loose"]:
            print(f"  [LOOSE] {p}")
        if not deployed["loose"]:
            print("  [NOTE ] Loose dev deploy skipped (no <Steam64ID>/baseq3 profile detected; pass --steam-id to enable).")
        print(f"\nLaunch in Quake Live console:\n  /sv_pure 0; devmap {cfg.map_name} ca\n  (or under sv_pure 1: /map {cfg.map_name} ca)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
