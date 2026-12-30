"""Unit & integration test suite for Slag Kiln geometry, physics, validation & compiled artifacts."""

from __future__ import annotations

import copy
import io
import json
import math
import os
import re
import shutil
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from slagkiln.analyzer import analyze_connectivity_graph, format_analysis_report
from slagkiln.cli import build_parser
from slagkiln.cli import main as cli_main
from slagkiln.config import (
    ProjectConfig,
    detect_nrc_bin_dir,
    detect_ql_dir,
    detect_steam_id,
)
from slagkiln.geometry import (
    Face,
    JumpPadSpec,
    make_box,
    make_chamfered_box,
    make_octagonal_prism,
    make_staircase,
    make_wall_bumper_clip,
    make_wedge_ramp,
    oriented_face,
)
from slagkiln.layout import build_arena_text, build_slagkiln_map
from slagkiln.levelshot import generate_levelshots
from slagkiln.manifest import build_replay_manifest, verify_replay_manifest, write_replay_manifest_atomic
from slagkiln.validator import (
    _jpeg_dimensions,
    has_clear_los,
    simulate_jumppad,
    validate_compiled_artifacts,
    validate_map_document,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestGeometryPrimitives(unittest.TestCase):
    def test_box_winding_and_containment(self) -> None:
        b = make_box(-64, -32, 0, 64, 32, 128, "base_wall/concrete_dark", tag="test_box")
        self.assertEqual(b.validate_winding(), [])
        self.assertTrue(b.contains_point((0, 0, 64)))
        self.assertFalse(b.contains_point((65, 0, 64)))
        self.assertTrue(b.intersects_aabb((-10, -10, 10), (10, 10, 20)))
        self.assertFalse(b.intersects_aabb((70, -10, 10), (90, 10, 20)))

    def test_flipped_face_detected_by_winding_validator(self) -> None:
        b = make_box(0, 0, 0, 64, 64, 64, "base_wall/concrete_dark", tag="flipped_test")
        f = b.faces[0]
        # Swap p0 and p2 -> flips normal inward!
        b.faces[0] = Face(p0=f.p2, p1=f.p1, p2=f.p0, texture=f.texture)
        errs = b.validate_winding()
        self.assertTrue(len(errs) >= 1, "Flipped face normal must fail validate_winding()")

    def test_wedge_ramps_all_four_directions(self) -> None:
        for direction in ("+x", "-x", "+y", "-y"):
            w = make_wedge_ramp(0, 0, 0, 128, 128, 64, direction, "common/weapclip", tag=f"w_{direction}")
            self.assertEqual(w.validate_winding(), [], f"Wedge {direction} failed winding check")
            # Interior point strictly inside
            self.assertTrue(w.contains_point(w.interior_point()))
            # Above the low end must be OUTSIDE the wedge
            if direction == "+y":
                self.assertFalse(w.contains_point((64, 16, 56)))
                self.assertTrue(w.contains_point((64, 112, 16)))
            elif direction == "-y":
                self.assertFalse(w.contains_point((64, 112, 56)))
                self.assertTrue(w.contains_point((64, 16, 16)))
            elif direction == "+x":
                self.assertFalse(w.contains_point((16, 64, 56)))
                self.assertTrue(w.contains_point((112, 64, 16)))
            elif direction == "-x":
                self.assertFalse(w.contains_point((112, 64, 56)))
                self.assertTrue(w.contains_point((16, 64, 16)))

    def test_octagonal_prism_winding_and_bevel_cuts_corners(self) -> None:
        octa = make_octagonal_prism(0, 0, 48, 16, 0, 256, "ql/concrete_black", tag="pier_test")
        self.assertEqual(octa.validate_winding(), [])
        self.assertTrue(octa.contains_point((0, 0, 128)))
        # Corner (47, 47, 128) is sliced off by the 16u chamfer!
        self.assertFalse(octa.contains_point((47, 47, 128)))
        # Mid-side (46, 0, 128) is inside!
        self.assertTrue(octa.contains_point((46, 0, 128)))

    def test_invalid_inputs_raise_value_error(self) -> None:
        with self.assertRaises(ValueError):
            make_box(10, 0, 0, 10, 64, 64, "common/caulk")
        with self.assertRaises(ValueError):
            make_octagonal_prism(0, 0, 32, 32, 0, 64, "common/caulk")
        with self.assertRaises(ValueError):
            oriented_face((0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0), "common/caulk")
        with self.assertRaises(ValueError):
            # 100u climb in 5 steps = 20u > 18u STEPSIZE
            make_staircase("too_steep", 0, 0, 128, 160, 0, 100, "+y", steps=5)

    def test_staircase_weapclip_encloses_every_step_nose(self) -> None:
        for d in ("+x", "-x", "+y", "-y"):
            brushes, _spec = make_staircase(f"st_{d}", 0, 0, 320, 320, 0, 160, d, steps=10)
            for b in brushes:
                self.assertEqual(b.validate_winding(), [])
            clip = next(b for b in brushes if b.role == "weapclip")
            dr = 32.0
            for i in range(10):
                nz = (i + 1) * 16.0
                if d == "+y":
                    nose = (160.0, i * dr, nz)
                elif d == "-y":
                    nose = (160.0, 320.0 - i * dr, nz)
                elif d == "+x":
                    nose = (i * dr, 160.0, nz)
                else:
                    nose = (320.0 - i * dr, 160.0, nz)
                self.assertTrue(clip.contains_point(nose, eps=0.5), f"Nose {i} of {d} stair not covered")

    def test_open_underneath_staircase_clip_leaves_open_air_below(self) -> None:
        for d in ("+x", "-x", "+y", "-y"):
            brushes, spec = make_staircase(
                f"open_st_{d}", 0, 0, 320, 320, 160, 320, d, steps=10, open_underneath=True
            )
            self.assertTrue(spec.open_underneath)
            for b in brushes:
                self.assertEqual(b.validate_winding(), [])
            clip = next(b for b in brushes if b.role == "weapclip")
            dr = 32.0
            # Every step nose must still be enclosed
            for i in range(10):
                nz = 160.0 + (i + 1) * 16.0
                if d == "+y":
                    nose = (160.0, i * dr, nz)
                elif d == "-y":
                    nose = (160.0, 320.0 - i * dr, nz)
                elif d == "+x":
                    nose = (i * dr, 160.0, nz)
                else:
                    nose = (320.0 - i * dr, 160.0, nz)
                self.assertTrue(clip.contains_point(nose, eps=0.5))
            # Open space visually beneath step 8 (Z=200 vs step 8 bottom Z=272) MUST be open air!
            if d == "+x":
                under_pt = (8.5 * dr, 160.0, 200.0)
            elif d == "-x":
                under_pt = (320.0 - 8.5 * dr, 160.0, 200.0)
            elif d == "+y":
                under_pt = (160.0, 8.5 * dr, 200.0)
            else:
                under_pt = (160.0, 320.0 - 8.5 * dr, 200.0)
            self.assertFalse(clip.contains_point(under_pt), f"Open stair {d} clip blocked air at {under_pt}")

    def test_wall_bumper_clip_and_chamfered_box(self) -> None:
        for side, wall_c in (("west", -1152.0), ("east", 1152.0), ("south", -896.0), ("north", 896.0)):
            bump = make_wall_bumper_clip(side, wall_c, 33.0, 0.0, 12.0, 44.0, 160.0, 512.0, tag=f"b_{side}")
            self.assertEqual(bump.validate_winding(), [])
            if side == "west":
                self.assertGreaterEqual(bump.bounds_min[0], wall_c)
                self.assertTrue(bump.contains_point((-1140.0, 0.0, 256.0)))
                self.assertFalse(bump.contains_point((-1120.0, 40.0, 256.0)))
            elif side == "east":
                self.assertLessEqual(bump.bounds_max[0], wall_c)
        cb = make_chamfered_box(-64, -16, 0, 64, 16, 64, 8, top_tex="base_trim/deeprust", side_tex="base_wall/concrete_dark2")
        self.assertEqual(cb.validate_winding(), [])
        self.assertTrue(cb.contains_point((0, 0, 32)))
        self.assertFalse(cb.contains_point((63, 15, 32)))  # 45-degree corner chamfered off!

    def test_has_clear_los_exact_catches_thin_slab_and_ignores_grazing(self) -> None:
        thin_slab = make_box(-128, -128, 144, 128, 128, 160, "base_floor/metalbridge06", role="deck", tag="slab")
        # Long oblique ray piercing a thin 16u deck slab MUST be blocked
        self.assertFalse(has_clear_los((0, -800, 50), (0, 800, 260), [thin_slab]))
        # Ray skimming tangentially outside the top face (Z=160) must NOT falsely block
        self.assertTrue(has_clear_los((0, -256, 160), (0, 256, 160), [thin_slab]))
        # Unobstructed ray well above the slab is clear
        self.assertTrue(has_clear_los((0, -256, 200), (0, 256, 200), [thin_slab]))
        # Short segment (< 0.5u) strictly buried inside solid geometry MUST still be blocked
        solid_block = make_box(0, 0, 0, 100, 100, 100, "base_wall/concrete_dark", role="trim", tag="solid_block")
        self.assertFalse(has_clear_los((50, 50, 50), (50.3, 50, 50), [solid_block]))
        # Invisible clip/caulk-only brushes must NOT falsely count as opaque visual blockers
        caulk_box = make_box(-64, -64, 0, 64, 64, 128, "common/caulk", role="pier", tag="caulk_viscore")
        clip_box = make_box(-64, -64, 0, 64, 64, 128, "common/clip", role="world", tag="clip_only")
        self.assertTrue(has_clear_los((-200, 0, 64), (200, 0, 64), [caulk_box, clip_box]))


class TestJumpPadPhysics(unittest.TestCase):
    def test_exact_ballistic_apex_and_obstruction_detection(self) -> None:
        deck = make_box(128, -128, 144, 512, 128, 160, "base_floor/metalbridge06", role="deck", tag="deck")
        pad = JumpPadSpec(
            name="test_jp",
            targetname="t_test",
            pad_center=(0, 0, 8),
            trigger_min=(-32, -32, 8),
            trigger_max=(32, 32, 40),
            target_pos=(200, 0, 224),
            tier_from=0,
            tier_to=1,
            expected_landing_z=160.0,
        )
        rep = simulate_jumppad(pad, [deck])
        self.assertEqual(rep.collisions, [])
        self.assertIsNotNone(rep.landing_pos)
        self.assertAlmostEqual(rep.landing_pos[2], 160.0, places=1)
        expected_t = math.sqrt((224.0 - 24.0) / 400.0)
        self.assertAlmostEqual(rep.apex_time, expected_t, places=4)

        # Now insert a low ceiling beam directly in the arc -> MUST catch collision!
        blocker = make_box(64, -64, 180, 128, 64, 210, "base_wall/concrete_dark", role="trim", tag="low_beam")
        rep_blocked = simulate_jumppad(pad, [deck, blocker])
        self.assertTrue(len(rep_blocked.collisions) > 0, "Ceiling obstruction in arc must be caught")

    def test_degenerate_low_target_rejected(self) -> None:
        pad = JumpPadSpec(
            name="bad_jp",
            targetname="t_bad",
            pad_center=(0, 0, 8),
            trigger_min=(-32, -32, 8),
            trigger_max=(32, 32, 40),
            target_pos=(200, 0, 16),  # below trigger center z=24!
            tier_from=0,
            tier_to=1,
            expected_landing_z=160.0,
        )
        rep = simulate_jumppad(pad, [])
        self.assertTrue(len(rep.collisions) > 0)


class TestConfigAndSanitization(unittest.TestCase):
    def test_env_and_cli_overrides(self) -> None:
        with mock.patch.dict(
            os.environ,
            {"QL_DIR": "/tmp/fake_ql", "QL_STEAM_ID": "12345678901234567", "NRC_BIN_DIR": "/tmp/fake_nrc"},
            clear=False,
        ):
            self.assertEqual(detect_ql_dir(), Path("/tmp/fake_ql"))
            self.assertEqual(detect_steam_id(Path("/tmp/fake_ql")), "12345678901234567")
            self.assertEqual(detect_nrc_bin_dir(), Path("/tmp/fake_nrc"))
            # Explicit CLI override beats env var
            self.assertEqual(detect_steam_id(Path("/tmp/fake_ql"), override="99999999999999999"), "99999999999999999")

    def test_no_hardcoded_personal_steam_id_in_source(self) -> None:
        steam64_re = re.compile(r"\b7656119\d{10}\b")
        for py_file in (PROJECT_ROOT / "slagkiln").rglob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            self.assertIsNone(steam64_re.search(content), f"Hardcoded SteamID found in {py_file}")

    def test_cli_accepts_flags_before_and_after_subcommand(self) -> None:
        parser = build_parser()
        args_after = parser.parse_args(["build", "--fast-light", "--ql-dir", "/tmp/ql_a", "--build-dir", "/tmp/b_a"])
        self.assertEqual(args_after.command, "build")
        self.assertTrue(args_after.fast_light)
        self.assertEqual(args_after.ql_dir, Path("/tmp/ql_a"))
        self.assertEqual(args_after.build_dir, Path("/tmp/b_a"))

        args_before = parser.parse_args(["--fast-light", "--ql-dir", "/tmp/ql_b", "build"])
        self.assertEqual(args_before.command, "build")
        self.assertTrue(args_before.fast_light)
        self.assertEqual(args_before.ql_dir, Path("/tmp/ql_b"))

    def test_validator_fails_when_pak00_missing_and_deploy_fails_on_bad_ql_dir(self) -> None:
        doc = build_slagkiln_map()
        bad_cfg = ProjectConfig.resolve(ql_dir="/tmp/nonexistent_ql_dir_for_test_999")
        checks = {r.name: r for r in validate_map_document(doc, bad_cfg)}
        self.assertIn("pak00_asset_validation", checks)
        self.assertFalse(checks["pak00_asset_validation"].passed)

        rc = cli_main(["deploy", "--ql-dir", "/tmp/nonexistent_ql_dir_for_test_999"])
        self.assertNotEqual(rc, 0)

        with tempfile.TemporaryDirectory() as td:
            rc_gen = cli_main(["generate", "--build-dir", td])
            self.assertEqual(rc_gen, 0)
            self.assertTrue((Path(td) / "vfs" / "baseq3" / "maps" / "slagkiln.map").is_file())


class TestSlagKilnFullMapAndArtifacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = ProjectConfig.resolve(project_root=PROJECT_ROOT)
        cls.doc = build_slagkiln_map()

    def test_worldspawn_required_keys_and_balanced_map_braces(self) -> None:
        ws = self.doc.worldspawn.properties
        self.assertEqual(ws.get("_minvertexlight"), "25")
        self.assertEqual(ws.get("message"), "Slag Kiln")
        txt = self.doc.to_map_text()
        self.assertEqual(txt.count("{"), txt.count("}"), "Unbalanced braces in generated .map")
        arena = build_arena_text()
        self.assertIn('"slagkiln"', arena)
        self.assertIn("ca", arena)

    def test_no_visible_brush_3d_overlaps_zfighting(self) -> None:
        """Ensure zero accidental 3D volume intersections among visible worldspawn brushes."""
        visible = [
            b
            for b in self.doc.worldspawn.brushes
            if b.role not in ("weapclip", "trigger") and not b.tag.endswith("_viscore")
        ]
        overlaps: list[str] = []
        eps = 0.5
        for i in range(len(visible)):
            a = visible[i]
            for j in range(i + 1, len(visible)):
                b = visible[j]
                if (
                    a.bounds_min[0] < b.bounds_max[0] - eps
                    and a.bounds_max[0] > b.bounds_min[0] + eps
                    and a.bounds_min[1] < b.bounds_max[1] - eps
                    and a.bounds_max[1] > b.bounds_min[1] + eps
                    and a.bounds_min[2] < b.bounds_max[2] - eps
                    and a.bounds_max[2] > b.bounds_min[2] + eps
                ):
                    overlaps.append(f"{a.tag} overlaps {b.tag}")
        self.assertEqual(overlaps, [], f"Overlapping visible brushes found: {overlaps[:10]}")

    def test_validator_catches_missing_stair_weapclip(self) -> None:
        broken_doc = copy.deepcopy(self.doc)
        broken_doc.worldspawn.brushes = [
            b for b in broken_doc.worldspawn.brushes if b.tag != "sw_lower_stairs_weapclip_ramp"
        ]
        res = {r.name: r for r in validate_map_document(broken_doc, self.cfg)}
        self.assertFalse(res["staircase_weapclip_audit"].passed)

    def test_ca_spawn_los_audit_zero_open_and_detects_violation(self) -> None:
        checks = {r.name: r for r in validate_map_document(self.doc, self.cfg)}
        self.assertIn("ca_spawn_los_audit", checks)
        self.assertTrue(
            checks["ca_spawn_los_audit"].passed,
            f"ca_spawn_los_audit failed: {checks['ca_spawn_los_audit'].summary} | {checks['ca_spawn_los_audit'].details}",
        )
        self.assertIn("0/64 open", checks["ca_spawn_los_audit"].summary)

        # Verify exact 180-degree rotational symmetry, DM separation, and zero cross-team LOS across
        # full 30x30x56 hitboxes (feet, resting +18u, origin +26u, ClientSpawn +35u), jumping (+66u),
        # and independent +/-32u horizontal strafe offsets.
        reds = [e for e in self.doc.entities if e.classname == "team_CTF_redplayer"]
        blues = [e for e in self.doc.entities if e.classname == "team_CTF_blueplayer"]
        dms = [e.origin_vec() for e in self.doc.entities if e.classname == "info_player_deathmatch"]
        self.assertEqual(len(reds), 8)
        self.assertEqual(len(blues), 8)
        red_vecs = [(r.origin_vec(), int(r.properties["angle"])) for r in reds]
        blue_vecs = [(b.origin_vec(), int(b.properties["angle"])) for b in blues]
        blue_lookup = {(bo, ang) for bo, ang in blue_vecs if bo is not None}
        for ro, ang in red_vecs:
            if ro is None:
                self.fail("Red spawn missing origin vector")
            expected_blue = ((-ro[0], -ro[1], ro[2]), (ang + 180) % 360)
            self.assertIn(expected_blue, blue_lookup, f"Missing 180-deg symmetric Blue partner for Red {ro}")
            for dm_o in dms:
                if dm_o is not None:
                    self.assertGreaterEqual(
                        math.dist(ro, dm_o),
                        96.0,
                        f"CA Red spawn {ro} sits too close to DM spawn {dm_o}",
                    )

        all_brushes = list(self.doc.all_brushes())
        solids = self.doc.solid_player_brushes()
        hitbox_corners = [
            (dx, dy, dz)
            for dx in (-15.0, 15.0)
            for dy in (-15.0, 15.0)
            for dz in (-30.0, 18.0, 26.0, 35.0)
        ]
        for ro, _ in red_vecs:
            if ro is None:
                self.fail("Red spawn missing origin vector")
            r_strafe_pts = [
                (ro[0] + dx, ro[1] + dy, ro[2] + dz)
                for dx in (-32.0, 0.0, 32.0)
                for dy in (-32.0, 0.0, 32.0)
                for dz in (18.0, 26.0)
                if not any(b.contains_point((ro[0] + dx, ro[1] + dy, ro[2])) for b in solids)
            ]
            for bo, _ in blue_vecs:
                if bo is None:
                    self.fail("Blue spawn missing origin vector")
                # Full standing/origin/ClientSpawn 30x30x56 hitbox-to-hitbox check
                for rdx, rdy, rdz in hitbox_corners:
                    for bdx, bdy, bdz in hitbox_corners:
                        self.assertFalse(
                            has_clear_los(
                                (ro[0] + rdx, ro[1] + rdy, ro[2] + rdz),
                                (bo[0] + bdx, bo[1] + bdy, bo[2] + bdz),
                                all_brushes,
                            ),
                            f"Open CA hitbox LOS: Red {ro}+({rdx},{rdy},{rdz}) <-> Blue {bo}+({bdx},{bdy},{bdz})",
                        )
                # Jumping at spawn (+48u jump -> +66u eye)
                for rdz, bdz in ((66.0, 66.0), (66.0, 24.0), (24.0, 66.0)):
                    self.assertFalse(
                        has_clear_los((ro[0], ro[1], ro[2] + rdz), (bo[0], bo[1], bo[2] + bdz), all_brushes),
                        f"Open CA jump-peek LOS: Red {ro} (+{rdz}) <-> Blue {bo} (+{bdz})",
                    )
                # Independent +/-32u horizontal strafe offsets
                b_strafe_pts = [
                    (bo[0] + dx, bo[1] + dy, bo[2] + dz)
                    for dx in (-32.0, 0.0, 32.0)
                    for dy in (-32.0, 0.0, 32.0)
                    for dz in (18.0, 26.0)
                    if not any(b.contains_point((bo[0] + dx, bo[1] + dy, bo[2])) for b in solids)
                ]
                for pt_r in r_strafe_pts:
                    for pt_b in b_strafe_pts:
                        self.assertFalse(
                            has_clear_los(pt_r, pt_b, all_brushes),
                            f"Open CA +/-32u strafe LOS: Red {pt_r} <-> Blue {pt_b}",
                        )

        # Negative test 1: placing a Red and Blue spawn in direct cross-atrium view MUST fail ca_spawn_los_audit
        broken_doc = copy.deepcopy(self.doc)
        first_red = next(e for e in broken_doc.entities if e.classname == "team_CTF_redplayer")
        first_blue = next(e for e in broken_doc.entities if e.classname == "team_CTF_blueplayer")
        first_red.properties["origin"] = "0 -480 192"
        first_blue.properties["origin"] = "0 480 192"
        broken_checks = {r.name: r for r in validate_map_document(broken_doc, self.cfg)}
        self.assertFalse(broken_checks["ca_spawn_los_audit"].passed)
        self.assertTrue(len(broken_checks["ca_spawn_los_audit"].details) >= 1)

        # Negative test 2: razor-thin hitbox-corner leak (like old R0=(-1056,-800,32) <-> B4=(-480,448,192)) MUST fail!
        hitbox_leak_doc = copy.deepcopy(self.doc)
        r_leak = next(e for e in hitbox_leak_doc.entities if e.classname == "team_CTF_redplayer")
        b_leak = next(e for e in hitbox_leak_doc.entities if e.classname == "team_CTF_blueplayer")
        r_leak.properties["origin"] = "-1056 -800 32"
        b_leak.properties["origin"] = "-480 448 192"
        leak_checks = {r.name: r for r in validate_map_document(hitbox_leak_doc, self.cfg)}
        self.assertFalse(leak_checks["ca_spawn_los_audit"].passed)
        self.assertTrue(any("hitbox" in d.lower() or "los" in d.lower() for d in leak_checks["ca_spawn_los_audit"].details))

    def test_all_document_and_compiled_artifact_checks_pass(self) -> None:
        checks = validate_map_document(self.doc, self.cfg) + validate_compiled_artifacts(self.cfg)
        self.assertGreaterEqual(len(checks), 13)
        for chk in checks:
            self.assertTrue(chk.passed, f"Check {chk.name} failed: {chk.summary} | {chk.details}")

    def test_light_log_has_zero_culled_direct_lights(self) -> None:
        light_log = (self.cfg.build_dir / "logs" / "light.log").read_text(encoding="utf-8")
        # In the initial SetupGrid block (before Radiosity bounces), 0 direct lights should be culled!
        setup_block = light_log.split("--- TraceGrid ---", 1)[0]
        self.assertRegex(setup_block, r"\b0 culled lights\b")

    def test_compile_logs_have_zero_warnings_or_errors(self) -> None:
        logs_dir = self.cfg.build_dir / "logs"
        for name in ("bsp.log", "vis.log", "light.log", "aas.log"):
            log_path = logs_dir / name
            self.assertTrue(log_path.is_file(), f"Missing compile log {log_path}")
            txt = log_path.read_text(encoding="utf-8")
            bad_lines = [
                ln for ln in txt.splitlines()
                if any(tok in ln for tok in ("WARNING:", "ERROR:", "**** leaked ****", "microbrush"))
            ]
            self.assertEqual(bad_lines, [], f"Compile issues in {name}: {bad_lines[:5]}")

    def test_aas_has_all_four_jumppads_and_rocket_jump_routes(self) -> None:
        aas_log = (self.cfg.build_dir / "logs" / "aas.log").read_text(encoding="utf-8")
        self.assertRegex(aas_log, r"\b4 jump pad\b")
        self.assertRegex(aas_log, r"\b[1-9]\d* rocket jump\b")
        self.assertRegex(aas_log, r"\b[1-9]\d* walk\b")

    def test_schematics_exist_and_are_valid_png(self) -> None:
        for fname in ("slagkiln_floorplans.png", "slagkiln_elevations.png"):
            p = self.cfg.schematics_dir / fname
            self.assertTrue(p.is_file(), f"Missing schematic {p}")
            self.assertEqual(p.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_deterministic_seed_replay_manifest_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sk_man_") as td1, tempfile.TemporaryDirectory(prefix="sk_man2_") as td2:
            rc1 = cli_main(["generate", "--seed", "1337", "--build-dir", td1])
            rc2 = cli_main(["generate", "--seed", "1337", "--build-dir", td2])
            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)

            m1_path = Path(td1) / "replay_manifest.json"
            m2_path = Path(td2) / "replay_manifest.json"
            m1 = json.loads(m1_path.read_text(encoding="utf-8"))
            m2 = json.loads(m2_path.read_text(encoding="utf-8"))
            # Identical seed across two independent builds yields bit-identical manifest digests
            self.assertEqual(m1["seed"], 1337)
            self.assertEqual(m1["replay_id"], m2["replay_id"])
            self.assertEqual(m1["geometry_sha256"], m2["geometry_sha256"])
            self.assertEqual(m1["sources"], m2["sources"])

            # Different seed changes replay_id while preserving identical geometry_sha256
            m_other = build_replay_manifest(self.doc, seed=9999)
            self.assertNotEqual(m_other["replay_id"], m1["replay_id"])
            self.assertEqual(m_other["geometry_sha256"], m1["geometry_sha256"])

            # CLI manifest --verify passes on clean build
            buf = io.StringIO()
            with redirect_stdout(buf):
                vrc = cli_main(["manifest", "--verify", str(m1_path), "--build-dir", td1, "--json"])
            self.assertEqual(vrc, 0)
            self.assertTrue(json.loads(buf.getvalue())["verified"])

            # Tampering with generated .map on disk is caught by manifest --verify
            map_file = Path(td1) / "vfs" / "baseq3" / "maps" / "slagkiln.map"
            map_file.write_text(map_file.read_text(encoding="utf-8") + "\n// tampered\n", encoding="utf-8")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                vrc_bad = cli_main(["manifest", "--verify", str(m1_path), "--build-dir", td1, "--json"])
            self.assertEqual(vrc_bad, 1)
            vdata_bad = json.loads(buf2.getvalue())
            self.assertFalse(vdata_bad["verified"])
            self.assertTrue(any("on-disk" in m for m in vdata_bad["mismatches"]))

            # Tamper bypass / malformed input guards in verify_replay_manifest()
            m_empty_src = copy.deepcopy(m1)
            m_empty_src["sources"] = {}
            res_empty = verify_replay_manifest(m_empty_src, self.doc)
            self.assertFalse(res_empty["verified"])
            self.assertTrue(any("required source" in mm for mm in res_empty["mismatches"]))

            m_list_src = copy.deepcopy(m1)
            m_list_src["sources"] = ["x"]
            res_list = verify_replay_manifest(m_list_src, self.doc)
            self.assertFalse(res_list["verified"])

            for bad_seed in ("abc", True, None):
                m_bad_seed = copy.deepcopy(m1)
                m_bad_seed["seed"] = bad_seed
                res_bs = verify_replay_manifest(m_bad_seed, self.doc)
                self.assertFalse(res_bs["verified"])

            # Compiled artifact tamper detection (.pk3 / .bsp modified on disk or stripped from manifest)
            tcfg = ProjectConfig.resolve(project_root=PROJECT_ROOT, build_dir=Path(td2))
            tcfg.bsp_path.parent.mkdir(parents=True, exist_ok=True)
            tcfg.bsp_path.write_bytes(b"FAKE_BSP_V1")
            tcfg.pk3_path.write_bytes(b"FAKE_PK3_V1")
            m_comp = build_replay_manifest(self.doc, tcfg, seed=42)
            self.assertTrue(verify_replay_manifest(m_comp, self.doc, tcfg)["verified"])

            # Tamper .pk3 on disk -> caught!
            tcfg.pk3_path.write_bytes(b"TAMPERED_PK3")
            res_pk3_tamp = verify_replay_manifest(m_comp, self.doc, tcfg)
            self.assertFalse(res_pk3_tamp["verified"])
            self.assertTrue(any("compiled artifact 'pk3'" in mm for mm in res_pk3_tamp["mismatches"]))

            # Strip compiled_artifacts from manifest while files exist on disk -> caught!
            tcfg.pk3_path.write_bytes(b"FAKE_PK3_V1")
            m_stripped = copy.deepcopy(m_comp)
            m_stripped["compiled_artifacts"] = {}
            res_strip = verify_replay_manifest(m_stripped, self.doc, tcfg)
            self.assertFalse(res_strip["verified"])

            # Mutually exclusive CLI flags exit 2
            with self.assertRaises(SystemExit) as cm_man:
                cli_main(["manifest", "--verify", str(m1_path), "--out", str(m2_path)])
            self.assertEqual(cm_man.exception.code, 2)
            with self.assertRaises(SystemExit) as cm_ana:
                cli_main(["--analyze", "validate"])
            self.assertEqual(cm_ana.exception.code, 2)

    def test_connectivity_reachability_graph_analyzer_and_cli(self) -> None:
        report = analyze_connectivity_graph(self.doc, self.cfg)
        self.assertEqual(report["map_name"], "slagkiln")
        self.assertTrue(report["reachability"]["strongly_connected"])
        self.assertEqual(report["reachability"]["scc_count"], 1)
        self.assertEqual(report["reachability"]["dead_end_nodes"], [])
        self.assertEqual(report["reachability"]["unreachable_key_pairs"], 0)
        self.assertTrue(report["reachability"]["all_tiers_mutually_reachable"])
        self.assertTrue(report["symmetry"]["is_180_symmetric"])
        self.assertEqual(len(report["vertical_connectors"]["stairs"]), 4)
        self.assertEqual(len(report["vertical_connectors"]["jump_pads"]), 4)
        self.assertTrue(all(j["clean_arc"] for j in report["vertical_connectors"]["jump_pads"]))
        self.assertTrue(len(report["vertical_connectors"]["top_bottlenecks"]) >= 1)
        self.assertTrue(report["aas_routes"]["available"])
        self.assertEqual(report["aas_routes"]["jump_pad"], 4)

        txt = format_analysis_report(report)
        self.assertIn("Slag Kiln v1.1.0", txt)
        self.assertIn("strongly_connected=True", txt)

        # Top-level --analyze --json CLI flag works without subcommand
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--analyze", "--json"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertTrue(parsed["reachability"]["strongly_connected"])

    def test_validator_improvements_and_atomic_levelshots(self) -> None:
        # Stacked entity origin detection
        mut = copy.deepcopy(self.doc)
        first_item = next(e for e in mut.entities if e.classname.startswith("item_"))
        mut.entities.append(copy.deepcopy(first_item))
        checks = {r.name: r for r in validate_map_document(mut, self.cfg)}
        self.assertFalse(checks["entity_embedding_audit"].passed)
        self.assertTrue(any("Stacked entity origin" in d for d in checks["entity_embedding_audit"].details))

        # Corrupt JPEG segment length 0 or 0x0 SOF dimensions must return None cleanly
        self.assertIsNone(_jpeg_dimensions(b"\xff\xd8\xff\xe0\x00\x00abc"))
        self.assertIsNone(_jpeg_dimensions(b"\xff\xd8\xff\xc0\x00\x0b\x08\x00\x00\x00\x00\x01\x01\x11\x00"))

        # Out-of-bounds BSP shader/drawsurface lumps & corrupt PK3 (BadZipFile) caught cleanly
        with tempfile.TemporaryDirectory(prefix="sk_bsp_") as td:
            tcfg = ProjectConfig.resolve(project_root=PROJECT_ROOT, build_dir=Path(td))
            tcfg.bsp_path.parent.mkdir(parents=True, exist_ok=True)
            hdr = bytearray(152)
            struct.pack_into("<4sI", hdr, 0, b"IBSP", 47)
            struct.pack_into("<II", hdr, 8 + 0 * 8, 999999, 256)
            struct.pack_into("<II", hdr, 8 + 1 * 8, 999999, 72)
            struct.pack_into("<II", hdr, 8 + 13 * 8, 999999, 104)
            tcfg.bsp_path.write_bytes(bytes(hdr))
            tcfg.pk3_path.write_bytes(b"NOT A ZIP FILE")
            arts = {r.name: r for r in validate_compiled_artifacts(tcfg)}
            self.assertFalse(arts["bsp_ibsp_v47_header"].passed)
            self.assertFalse(arts["pk3_package_integrity"].passed)
            self.assertTrue(any("Corrupt PK3" in d for d in arts["pk3_package_integrity"].details))

            # validate --json emits structured JSON even when failing on corrupt BSP + PK3
            buf = io.StringIO()
            with redirect_stdout(buf):
                vrc = cli_main(["validate", "--json", "--build-dir", td])
            self.assertEqual(vrc, 1)
            self.assertFalse(json.loads(buf.getvalue())["passed"])

        # Atomic levelshot generation & dimension verification in isolated /tmp
        if shutil.which("ffmpeg"):
            with tempfile.TemporaryDirectory(prefix="sk_ls_") as td:
                lcfg = ProjectConfig.resolve(project_root=PROJECT_ROOT, build_dir=Path(td))
                full_jpg, prev_jpg = generate_levelshots(self.doc, lcfg)
                self.assertEqual(_jpeg_dimensions(full_jpg.read_bytes()), (1920, 1080))
                self.assertEqual(_jpeg_dimensions(prev_jpg.read_bytes()), (256, 256))
                self.assertEqual(list(full_jpg.parent.glob(".*.tmp.*")), [])


if __name__ == "__main__":
    unittest.main()
