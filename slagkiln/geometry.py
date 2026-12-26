"""Quake III / Quake Live CSG brush primitives with verified outward plane winding.

Conventions verified empirically against NetRadiant-Custom q3map2 (2026-01-14):
- Three plane points (p0, p1, p2) MUST be clockwise when viewed from OUTSIDE the brush.
- Outward plane normal is computed as:
      n = (p0 - p1) x (p2 - p1)
- Half-space interior condition:
      dot(n_hat, x - p0) <= 0
- Every brush carries optional semantic metadata (tag, role, tier, solid/clip flags)
  so our automated verifier and 2D blueprint renderer operate on exact 3D brush truth.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field

from .config import CONTENTS_DETAIL

Vec3 = tuple[float, float, float]


def v_sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def v_len(a: Vec3) -> float:
    return math.sqrt(v_dot(a, a))


def v_norm(a: Vec3) -> Vec3:
    length = v_len(a)
    if length < 1e-9:
        raise ValueError(f"Degenerate zero-length normal vector: {a}")
    return (a[0] / length, a[1] / length, a[2] / length)


def fmt_num(v: float) -> str:
    """Format coordinate cleanly (integers without .0, floats trimmed)."""
    if abs(v - round(v)) < 1e-6:
        return str(round(v))
    return f"{v:.4f}".rstrip("0").rstrip(".")


@dataclass(frozen=True)
class Face:
    """One half-space plane of a convex Quake .map brush."""

    p0: Vec3
    p1: Vec3
    p2: Vec3
    texture: str
    off_x: float = 0.0
    off_y: float = 0.0
    rot: float = 0.0
    scale_x: float = 0.5
    scale_y: float = 0.5
    content_flags: int = 0
    surface_flags: int = 0
    value: int = 0

    def normal(self) -> Vec3:
        """Unit outward normal n = normalize((p0 - p1) x (p2 - p1))."""
        return v_norm(v_cross(v_sub(self.p0, self.p1), v_sub(self.p2, self.p1)))

    def signed_distance(self, pt: Vec3) -> float:
        """Signed distance along outward normal (<= 0 means inside the half-space)."""
        n = self.normal()
        return v_dot(n, v_sub(pt, self.p0))

    def to_map_line(self) -> str:
        p0s = f"( {fmt_num(self.p0[0])} {fmt_num(self.p0[1])} {fmt_num(self.p0[2])} )"
        p1s = f"( {fmt_num(self.p1[0])} {fmt_num(self.p1[1])} {fmt_num(self.p1[2])} )"
        p2s = f"( {fmt_num(self.p2[0])} {fmt_num(self.p2[1])} {fmt_num(self.p2[2])} )"
        return (
            f"{p0s} {p1s} {p2s} {self.texture} "
            f"{fmt_num(self.off_x)} {fmt_num(self.off_y)} {fmt_num(self.rot)} "
            f"{fmt_num(self.scale_x)} {fmt_num(self.scale_y)} "
            f"{self.content_flags} {self.surface_flags} {self.value}"
        )


def oriented_face(
    p0: Vec3,
    p1: Vec3,
    p2: Vec3,
    interior_point: Vec3,
    texture: str,
    *,
    detail: bool = False,
    off_x: float = 0.0,
    off_y: float = 0.0,
    rot: float = 0.0,
    scale_x: float = 0.5,
    scale_y: float = 0.5,
) -> Face:
    """Construct a Face guaranteed to orient its outward normal away from interior_point."""
    n = v_cross(v_sub(p0, p1), v_sub(p2, p1))
    if v_len(n) < 1e-6:
        raise ValueError(f"Collinear plane points: {p0}, {p1}, {p2}")
    # Outward normal must satisfy dot(n, interior_point - p0) < 0
    if v_dot(n, v_sub(interior_point, p0)) > 0:
        p0, p2 = p2, p0
    return Face(
        p0=p0,
        p1=p1,
        p2=p2,
        texture=texture,
        off_x=off_x,
        off_y=off_y,
        rot=rot,
        scale_x=scale_x,
        scale_y=scale_y,
        content_flags=CONTENTS_DETAIL if detail else 0,
    )


@dataclass
class Brush:
    """Convex solid brush defined by >= 4 outward-oriented planes."""

    faces: list[Face]
    bounds_min: Vec3
    bounds_max: Vec3
    detail: bool = False
    tag: str = ""
    role: str = "world"  # world | shell | floor | deck | pier | stair | weapclip | trim | grate | slag | sky | trigger
    tier: int = 0

    @property
    def center(self) -> Vec3:
        return (
            0.5 * (self.bounds_min[0] + self.bounds_max[0]),
            0.5 * (self.bounds_min[1] + self.bounds_max[1]),
            0.5 * (self.bounds_min[2] + self.bounds_max[2]),
        )

    @property
    def is_solid_for_player(self) -> bool:
        """True if this brush collides with players in Quake Live."""
        if self.role in ("trigger", "slag", "grate", "nonsolid"):
            return False
        # Every face being trigger or nodrawnonsolid means non-solid
        non_solid_tex = {"common/trigger", "common/nodraw", "common/nodrawnonsolid"}
        return not all(f.texture in non_solid_tex for f in self.faces)

    @property
    def is_solid_for_weapon(self) -> bool:
        if not self.is_solid_for_player:
            return False
        return not all(f.texture in {"common/clip", "common/caulk"} for f in self.faces)

    def contains_point(self, pt: Vec3, eps: float = 1e-4) -> bool:
        if (
            pt[0] < self.bounds_min[0] - eps
            or pt[0] > self.bounds_max[0] + eps
            or pt[1] < self.bounds_min[1] - eps
            or pt[1] > self.bounds_max[1] + eps
            or pt[2] < self.bounds_min[2] - eps
            or pt[2] > self.bounds_max[2] + eps
        ):
            return False
        return all(f.signed_distance(pt) <= eps for f in self.faces)

    def intersects_aabb(self, bmin: Vec3, bmax: Vec3, eps: float = 1e-3) -> bool:
        """Exact convex-brush vs axis-aligned bounding-box intersection via separating-axis check.

        Because our brushes are convex polyhedra (boxes, wedges, octagonal prisms), testing the
        AABB bounds + every brush face plane's support vertex on the AABB gives an exact (and for
        orthogonal/45°/axis-wedge prisms, exact) collision test with zero false negatives.
        """
        if (
            bmax[0] <= self.bounds_min[0] + eps
            or bmin[0] >= self.bounds_max[0] - eps
            or bmax[1] <= self.bounds_min[1] + eps
            or bmin[1] >= self.bounds_max[1] - eps
            or bmax[2] <= self.bounds_min[2] + eps
            or bmin[2] >= self.bounds_max[2] - eps
        ):
            return False
        # For each brush face plane with outward normal n, find the AABB corner MOST inside (min dot(n, x)).
        # If even the innermost AABB corner is strictly outside (> -eps), the AABB is separated!
        for face in self.faces:
            n = face.normal()
            px = bmin[0] if n[0] >= 0 else bmax[0]
            py = bmin[1] if n[1] >= 0 else bmax[1]
            pz = bmin[2] if n[2] >= 0 else bmax[2]
            if face.signed_distance((px, py, pz)) >= -eps:
                return False
        return True

    def validate_winding(self) -> list[str]:
        """Verify >=4 faces, finite points, positive bounds, and strictly outward normals."""
        errs: list[str] = []
        if len(self.faces) < 4:
            errs.append(f"Brush '{self.tag}' has fewer than 4 faces ({len(self.faces)})")
            return errs
        for axis in range(3):
            if self.bounds_max[axis] <= self.bounds_min[axis]:
                errs.append(f"Brush '{self.tag}' has non-positive extent on axis {axis}")
        # Find a strictly interior sample point: try centroid; for wedges centroid of bounds may lie
        # right on the diagonal hypotenuse, so verify interiority using the mean of true vertices or
        # check against an explicitly interior point.
        c = self.interior_point()
        for idx, face in enumerate(self.faces):
            for pt in (face.p0, face.p1, face.p2):
                if not all(math.isfinite(v) for v in pt):
                    errs.append(f"Brush '{self.tag}' face {idx} has non-finite point {pt}")
                    return errs
            try:
                d = face.signed_distance(c)
            except ValueError as exc:
                errs.append(f"Brush '{self.tag}' face {idx}: {exc}")
                continue
            if d >= -1e-4:
                errs.append(
                    f"Brush '{self.tag}' face {idx} ({face.texture}) inward/degenerate normal (dist={d:.4f} at interior {c})"
                )
        return errs

    def interior_point(self) -> Vec3:
        """Compute a guaranteed interior point of the convex brush by intersecting plane triples."""
        verts = self.compute_vertices()
        if verts:
            n = len(verts)
            return (
                sum(v[0] for v in verts) / n,
                sum(v[1] for v in verts) / n,
                sum(v[2] for v in verts) / n,
            )
        return self.center

    def compute_vertices(self, eps: float = 1e-3) -> list[Vec3]:
        """Exact convex brush vertices from 3-plane intersections."""
        planes = [(f.normal(), v_dot(f.normal(), f.p0)) for f in self.faces]
        m = len(planes)
        verts: list[Vec3] = []
        for i in range(m):
            n1, d1 = planes[i]
            for j in range(i + 1, m):
                n2, d2 = planes[j]
                n1xn2 = v_cross(n1, n2)
                if v_len(n1xn2) < 1e-6:
                    continue
                for k in range(j + 1, m):
                    n3, d3 = planes[k]
                    det = v_dot(n1, v_cross(n2, n3))
                    if abs(det) < 1e-6:
                        continue
                    c23 = v_cross(n2, n3)
                    c31 = v_cross(n3, n1)
                    pt = (
                        (d1 * c23[0] + d2 * c31[0] + d3 * n1xn2[0]) / det,
                        (d1 * c23[1] + d2 * c31[1] + d3 * n1xn2[1]) / det,
                        (d1 * c23[2] + d2 * c31[2] + d3 * n1xn2[2]) / det,
                    )
                    if all(v_dot(n, pt) <= d + eps for n, d in planes) and not any(
                        v_len(v_sub(pt, existing)) < 1e-2 for existing in verts
                    ):
                        verts.append(pt)
        return verts

    def to_map_block(self) -> str:
        lines = ["{"]
        for face in self.faces:
            lines.append(face.to_map_line())
        lines.append("}")
        return "\n".join(lines)


def make_box(
    x0: float,
    y0: float,
    z0: float,
    x1: float,
    y1: float,
    z1: float,
    tex: str | dict[str, str],
    *,
    default_tex: str = "common/caulk",
    detail: bool = False,
    tag: str = "",
    role: str = "world",
    tier: int = 0,
    scale: float = 0.5,
) -> Brush:
    """Create an axis-aligned box brush with exact outward clockwise winding.

    `tex` may be a single texture string (applied to all 6 faces) or a dict with optional keys
    in {'top', 'bottom', 'east', 'west', 'north', 'south', 'sides', 'all'} falling back to
    `default_tex` (typically 'common/caulk' for unseen structural backfaces).
    """
    if x1 <= x0 or y1 <= y0 or z1 <= z0:
        raise ValueError(f"Invalid box bounds ({x0},{y0},{z0})..({x1},{y1},{z1}) for '{tag}'")

    if isinstance(tex, str):
        face_tex = dict.fromkeys(("top", "bottom", "east", "west", "north", "south"), tex)
    else:
        base = tex.get("all", default_tex)
        sides = tex.get("sides", base)
        face_tex = {
            "top": tex.get("top", base),
            "bottom": tex.get("bottom", base),
            "east": tex.get("east", sides),
            "west": tex.get("west", sides),
            "north": tex.get("north", sides),
            "south": tex.get("south", sides),
        }

    c = (0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1))
    # Explicit outward clockwise triples verified against n = (p0 - p1) x (p2 - p1):
    specs = [
        ("top", (x0, y1, z1), (x1, y1, z1), (x1, y0, z1)),       # +Z
        ("bottom", (x0, y0, z0), (x1, y0, z0), (x1, y1, z0)),    # -Z
        ("east", (x1, y0, z1), (x1, y1, z1), (x1, y1, z0)),      # +X
        ("west", (x0, y1, z1), (x0, y0, z1), (x0, y0, z0)),      # -X
        ("north", (x1, y1, z1), (x0, y1, z1), (x0, y1, z0)),     # +Y
        ("south", (x0, y0, z1), (x1, y0, z1), (x1, y0, z0)),     # -Y
    ]
    faces = [
        oriented_face(
            p0,
            p1,
            p2,
            c,
            face_tex[key],
            detail=detail,
            scale_x=scale,
            scale_y=scale,
        )
        for key, p0, p1, p2 in specs
    ]
    return Brush(
        faces=faces,
        bounds_min=(x0, y0, z0),
        bounds_max=(x1, y1, z1),
        detail=detail,
        tag=tag,
        role=role,
        tier=tier,
    )


def make_wedge_ramp(
    x0: float,
    y0: float,
    z0: float,
    x1: float,
    y1: float,
    z1: float,
    direction: str,
    tex: str,
    *,
    slope_tex: str | None = None,
    detail: bool = True,
    tag: str = "",
    role: str = "weapclip",
    tier: int = 0,
    scale: float = 0.5,
) -> Brush:
    """Create a triangular prism ramp brush climbing in `direction` ('+x', '-x', '+y', '-y').

    - For '+y': low edge is at (y0, z0), high edge is at (y1, z1), vertical back wall at y1,
      horizontal base at z0, sloped hypotenuse connecting (y0, z0) -> (y1, z1).
    - Similarly for '-y', '+x', '-x'.
    """
    if x1 <= x0 or y1 <= y0 or z1 <= z0:
        raise ValueError(f"Invalid wedge bounds for '{tag}'")
    stex = slope_tex or tex
    # Compute guaranteed interior point (1/3 from bottom-high corner toward opposite vertices)
    if direction == "+y":
        interior = (0.5 * (x0 + x1), y0 + 0.75 * (y1 - y0), z0 + 0.25 * (z1 - z0))
        plane_specs = [
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), tex),       # bottom (-Z)
            ((x1, y1, z1), (x0, y1, z1), (x0, y1, z0), tex),       # high back (+Y)
            ((x1, y0, z0), (x1, y1, z1), (x1, y1, z0), tex),       # east (+X)
            ((x0, y0, z0), (x0, y1, z0), (x0, y1, z1), tex),       # west (-X)
            ((x0, y0, z0), (x0, y1, z1), (x1, y1, z1), stex),      # slope (+Z/-Y)
        ]
    elif direction == "-y":
        interior = (0.5 * (x0 + x1), y0 + 0.25 * (y1 - y0), z0 + 0.25 * (z1 - z0))
        plane_specs = [
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), tex),       # bottom (-Z)
            ((x0, y0, z1), (x1, y0, z1), (x1, y0, z0), tex),       # high back (-Y)
            ((x1, y0, z0), (x1, y1, z0), (x1, y0, z1), tex),       # east (+X)
            ((x0, y0, z0), (x0, y0, z1), (x0, y1, z0), tex),       # west (-X)
            ((x0, y1, z0), (x1, y1, z0), (x1, y0, z1), stex),      # slope (+Z/+Y)
        ]
    elif direction == "+x":
        interior = (x0 + 0.75 * (x1 - x0), 0.5 * (y0 + y1), z0 + 0.25 * (z1 - z0))
        plane_specs = [
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), tex),       # bottom (-Z)
            ((x1, y0, z1), (x1, y1, z1), (x1, y1, z0), tex),       # high back (+X)
            ((x1, y1, z1), (x0, y1, z0), (x1, y1, z0), tex),       # north (+Y)
            ((x0, y0, z0), (x1, y0, z1), (x1, y0, z0), tex),       # south (-Y)
            ((x0, y1, z0), (x1, y1, z1), (x1, y0, z1), stex),      # slope (+Z/-X)
        ]
    elif direction == "-x":
        interior = (x0 + 0.25 * (x1 - x0), 0.5 * (y0 + y1), z0 + 0.25 * (z1 - z0))
        plane_specs = [
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), tex),       # bottom (-Z)
            ((x0, y1, z1), (x0, y0, z1), (x0, y0, z0), tex),       # high back (-X)
            ((x0, y1, z0), (x0, y1, z1), (x1, y1, z0), tex),       # north (+Y)
            ((x0, y0, z0), (x1, y0, z0), (x0, y0, z1), tex),       # south (-Y)
            ((x1, y0, z0), (x1, y1, z0), (x0, y1, z1), stex),      # slope (+Z/+X)
        ]
    else:
        raise ValueError(f"Unsupported ramp direction: {direction!r}")

    faces = [
        oriented_face(p0, p1, p2, interior, ftex, detail=detail, scale_x=scale, scale_y=scale)
        for p0, p1, p2, ftex in plane_specs
    ]
    return Brush(
        faces=faces,
        bounds_min=(x0, y0, z0),
        bounds_max=(x1, y1, z1),
        detail=detail,
        tag=tag,
        role=role,
        tier=tier,
    )


def make_sloped_ramp_slab(
    x0: float,
    y0: float,
    z0: float,
    x1: float,
    y1: float,
    z1: float,
    direction: str,
    step_run: float,
    step_rise: float,
    tex: str,
    *,
    detail: bool = True,
    tag: str = "",
    role: str = "weapclip",
    tier: int = 0,
    scale: float = 0.5,
) -> Brush:
    """Create a 6-face convex sloped ramp slab for open-underneath staircases.

    Unlike `make_wedge_ramp` (which fills all the way down to z0 as a solid vertical
    triangle), this prism has a parallel sloped underside offset by one step-run/rise
    so it lies strictly inside the visual steps while leaving the open space beneath
    an open-underneath staircase completely unobstructed for rockets and jumping players.
    """
    if x1 <= x0 or y1 <= y0 or z1 <= z0:
        raise ValueError(f"Invalid sloped ramp slab bounds for '{tag}'")
    if step_run <= 0 or step_rise <= 0:
        raise ValueError(f"Invalid step_run={step_run} / step_rise={step_rise} for '{tag}'")

    if direction == "+x":
        if x1 - x0 <= step_run:
            raise ValueError(f"Span too short for sloped ramp slab '{tag}'")
        # Cross-section in (x, z): (x0, z0) -> (x0+dr, z0) -> (x1, z1-dz) -> (x1, z1)
        interior = (
            0.25 * (x0 + (x0 + step_run) + x1 + x1),
            0.5 * (y0 + y1),
            0.25 * (z0 + z0 + (z1 - step_rise) + z1),
        )
        plane_specs = [
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0)),                                # low bottom cap (-Z)
            ((x1, y0, z1), (x1, y1, z1), (x1, y1, z1 - step_rise)),                    # high back (+X)
            ((x1, y1, z1), (x0, y1, z0), (x1, y1, z1 - step_rise)),                    # north (+Y)
            ((x0, y0, z0), (x1, y0, z1), (x1, y0, z1 - step_rise)),                    # south (-Y)
            ((x0, y1, z0), (x1, y1, z1), (x1, y0, z1)),                                # top nose-tangent slope
            ((x0 + step_run, y0, z0), (x1, y0, z1 - step_rise), (x1, y1, z1 - step_rise)),  # parallel underside slope
        ]
    elif direction == "-x":
        if x1 - x0 <= step_run:
            raise ValueError(f"Span too short for sloped ramp slab '{tag}'")
        # Cross-section in (x, z): (x1, z0) -> (x1-dr, z0) -> (x0, z1-dz) -> (x0, z1)
        interior = (
            0.25 * (x1 + (x1 - step_run) + x0 + x0),
            0.5 * (y0 + y1),
            0.25 * (z0 + z0 + (z1 - step_rise) + z1),
        )
        plane_specs = [
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0)),                                # low bottom cap (-Z)
            ((x0, y1, z1), (x0, y0, z1), (x0, y0, z1 - step_rise)),                    # high back (-X)
            ((x0, y1, z1), (x1, y1, z0), (x0, y1, z1 - step_rise)),                    # north (+Y)
            ((x1, y0, z0), (x0, y0, z1), (x0, y0, z1 - step_rise)),                    # south (-Y)
            ((x1, y0, z0), (x1, y1, z0), (x0, y1, z1)),                                # top nose-tangent slope
            ((x1 - step_run, y1, z0), (x0, y1, z1 - step_rise), (x0, y0, z1 - step_rise)),  # parallel underside slope
        ]
    elif direction == "+y":
        if y1 - y0 <= step_run:
            raise ValueError(f"Span too short for sloped ramp slab '{tag}'")
        interior = (
            0.5 * (x0 + x1),
            0.25 * (y0 + (y0 + step_run) + y1 + y1),
            0.25 * (z0 + z0 + (z1 - step_rise) + z1),
        )
        plane_specs = [
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0)),
            ((x1, y1, z1), (x0, y1, z1), (x0, y1, z1 - step_rise)),
            ((x1, y0, z0), (x1, y1, z1), (x1, y1, z1 - step_rise)),
            ((x0, y0, z0), (x0, y1, z1 - step_rise), (x0, y1, z1)),
            ((x0, y0, z0), (x0, y1, z1), (x1, y1, z1)),
            ((x1, y0 + step_run, z0), (x1, y1, z1 - step_rise), (x0, y1, z1 - step_rise)),
        ]
    elif direction == "-y":
        if y1 - y0 <= step_run:
            raise ValueError(f"Span too short for sloped ramp slab '{tag}'")
        interior = (
            0.5 * (x0 + x1),
            0.25 * (y1 + (y1 - step_run) + y0 + y0),
            0.25 * (z0 + z0 + (z1 - step_rise) + z1),
        )
        plane_specs = [
            ((x0, y0, z0), (x1, y0, z0), (x1, y1, z0)),
            ((x0, y0, z1), (x1, y0, z1), (x1, y0, z1 - step_rise)),
            ((x1, y1, z0), (x1, y0, z1 - step_rise), (x1, y0, z1)),
            ((x0, y1, z0), (x0, y0, z1), (x0, y0, z1 - step_rise)),
            ((x0, y1, z0), (x1, y1, z0), (x1, y0, z1)),
            ((x0, y1 - step_run, z0), (x0, y0, z1 - step_rise), (x1, y0, z1 - step_rise)),
        ]
    else:
        raise ValueError(f"Unsupported ramp direction: {direction!r}")

    faces = [
        oriented_face(p0, p1, p2, interior, tex, detail=detail, scale_x=scale, scale_y=scale)
        for p0, p1, p2 in plane_specs
    ]
    return Brush(
        faces=faces,
        bounds_min=(x0, y0, z0),
        bounds_max=(x1, y1, z1),
        detail=detail,
        tag=tag,
        role=role,
        tier=tier,
    )


def make_wall_bumper_clip(
    wall_side: str,
    wall_coord: float,
    depth: float,
    center_along: float,
    front_half: float,
    base_half: float,
    z0: float,
    z1: float,
    tex: str = "common/weapclip",
    *,
    detail: bool = True,
    tag: str = "",
    role: str = "weapclip",
    tier: int = 0,
    scale: float = 0.5,
) -> Brush:
    """Create a flush-to-wall 6-face trapezoidal clip bumper with smooth deflection ramps.

    Eliminates acute 45-degree back-pockets against outer walls and prevents protrusion
    past the wall boundary (`wall_side` in {'west', 'east', 'north', 'south'}).
    """
    if depth <= 0 or front_half <= 0 or base_half <= front_half or z1 <= z0:
        raise ValueError(f"Invalid wall bumper dimensions for '{tag}'")

    if wall_side == "west":
        # Wall plane at x = wall_coord, protrudes +X to wall_coord + depth
        x0, x1 = wall_coord, wall_coord + depth
        y0, y1 = center_along - base_half, center_along + base_half
        ring = [
            (x0, center_along - base_half),
            (x1, center_along - front_half),
            (x1, center_along + front_half),
            (x0, center_along + base_half),
        ]
    elif wall_side == "east":
        # Wall plane at x = wall_coord, protrudes -X to wall_coord - depth
        x0, x1 = wall_coord - depth, wall_coord
        y0, y1 = center_along - base_half, center_along + base_half
        ring = [
            (x1, center_along - base_half),
            (x1, center_along + base_half),
            (x0, center_along + front_half),
            (x0, center_along - front_half),
        ]
    elif wall_side == "south":
        x0, x1 = center_along - base_half, center_along + base_half
        y0, y1 = wall_coord, wall_coord + depth
        ring = [
            (center_along - base_half, y0),
            (center_along + base_half, y0),
            (center_along + front_half, y1),
            (center_along - front_half, y1),
        ]
    elif wall_side == "north":
        x0, x1 = center_along - base_half, center_along + base_half
        y0, y1 = wall_coord - depth, wall_coord
        ring = [
            (center_along - base_half, y1),
            (center_along - front_half, y0),
            (center_along + front_half, y0),
            (center_along + base_half, y1),
        ]
    else:
        raise ValueError(f"Unsupported wall_side: {wall_side!r}")

    interior = (
        sum(p[0] for p in ring) / 4.0,
        sum(p[1] for p in ring) / 4.0,
        0.5 * (z0 + z1),
    )
    faces: list[Face] = [
        oriented_face((x0, y1, z1), (x1, y1, z1), (x1, y0, z1), interior, tex, detail=detail, scale_x=scale, scale_y=scale),
        oriented_face((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), interior, tex, detail=detail, scale_x=scale, scale_y=scale),
    ]
    for i in range(4):
        ax, ay = ring[i]
        bx, by = ring[(i + 1) % 4]
        faces.append(
            oriented_face((ax, ay, z1), (bx, by, z1), (bx, by, z0), interior, tex, detail=detail, scale_x=scale, scale_y=scale)
        )
    return Brush(
        faces=faces,
        bounds_min=(x0, y0, z0),
        bounds_max=(x1, y1, z1),
        detail=detail,
        tag=tag,
        role=role,
        tier=tier,
    )


def make_chamfered_box(
    x0: float,
    y0: float,
    z0: float,
    x1: float,
    y1: float,
    z1: float,
    bevel: float,
    *,
    top_tex: str,
    side_tex: str,
    bottom_tex: str = "common/caulk",
    detail: bool = True,
    tag: str = "",
    role: str = "trim",
    tier: int = 0,
    scale: float = 0.5,
) -> Brush:
    """Create a rectangular brush with 45-degree vertical corner chamfers (10 faces)."""
    hx = 0.5 * (x1 - x0)
    hy = 0.5 * (y1 - y0)
    if x1 <= x0 or y1 <= y0 or z1 <= z0 or bevel <= 0 or bevel >= min(hx, hy):
        raise ValueError(f"Invalid chamfered box dimensions for '{tag}'")
    ring = [
        (x1, y0 + bevel),
        (x1, y1 - bevel),
        (x1 - bevel, y1),
        (x0 + bevel, y1),
        (x0, y1 - bevel),
        (x0, y0 + bevel),
        (x0 + bevel, y0),
        (x1 - bevel, y0),
    ]
    interior = (0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1))
    faces: list[Face] = [
        oriented_face((x0, y1, z1), (x1, y1, z1), (x1, y0, z1), interior, top_tex, detail=detail, scale_x=scale, scale_y=scale),
        oriented_face((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), interior, bottom_tex, detail=detail, scale_x=scale, scale_y=scale),
    ]
    for i in range(8):
        ax, ay = ring[i]
        bx, by = ring[(i + 1) % 8]
        faces.append(
            oriented_face((ax, ay, z1), (bx, by, z1), (bx, by, z0), interior, side_tex, detail=detail, scale_x=scale, scale_y=scale)
        )
    return Brush(
        faces=faces,
        bounds_min=(x0, y0, z0),
        bounds_max=(x1, y1, z1),
        detail=detail,
        tag=tag,
        role=role,
        tier=tier,
    )


def make_octagonal_prism(
    cx: float,
    cy: float,
    half_size: float,
    bevel: float,
    z0: float,
    z1: float,
    side_tex: str,
    *,
    cap_tex: str = "common/caulk",
    detail: bool = True,
    tag: str = "",
    role: str = "pier",
    tier: int = 0,
    scale: float = 0.5,
) -> Brush:
    """Create a vertical 8-sided chamfered (octagonal) column brush.

    Cross-section fits inside [cx-half_size .. cx+half_size] x [cy-half_size .. cy+half_size]
    with 45-degree corner bevels cutting `bevel` units off each corner.
    """
    if bevel <= 0 or bevel >= half_size:
        raise ValueError(f"Invalid octagon bevel={bevel} for half_size={half_size}")
    if z1 <= z0:
        raise ValueError(f"Invalid z range {z0}..{z1}")
    h = half_size
    b = half_size - bevel
    # 8 vertices around perimeter in counter-clockwise order viewed from +Z
    ring = [
        (cx + h, cy - b),  # 0: E-S
        (cx + h, cy + b),  # 1: E-N
        (cx + b, cy + h),  # 2: N-E
        (cx - b, cy + h),  # 3: N-W
        (cx - h, cy + b),  # 4: W-N
        (cx - h, cy - b),  # 5: W-S
        (cx - b, cy - h),  # 6: S-W
        (cx + b, cy - h),  # 7: S-E
    ]
    interior = (cx, cy, 0.5 * (z0 + z1))
    faces: list[Face] = [
        oriented_face((cx - b, cy + h, z1), (cx + b, cy + h, z1), (cx + b, cy - h, z1), interior, cap_tex, detail=detail, scale_x=scale, scale_y=scale),
        oriented_face((cx - b, cy - h, z0), (cx + b, cy - h, z0), (cx + b, cy + h, z0), interior, cap_tex, detail=detail, scale_x=scale, scale_y=scale),
    ]
    for i in range(8):
        ax, ay = ring[i]
        bx, by = ring[(i + 1) % 8]
        faces.append(
            oriented_face(
                (ax, ay, z1),
                (bx, by, z1),
                (bx, by, z0),
                interior,
                side_tex,
                detail=detail,
                scale_x=scale,
                scale_y=scale,
            )
        )
    return Brush(
        faces=faces,
        bounds_min=(cx - h, cy - h, z0),
        bounds_max=(cx + h, cy + h, z1),
        detail=detail,
        tag=tag,
        role=role,
        tier=tier,
    )


@dataclass(frozen=True)
class StairSpec:
    """Metadata for a smooth-clipped staircase so schematics & validator verify exact ramps."""

    name: str
    direction: str  # '+x', '-x', '+y', '-y'
    x0: float
    y0: float
    x1: float
    y1: float
    z0: float
    z1: float
    steps: int
    clip_bounds_min: Vec3
    clip_bounds_max: Vec3
    tier_from: int
    tier_to: int
    open_underneath: bool = False


def make_staircase(
    name: str,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    z0: float,
    z1: float,
    direction: str,
    *,
    steps: int = 10,
    tread_tex: str = "base_floor/step_32",
    riser_tex: str = "base_trim/rusty_pewter_big",
    side_tex: str = "base_trim/deeprust",
    clip_tex: str = "common/full_metalclip",
    open_underneath: bool = False,
    slab_thickness: float = 16.0,
    tier_from: int = 0,
    tier_to: int = 1,
) -> tuple[list[Brush], StairSpec]:
    """Build an industrial staircase with a continuous flush weapon-clip ramp overlay.

    Mathematical guarantee:
    - Each step i in 0..steps-1 has rise dz = (z1 - z0) / steps (<= 18u) and run dr = span / steps.
    - Step i's front nose sits at (t = i*dr, z = z0 + (i+1)*dz).
    - The continuous clip ramp starts one step-run BEFORE the first step at z = z0,
      passes EXACTLY through every step nose (t = i*dr, z = z0 + (i+1)*dz), and finishes at the
      top nose (t = (steps-1)*dr, z = z1).
    - When `open_underneath=True`, emits a parallel sloped ramp slab (`make_sloped_ramp_slab`)
      rather than a solid vertical wedge, leaving the open air under elevated stairs 100% clear!
    """
    dz = (z1 - z0) / steps
    if dz > 18.0 + 1e-6:
        raise ValueError(f"Stair '{name}' step rise {dz}u exceeds Quake STEPSIZE (18u)")

    brushes: list[Brush] = []
    if direction in ("+y", "-y"):
        span = y1 - y0
    elif direction in ("+x", "-x"):
        span = x1 - x0
    else:
        raise ValueError(f"Bad stair direction: {direction}")
    dr = span / steps

    for i in range(steps):
        step_top = z0 + (i + 1) * dz
        if open_underneath:
            # Sloped underside clears 144u+ headroom underneath upper stairs!
            step_bot = max(z0 - slab_thickness, z0 + i * dz - slab_thickness)
        else:
            step_bot = z0
        if direction == "+y":
            sy0, sy1 = y0 + i * dr, y0 + (i + 1) * dr
            sx0, sx1 = x0, x1
        elif direction == "-y":
            sy1, sy0 = y1 - i * dr, y1 - (i + 1) * dr
            sx0, sx1 = x0, x1
        elif direction == "+x":
            sx0, sx1 = x0 + i * dr, x0 + (i + 1) * dr
            sy0, sy1 = y0, y1
        else:  # "-x"
            sx1, sx0 = x1 - i * dr, x1 - (i + 1) * dr
            sy0, sy1 = y0, y1

        brushes.append(
            make_box(
                sx0,
                sy0,
                step_bot,
                sx1,
                sy1,
                step_top,
                {
                    "top": tread_tex,
                    "bottom": side_tex if open_underneath else "common/caulk",
                    "sides": riser_tex,
                },
                detail=True,
                tag=f"{name}_step_{i}",
                role="stair",
                tier=tier_from,
            )
        )

    # Exact nose-tangent weapon-clip ramp (sloped slab when open_underneath=True, solid wedge otherwise)
    if direction == "+y":
        cx0, cy0, cx1, cy1 = x0, y0 - dr, x1, y1 - dr
    elif direction == "-y":
        cx0, cy0, cx1, cy1 = x0, y0 + dr, x1, y1 + dr
    elif direction == "+x":
        cx0, cy0, cx1, cy1 = x0 - dr, y0, x1 - dr, y1
    else:  # "-x"
        cx0, cy0, cx1, cy1 = x0 + dr, y0, x1 + dr, y1

    if open_underneath:
        clip_ramp = make_sloped_ramp_slab(
            cx0,
            cy0,
            z0,
            cx1,
            cy1,
            z1,
            direction,
            step_run=dr,
            step_rise=dz,
            tex=clip_tex,
            detail=True,
            tag=f"{name}_weapclip_ramp",
            role="weapclip",
            tier=tier_from,
        )
    else:
        clip_ramp = make_wedge_ramp(
            cx0,
            cy0,
            z0,
            cx1,
            cy1,
            z1,
            direction,
            clip_tex,
            detail=True,
            tag=f"{name}_weapclip_ramp",
            role="weapclip",
            tier=tier_from,
        )
    brushes.append(clip_ramp)

    spec = StairSpec(
        name=name,
        direction=direction,
        x0=x0,
        y0=y0,
        x1=x1,
        y1=y1,
        z0=z0,
        z1=z1,
        steps=steps,
        clip_bounds_min=clip_ramp.bounds_min,
        clip_bounds_max=clip_ramp.bounds_max,
        tier_from=tier_from,
        tier_to=tier_to,
        open_underneath=open_underneath,
    )
    return brushes, spec


@dataclass
class Entity:
    """A Quake .map entity (point entity or brush entity)."""

    classname: str
    properties: dict[str, str] = field(default_factory=dict)
    brushes: list[Brush] = field(default_factory=list)

    def origin_vec(self) -> Vec3 | None:
        raw = self.properties.get("origin")
        if not raw:
            return None
        parts = [float(p) for p in raw.split()]
        if len(parts) != 3:
            return None
        return (parts[0], parts[1], parts[2])

    def to_map_block(self) -> str:
        lines = ["{", f'"classname" "{self.classname}"']
        for k, v in self.properties.items():
            if k == "classname":
                continue
            lines.append(f'"{k}" "{v}"')
        for brush in self.brushes:
            lines.append(brush.to_map_block())
        lines.append("}")
        return "\n".join(lines)


@dataclass
class JumpPadSpec:
    """Metadata for a trigger_push -> target_position jump pad."""

    name: str
    targetname: str
    pad_center: Vec3
    trigger_min: Vec3
    trigger_max: Vec3
    target_pos: Vec3
    tier_from: int
    tier_to: int
    expected_landing_z: float


@dataclass
class MapDocument:
    """Complete parametric Quake Live map document with structural/entity truth."""

    worldspawn: Entity
    entities: list[Entity] = field(default_factory=list)
    stairs: list[StairSpec] = field(default_factory=list)
    jump_pads: list[JumpPadSpec] = field(default_factory=list)
    pier_centers: list[tuple[float, float, float, float]] = field(default_factory=list)  # (cx, cy, half_size, z_top)

    def all_brushes(self) -> Iterable[Brush]:
        yield from self.worldspawn.brushes
        for ent in self.entities:
            yield from ent.brushes

    def solid_player_brushes(self) -> list[Brush]:
        return [b for b in self.worldspawn.brushes if b.is_solid_for_player]

    def to_map_text(self) -> str:
        blocks = [self.worldspawn.to_map_block()]
        for ent in self.entities:
            blocks.append(ent.to_map_block())
        return "\n".join(blocks) + "\n"
