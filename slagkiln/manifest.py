"""Deterministic seed replay manifest generation and verification for Slag Kiln."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from . import MAP_LONGNAME, MAP_NAME, __version__
from .config import GRAVITY, PLAYER_HALF_XY, PLAYER_HEIGHT, STEPSIZE, ProjectConfig
from .geometry import MapDocument
from .layout import Z_ROOF, Z_SKY, Z_T0, Z_T1, Z_T2, build_arena_text
from .palette import CURATED_SHADERLIST, build_custom_shader_text


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def compute_geometry_fingerprint(doc: MapDocument) -> str:
    """
    Compute a canonical order-independent SHA-256 fingerprint over all brushes and entities
    so replay verification proves exact geometric determinism.
    """
    h = hashlib.sha256()
    brush_tokens = []
    for b in doc.all_brushes():
        faces_sig = sorted(
            f"{f.p0}:{f.p1}:{f.p2}:{f.texture}" for f in b.faces
        )
        brush_tokens.append(f"{b.tag}|{b.role}|{b.tier}|{'/'.join(faces_sig)}")
    for tok in sorted(brush_tokens):
        h.update(tok.encode("utf-8"))
        h.update(b"\n")

    ent_tokens = []
    for ent in doc.entities:
        kv = sorted(f"{k}={v}" for k, v in ent.properties.items())
        ent_tokens.append(f"{ent.classname}|{'&'.join(kv)}|brushes={len(ent.brushes)}")
    for tok in sorted(ent_tokens):
        h.update(tok.encode("utf-8"))
        h.update(b"\n")

    return h.hexdigest()


def build_replay_manifest(
    doc: MapDocument,
    cfg: ProjectConfig | None = None,
    *,
    seed: int = 0,
) -> dict[str, Any]:
    """Build a deterministic seed replay manifest with canonical source & artifact SHA-256 digests."""
    seed_int = int(seed)
    map_text = doc.to_map_text()
    shader_text = build_custom_shader_text()
    shaderlist_text = "\n".join(CURATED_SHADERLIST) + "\n"
    arena_text = build_arena_text()
    geom_sha = compute_geometry_fingerprint(doc)

    # Deterministic replay digest tying seed + geometry + all canonical source texts together
    replay_id = _sha256_text(
        f"slagkiln|v{__version__}|seed={seed_int}|{geom_sha}|"
        f"{_sha256_text(map_text)}|{_sha256_text(shader_text)}|"
        f"{_sha256_text(shaderlist_text)}|{_sha256_text(arena_text)}"
    )

    compiled: dict[str, Any] = {}
    if cfg is not None:
        for label, path in (
            ("bsp", cfg.bsp_path),
            ("aas", cfg.aas_path),
            ("pk3", cfg.pk3_path),
            ("levelshot", cfg.levelshot_path),
            ("preview_levelshot", cfg.preview_levelshot_path),
        ):
            if path.is_file():
                raw = path.read_bytes()
                compiled[label] = {
                    "filename": path.name,
                    "bytes": len(raw),
                    "sha256": _sha256_bytes(raw),
                }

    return {
        "schema_version": 1,
        "tool": "slagkiln",
        "version": __version__,
        "map_name": MAP_NAME,
        "map_longname": MAP_LONGNAME,
        "seed": seed_int,
        "replay_id": replay_id,
        "geometry_sha256": geom_sha,
        "sources": {
            f"{MAP_NAME}.map": {"bytes": len(map_text.encode("utf-8")), "sha256": _sha256_text(map_text)},
            f"{MAP_NAME}.shader": {"bytes": len(shader_text.encode("utf-8")), "sha256": _sha256_text(shader_text)},
            "shaderlist.txt": {"bytes": len(shaderlist_text.encode("utf-8")), "sha256": _sha256_text(shaderlist_text)},
            f"{MAP_NAME}.arena": {"bytes": len(arena_text.encode("utf-8")), "sha256": _sha256_text(arena_text)},
        },
        "parameters": {
            "tiers_z": [Z_T0, Z_T1, Z_T2],
            "roof_z": Z_ROOF,
            "sky_z": Z_SKY,
            "gravity": GRAVITY,
            "stepsize": STEPSIZE,
            "player_half_xy": PLAYER_HALF_XY,
            "player_height": PLAYER_HEIGHT,
            "brushes": len(list(doc.all_brushes())),
            "entities": len(doc.entities),
            "stairs": len(doc.stairs),
            "jump_pads": len(doc.jump_pads),
        },
        "compiled_artifacts": compiled,
    }


def write_replay_manifest_atomic(path: Path, manifest: dict[str, Any]) -> Path:
    """Write replay manifest JSON atomically via PID+nonce temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.tmp.{os.getpid()}.{time.monotonic_ns()}"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise
    return path


