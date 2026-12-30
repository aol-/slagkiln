"""Command-line interface for generating, compiling, analyzing, validating, and deploying Slag Kiln."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .analyzer import analyze_connectivity_graph, format_analysis_report
from .compiler import (
    compile_bsp_and_aas,
    deploy_to_quakelive,
    package_pk3,
    write_map_sources,
)
from .config import ProjectConfig
from .layout import build_slagkiln_map
from .levelshot import generate_levelshots
from .manifest import build_replay_manifest, verify_replay_manifest, write_replay_manifest_atomic
from .schematics import generate_all_schematics
from .validator import CheckResult, checks_to_dict, validate_compiled_artifacts, validate_map_document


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
    d_seed = argparse.SUPPRESS if suppress_defaults else 0
    parser.add_argument("--ql-dir", type=Path, default=d_none, help="Quake Live install directory (env: QL_DIR)")
    parser.add_argument("--steam-id", type=str, default=d_none, help="Steam64 profile ID for loose dev deploy (env: QL_STEAM_ID)")
    parser.add_argument("--workshop-dir", type=Path, default=d_none, help="Steam Workshop 282440 directory (env: QL_WORKSHOP_DIR)")
    parser.add_argument("--nrc-bin-dir", type=Path, default=d_none, help="NetRadiant-Custom bin dir with q3map2 & mbspc (env: NRC_BIN_DIR)")
    parser.add_argument("--build-dir", type=Path, default=d_none, help="Output build directory (default: ./build)")
    parser.add_argument("--fast-light", action="store_true", default=d_false, help="Use fast draft lighting instead of full Stage 3 bounce/AO lighting")
    parser.add_argument("--seed", type=int, default=d_seed, help="Deterministic replay seed recorded in replay_manifest.json (default: 0)")
    parser.add_argument("--json", action="store_true", dest="as_json", default=d_false, help="Emit machine-readable JSON for analyze, manifest, or validate")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="slagkiln",
        description="Slag Kiln — Parametric Quake Live Clan Arena Map Generator & Build Pipeline",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--analyze", action="store_true", help="Run arena connectivity & reachability graph analyzer and exit")
    _add_common_options(p, suppress_defaults=False)

    # Subparser parent uses SUPPRESS defaults so flags work both before AND after the subcommand
    sub_common = argparse.ArgumentParser(add_help=False)
    _add_common_options(sub_common, suppress_defaults=True)

    sub = p.add_subparsers(dest="command", required=False)
    sub.add_parser("generate", parents=[sub_common], help="Generate .map, .shader, shaderlist.txt, .arena, and replay_manifest.json")
    sub.add_parser("schematics", parents=[sub_common], help="Render 2D multi-tier floorplan & elevation cross-section PNGs")
    sub.add_parser("build", parents=[sub_common], help="Generate sources, levelshots, compile BSP/VIS/LIGHT/AAS, and package .pk3")
    sub.add_parser("validate", parents=[sub_common], help="Run full automated geometry, physics, asset, BSP, AAS & PK3 verification")
    sub.add_parser("analyze", parents=[sub_common], help="Run arena connectivity, reachability graph, and bottleneck analyzer")
    p_man = sub.add_parser("manifest", parents=[sub_common], help="Generate or verify a deterministic seed replay manifest")
    p_man.add_argument("--out", type=Path, default=None, help="Write manifest JSON to this path")
    p_man.add_argument("--verify", type=Path, default=None, help="Verify an existing replay_manifest.json against deterministic regeneration")
    sub.add_parser("deploy", parents=[sub_common], help="Deploy loose files to <SteamID>/baseq3/ and .pk3 to <QL_DIR>/baseq3/")
    sub.add_parser("all", parents=[sub_common], help="Run full pipeline: generate -> schematics -> build -> validate -> deploy")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.analyze and args.command:
        parser.error("--analyze cannot be combined with a subcommand; use either '--analyze' or 'analyze'.")
    cmd = "analyze" if args.analyze else args.command
    if not cmd:
        parser.error("A command (generate, schematics, build, validate, analyze, manifest, deploy, all) or --analyze is required.")

    cfg = ProjectConfig.resolve(
        build_dir=args.build_dir,
        ql_dir=args.ql_dir,
        steam_id=args.steam_id,
        workshop_dir=args.workshop_dir,
        nrc_bin_dir=args.nrc_bin_dir,
    )
    doc = build_slagkiln_map()

    if cmd == "analyze":
        report = analyze_connectivity_graph(doc, cfg)
        if args.as_json:
            print(json.dumps(report, indent=2))
        else:
            print(format_analysis_report(report))
        return 0

    if cmd == "manifest":
        verify_path = getattr(args, "verify", None)
        out_path = getattr(args, "out", None)
        if verify_path is not None and out_path is not None:
            parser.error("--verify and --out are mutually exclusive.")
        if verify_path is not None:
            if not verify_path.is_file():
                err = {"verified": False, "error": f"Manifest file not found: {verify_path}"}
                if args.as_json:
                    print(json.dumps(err, indent=2))
                else:
                    print(err["error"], file=sys.stderr)
                return 1
            try:
                loaded = json.loads(verify_path.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("Manifest JSON root must be an object")
            except Exception as exc:
                err = {"verified": False, "error": f"Invalid manifest JSON: {exc}"}
                if args.as_json:
                    print(json.dumps(err, indent=2))
                else:
                    print(err["error"], file=sys.stderr)
                return 1
            vres = verify_replay_manifest(loaded, doc, cfg)
            if args.as_json:
                print(json.dumps(vres, indent=2))
            else:
                tag = "PASS" if vres["verified"] else "FAIL"
                print(f"[{tag}] Replay manifest verification (seed={vres['seed']}, replay_id={vres['replay_id'][:12]})")
                for mm in vres["mismatches"]:
                    print(f"  - {mm}")
            return 0 if vres["verified"] else 1

        manifest = build_replay_manifest(doc, cfg, seed=args.seed)
        if out_path is not None:
            write_replay_manifest_atomic(out_path, manifest)
        if args.as_json:
            print(json.dumps(manifest, indent=2))
        else:
            target_str = f" -> {out_path}" if out_path else ""
            print(
                f"Replay manifest (seed={manifest['seed']}, replay_id={manifest['replay_id'][:12]}, "
                f"geometry_sha256={manifest['geometry_sha256'][:12]}){target_str}"
            )
        return 0

    if cmd in ("generate", "build", "all"):
        write_map_sources(doc, cfg)
        manifest = build_replay_manifest(doc, cfg, seed=args.seed)
        manifest_path = write_replay_manifest_atomic(cfg.build_dir / "replay_manifest.json", manifest)
        print(f"Wrote map sources to {cfg.vfs_baseq3}")
        print(
            f"  Brushes: {len(list(doc.all_brushes()))} | Entities: {len(doc.entities)} | "
            f"Stairs: {len(doc.stairs)} | JumpPads: {len(doc.jump_pads)} | "
            f"Manifest: {manifest_path.name} (seed={manifest['seed']}, id={manifest['replay_id'][:12]})"
        )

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
        # Refresh replay manifest with compiled artifact checksums
        manifest = build_replay_manifest(doc, cfg, seed=args.seed)
        write_replay_manifest_atomic(cfg.build_dir / "replay_manifest.json", manifest)

    if cmd in ("validate", "all"):
        doc_checks = validate_map_document(doc, cfg)
        art_checks = validate_compiled_artifacts(cfg)
        all_checks = doc_checks + art_checks
        if args.as_json and cmd == "validate":
            payload = checks_to_dict(all_checks)
            payload["tool"] = "slagkiln"
            payload["version"] = __version__
            print(json.dumps(payload, indent=2))
            return 0 if payload["passed"] else 1
        print("Running full verification suite...")
        ok = _print_checks(all_checks)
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
