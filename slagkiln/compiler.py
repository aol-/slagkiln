"""Quake Live build, compile (q3map2 + mbspc), package (.pk3), and deploy pipeline."""

from __future__ import annotations

import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .config import ProjectConfig
from .geometry import MapDocument
from .layout import build_arena_text
from .palette import build_custom_shader_text, build_shaderlist_text


@dataclass
class CompileStageResult:
    stage: str
    command: list[str]
    returncode: int
    stdout: str
    stderr: str


def write_map_sources(doc: MapDocument, cfg: ProjectConfig) -> None:
    """Write .map, custom .shader, curated shaderlist.txt, and .arena into VFS staging dir."""
    (cfg.vfs_baseq3 / "maps").mkdir(parents=True, exist_ok=True)
    (cfg.vfs_baseq3 / "scripts").mkdir(parents=True, exist_ok=True)
    (cfg.vfs_baseq3 / "levelshots" / "preview").mkdir(parents=True, exist_ok=True)

    cfg.shaderlist_path.write_text(build_shaderlist_text(), encoding="utf-8")
    cfg.shader_path.write_text(build_custom_shader_text(), encoding="utf-8")
    cfg.arena_path.write_text(build_arena_text(), encoding="utf-8")
    cfg.map_path.write_text(doc.to_map_text(), encoding="utf-8")

    # Remove stale leak file before compiling
    if cfg.lin_path.exists():
        cfg.lin_path.unlink()


def compile_bsp_and_aas(cfg: ProjectConfig, *, fast_light: bool = False) -> list[CompileStageResult]:
    """Compile .map -> IBSP v47 .bsp (BSP + VIS + Stage 3 LIGHT) and EAAS v5 .aas via mbspc."""
    if not cfg.q3map2_path.is_file():
        raise FileNotFoundError(f"q3map2 not found at {cfg.q3map2_path}")
    if not cfg.mbspc_path.is_file():
        raise FileNotFoundError(f"mbspc not found at {cfg.mbspc_path}")
    if not cfg.map_path.is_file():
        raise FileNotFoundError(f"Map source not found at {cfg.map_path}")

    base_q3map2 = [
        str(cfg.q3map2_path),
        "-game", "quakelive",
        "-fs_basepath", str(cfg.ql_dir),
        "-fs_homepath", str(cfg.fs_homepath),
        "-fs_game", "baseq3",
    ]

    if fast_light:
        light_flags = ["-light", "-fast", "-samples", "2", "-filter"]
    else:
        # Balanced Stage 3 lighting baseline tuned for crisp dark industrial foundry AO + radiosity
        light_flags = [
            "-light",
            "-fast",
            "-patchshadows",
            "-samples", "2",
            "-filter",
            "-bounce", "6",
            "-fastbounce",
            "-bouncescale", "1.5",
            "-dirty",
            "-dirtscale", "1.0",
            "-dirtdepth", "48",
            "-vertexscale", "1.5",
        ]

    stages: list[tuple[str, list[str]]] = [
        ("BSP", [*base_q3map2, "-meta", str(cfg.map_path)]),
        ("VIS", [*base_q3map2, "-vis", str(cfg.map_path)]),
        ("LIGHT", [*base_q3map2, *light_flags, str(cfg.map_path)]),
        ("AAS", [str(cfg.mbspc_path), "-forcesidesvisible", "-optimize", "-bsp2aas", str(cfg.bsp_path)]),
    ]

    logs_dir = cfg.build_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    results: list[CompileStageResult] = []

    for stage_name, cmd in stages:
        proc = subprocess.run(
            cmd,
            cwd=str(logs_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        (logs_dir / f"{stage_name.lower()}.log").write_text(
            proc.stdout + ("\n--- STDERR ---\n" + proc.stderr if proc.stderr else ""),
            encoding="utf-8",
        )
        res = CompileStageResult(
            stage=stage_name,
            command=cmd,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
        results.append(res)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Compile stage {stage_name} failed (rc={proc.returncode}). "
                f"See {logs_dir / (stage_name.lower() + '.log')}\n"
                + (proc.stdout + "\n" + proc.stderr)[-1200:]
            )
        if stage_name == "BSP" and cfg.lin_path.exists():
            raise RuntimeError(f"Map leaked during BSP stage! Leak file: {cfg.lin_path}")

    return results


def package_pk3(cfg: ProjectConfig) -> Path:
    """Package compiled BSP, AAS, .arena, .shader, and levelshots into a clean .pk3 archive."""
    entries = [
        (cfg.bsp_path, f"maps/{cfg.map_name}.bsp"),
        (cfg.aas_path, f"maps/{cfg.map_name}.aas"),
        (cfg.arena_path, f"scripts/{cfg.map_name}.arena"),
        (cfg.shader_path, f"scripts/{cfg.map_name}.shader"),
        (cfg.levelshot_path, f"levelshots/{cfg.map_name}.jpg"),
        (cfg.preview_levelshot_path, f"levelshots/preview/{cfg.map_name}.jpg"),
    ]
    missing = [str(src) for src, _ in entries if not src.is_file()]
    if missing:
        raise FileNotFoundError(f"Cannot package PK3; missing files: {missing}")

    cfg.pk3_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(cfg.pk3_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for src, arcname in entries:
            zf.write(src, arcname=arcname)
    return cfg.pk3_path


def deploy_to_quakelive(cfg: ProjectConfig) -> dict[str, list[Path]]:
    """Deploy BOTH loose dev files (<SteamID>/baseq3/) AND packaged .pk3 (<QL_DIR>/baseq3/)."""
    deployed: dict[str, list[Path]] = {"loose": [], "pk3": []}

    ql_baseq3 = cfg.ql_dir / "baseq3"
    if not ql_baseq3.is_dir():
        raise FileNotFoundError(
            f"Quake Live baseq3 directory not found at {ql_baseq3}. "
            "Pass --ql-dir or set QL_DIR to a valid Quake Live installation."
        )
    if not cfg.pk3_path.is_file():
        raise FileNotFoundError(
            f"Packaged PK3 not found at {cfg.pk3_path}. Run 'build' before 'deploy'."
        )

    # 1. Packaged .pk3 in <QL_DIR>/baseq3/ (works under sv_pure 1 or 0, mirrors Workshop)
    dest_pk3 = cfg.baseq3_pk3_deploy_path
    shutil.copy2(cfg.pk3_path, dest_pk3)
    deployed["pk3"].append(dest_pk3)

    # 2. Loose files in <SteamID>/baseq3/ for zero-restart devmap iteration (/sv_pure 0; devmap slagkiln ca)
    loose_root = cfg.user_loose_baseq3
    if loose_root and loose_root.is_dir():
        copy_pairs = [
            (cfg.bsp_path, loose_root / "maps" / f"{cfg.map_name}.bsp"),
            (cfg.aas_path, loose_root / "maps" / f"{cfg.map_name}.aas"),
            (cfg.arena_path, loose_root / "scripts" / f"{cfg.map_name}.arena"),
            (cfg.shader_path, loose_root / "scripts" / f"{cfg.map_name}.shader"),
            (cfg.levelshot_path, loose_root / "levelshots" / f"{cfg.map_name}.jpg"),
            (cfg.preview_levelshot_path, loose_root / "levelshots" / "preview" / f"{cfg.map_name}.jpg"),
        ]
        missing_loose = [str(src) for src, _ in copy_pairs if not src.is_file()]
        if missing_loose:
            raise FileNotFoundError(f"Cannot deploy loose dev files; missing built artifacts: {missing_loose}")
        for src, dst in copy_pairs:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            deployed["loose"].append(dst)

    return deployed