def verify_replay_manifest(
    manifest: dict[str, Any],
    doc: MapDocument,
    cfg: ProjectConfig | None = None,
) -> dict[str, Any]:
    """Replay generation for `manifest['seed']` and verify exact bit-level determinism."""
    if not isinstance(manifest, dict):
        return {
            "verified": False,
            "seed": None,
            "replay_id": "",
            "geometry_sha256": "",
            "mismatches": ["manifest root must be a JSON object"],
        }

    mismatches: list[str] = []
    raw_seed = manifest.get("seed")
    if isinstance(raw_seed, bool) or not isinstance(raw_seed, int):
        mismatches.append(f"invalid or missing integer 'seed': {raw_seed!r}")
        return {
            "verified": False,
            "seed": None,
            "replay_id": "",
            "geometry_sha256": "",
            "mismatches": mismatches,
        }
    seed = raw_seed
    rebuilt = build_replay_manifest(doc, cfg, seed=seed)

    if manifest.get("geometry_sha256") != rebuilt["geometry_sha256"]:
        mismatches.append(
            f"geometry_sha256 mismatch: expected {manifest.get('geometry_sha256')}, got {rebuilt['geometry_sha256']}"
        )
    if manifest.get("replay_id") != rebuilt["replay_id"]:
        mismatches.append(
            f"replay_id mismatch: expected {manifest.get('replay_id')}, got {rebuilt['replay_id']}"
        )

    expected_sources = manifest.get("sources")
    if not isinstance(expected_sources, dict):
        mismatches.append(f"manifest 'sources' must be a dict, got {type(expected_sources).__name__}")
        expected_sources_dict: dict[str, Any] = {}
    else:
        expected_sources_dict = expected_sources
        for fname, got_meta in rebuilt["sources"].items():
            exp_meta = expected_sources_dict.get(fname)
            if not isinstance(exp_meta, dict):
                mismatches.append(f"required source '{fname}' missing or malformed in manifest")
            elif exp_meta.get("sha256") != got_meta["sha256"]:
                mismatches.append(f"source '{fname}' sha256 mismatch")
        for extra_fname in sorted(set(expected_sources_dict) - set(rebuilt["sources"])):
            mismatches.append(f"unexpected source '{extra_fname}' in manifest")

    # Verify on-disk source files inside cfg.vfs_baseq3 if present
    if cfg is not None:
        disk_checks = {
            f"{MAP_NAME}.map": cfg.map_path,
            f"{MAP_NAME}.shader": cfg.shader_path,
            "shaderlist.txt": cfg.shaderlist_path,
            f"{MAP_NAME}.arena": cfg.arena_path,
        }
        for fname, fpath in disk_checks.items():
            if fpath.is_file():
                disk_sha = _sha256_bytes(fpath.read_bytes())
                target_sha = (
                    expected_sources_dict[fname].get("sha256")
                    if fname in expected_sources_dict and isinstance(expected_sources_dict[fname], dict)
                    else rebuilt["sources"][fname]["sha256"]
                )
                if disk_sha != target_sha:
                    mismatches.append(f"on-disk '{fname}' ({fpath}) differs from manifest")

    # Verify compiled artifacts (bsp, aas, pk3, levelshots) against manifest & current disk state
    if "compiled_artifacts" in manifest:
        expected_artifacts = manifest.get("compiled_artifacts")
        if not isinstance(expected_artifacts, dict):
            mismatches.append(
                f"manifest 'compiled_artifacts' must be a dict, got {type(expected_artifacts).__name__}"
            )
        else:
            rebuilt_artifacts = rebuilt["compiled_artifacts"]
            for label in sorted(set(expected_artifacts) | set(rebuilt_artifacts)):
                exp_art = expected_artifacts.get(label)
                got_art = rebuilt_artifacts.get(label)
                if exp_art is not None and not isinstance(exp_art, dict):
                    mismatches.append(f"compiled artifact '{label}' entry malformed in manifest")
                elif exp_art is not None and got_art is None:
                    mismatches.append(f"compiled artifact '{label}' expected by manifest is missing on disk")
                elif exp_art is None and got_art is not None:
                    mismatches.append(f"compiled artifact '{label}' exists on disk but is missing from manifest")
                elif exp_art is not None and got_art is not None and exp_art.get("sha256") != got_art["sha256"]:
                    mismatches.append(f"on-disk compiled artifact '{label}' ({got_art['filename']}) sha256 mismatch")
    elif rebuilt["compiled_artifacts"]:
        mismatches.append("manifest missing 'compiled_artifacts' while compiled artifacts exist on disk")

    return {
        "verified": len(mismatches) == 0,
        "seed": seed,
        "replay_id": rebuilt["replay_id"],
        "geometry_sha256": rebuilt["geometry_sha256"],
        "mismatches": mismatches,
    }
