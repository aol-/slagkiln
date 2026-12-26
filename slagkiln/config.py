"""Environment & path configuration with automatic local detection and CLI/env overrides.

Never hardcodes personal SteamIDs or host-specific paths: detects them automatically from
standard Steam/Linux locations or accepts explicit CLI flags / environment variables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import MAP_LONGNAME, MAP_NAME

# Quake Live physics & collision constants
PLAYER_HALF_XY = 15.0
PLAYER_MINS_Z = -24.0
PLAYER_MAXS_Z = 32.0
PLAYER_HEIGHT = PLAYER_MAXS_Z - PLAYER_MINS_Z  # 56u
STEPSIZE = 18.0
GRAVITY = 800.0
CONTENTS_DETAIL = 134217728


def detect_ql_dir(override: str | Path | None = None) -> Path:
    """Locate Quake Live install directory (explicit override / QL_DIR takes precedence)."""
    if override:
        return Path(override).expanduser()
    env_dir = os.environ.get("QL_DIR") or os.environ.get("QUAKELIVE_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    home = Path.home()
    candidates = [
        home / ".local/share/Steam/steamapps/common/Quake Live",
        home / ".steam/steam/steamapps/common/Quake Live",
        home / ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Quake Live",
    ]
    for c in candidates:
        if (c / "baseq3" / "pak00.pk3").is_file():
            return c
    return candidates[0]


def detect_workshop_dir(ql_dir: Path, override: str | Path | None = None) -> Path | None:
    """Locate Steam Workshop directory for Quake Live (AppID 282440)."""
    if override:
        p = Path(override).expanduser()
        return p if p.exists() else None
    env_dir = os.environ.get("QL_WORKSHOP_DIR")
    if env_dir:
        p = Path(env_dir).expanduser()
        return p if p.exists() else None
    # Typical layout: <steamapps>/common/Quake Live -> <steamapps>/workshop/content/282440
    cand = ql_dir.parent.parent / "workshop" / "content" / "282440"
    if cand.is_dir():
        return cand
    return None


def detect_steam_id(ql_dir: Path, override: str | None = None) -> str | None:
    """Auto-detect Steam64 profile directory under Quake Live install."""
    if override:
        return override.strip()
    env_id = os.environ.get("QL_STEAM_ID") or os.environ.get("STEAM_ID")
    if env_id:
        return env_id.strip()
    if not ql_dir.is_dir():
        return None
    steam_dirs = [
        d.name
        for d in sorted(ql_dir.iterdir())
        if d.is_dir() and d.name.isdigit() and len(d.name) >= 15 and (d / "baseq3").is_dir()
    ]
    if len(steam_dirs) == 1:
        return steam_dirs[0]
    if steam_dirs:
        # Pick most recently modified baseq3 profile
        steam_dirs.sort(key=lambda sid: (ql_dir / sid / "baseq3").stat().st_mtime, reverse=True)
        return steam_dirs[0]
    return None


def detect_nrc_bin_dir(override: str | Path | None = None) -> Path:
    """Locate NetRadiant-Custom binary directory containing q3map2 and mbspc."""
    if override:
        return Path(override).expanduser()
    env_dir = os.environ.get("NRC_BIN_DIR") or os.environ.get("NETRADIANT_BIN_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    home = Path.home()
    candidates = [
        home / ".local/opt/netradiant-custom/squashfs-root/usr/bin",
        home / ".local/opt/netradiant-custom/usr/bin",
        home / ".local/opt/netradiant-custom",
        Path("/usr/local/bin"),
        Path("/usr/bin"),
    ]
    for c in candidates:
        if (c / "q3map2").is_file() and (c / "mbspc").is_file():
            return c
    return candidates[0]


@dataclass(frozen=True)
class ProjectConfig:
    """Resolved paths and map settings for a build/deploy session."""

    project_root: Path
    build_dir: Path
    ql_dir: Path
    steam_id: str | None
    workshop_dir: Path | None
    nrc_bin_dir: Path
    map_name: str = MAP_NAME
    map_longname: str = MAP_LONGNAME

    @property
    def pak00_path(self) -> Path:
        return self.ql_dir / "baseq3" / "pak00.pk3"

    @property
    def q3map2_path(self) -> Path:
        return self.nrc_bin_dir / "q3map2"

    @property
    def mbspc_path(self) -> Path:
        return self.nrc_bin_dir / "mbspc"

    @property
    def fs_homepath(self) -> Path:
        return self.build_dir / "vfs"

    @property
    def vfs_baseq3(self) -> Path:
        return self.fs_homepath / "baseq3"

    @property
    def map_path(self) -> Path:
        return self.vfs_baseq3 / "maps" / f"{self.map_name}.map"

    @property
    def bsp_path(self) -> Path:
        return self.vfs_baseq3 / "maps" / f"{self.map_name}.bsp"

    @property
    def aas_path(self) -> Path:
        return self.vfs_baseq3 / "maps" / f"{self.map_name}.aas"

    @property
    def lin_path(self) -> Path:
        return self.vfs_baseq3 / "maps" / f"{self.map_name}.lin"

    @property
    def shader_path(self) -> Path:
        return self.vfs_baseq3 / "scripts" / f"{self.map_name}.shader"

    @property
    def shaderlist_path(self) -> Path:
        return self.vfs_baseq3 / "scripts" / "shaderlist.txt"

    @property
    def arena_path(self) -> Path:
        return self.vfs_baseq3 / "scripts" / f"{self.map_name}.arena"

    @property
    def levelshot_path(self) -> Path:
        return self.vfs_baseq3 / "levelshots" / f"{self.map_name}.jpg"

    @property
    def preview_levelshot_path(self) -> Path:
        return self.vfs_baseq3 / "levelshots" / "preview" / f"{self.map_name}.jpg"

    @property
    def pk3_path(self) -> Path:
        return self.build_dir / f"{self.map_name}.pk3"

    @property
    def schematics_dir(self) -> Path:
        return self.build_dir / "schematics"

    @property
    def user_loose_baseq3(self) -> Path | None:
        if not self.steam_id:
            return None
        return self.ql_dir / self.steam_id / "baseq3"

    @property
    def baseq3_pk3_deploy_path(self) -> Path:
        return self.ql_dir / "baseq3" / f"{self.map_name}.pk3"

    @classmethod
    def resolve(
        cls,
        project_root: Path | None = None,
        build_dir: Path | None = None,
        ql_dir: str | Path | None = None,
        steam_id: str | None = None,
        workshop_dir: str | Path | None = None,
        nrc_bin_dir: str | Path | None = None,
    ) -> ProjectConfig:
        root = (project_root or Path(__file__).resolve().parent.parent).resolve()
        resolved_ql = detect_ql_dir(ql_dir)
        resolved_ws = detect_workshop_dir(resolved_ql, workshop_dir)
        resolved_sid = detect_steam_id(resolved_ql, steam_id)
        resolved_nrc = detect_nrc_bin_dir(nrc_bin_dir)
        return cls(
            project_root=root,
            build_dir=(build_dir or (root / "build")).resolve(),
            ql_dir=resolved_ql,
            steam_id=resolved_sid,
            workshop_dir=resolved_ws,
            nrc_bin_dir=resolved_nrc,
        )
