"""Integration tests for the Antigravity-native CLI (`vfx_cli.py`) and Global Skill wrapper."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

SKILL_CLI = (
    Path(__file__).resolve().parent.parent
    / "antigravity_skill"
    / "unity-vfx-pipeline"
    / "scripts"
    / "vfx_cli.py"
)


class TestAntigravityCLI(unittest.TestCase):
    def test_prep_and_build_create_and_patch_via_global_skill_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            unity_root = tmp_path / "UnityProj"
            unity_root.mkdir()
            work_dir = tmp_path / "work"

            # Create sample client reference image
            ref_img = tmp_path / "ref.png"
            Image.new("RGB", (1024, 1024), (255, 130, 20)).save(ref_img)

            # 1. Run `prep` from an unrelated CWD to verify global skill portability
            prep_proc = subprocess.run(
                [
                    sys.executable,
                    str(SKILL_CLI),
                    "prep",
                    "--query",
                    "fire radial glow burst",
                    "--ref",
                    str(ref_img),
                    "--work-dir",
                    str(work_dir),
                ],
                cwd=str(tmp_path),
                capture_output=True,
                text=True,
                check=True,
            )
            prep_out = json.loads(prep_proc.stdout)
            self.assertEqual(prep_out["status"], "ok")
            self.assertTrue(Path(prep_out["prep_context_path"]).exists())
            self.assertTrue(Path(prep_out["processed_image_path"]).exists())

            # 2. Write valid spec.json (simulating isolated Flash subagent output)
            spec_path = work_dir / "spec.json"
            spec_path.write_text(
                json.dumps(
                    {
                        "vfx_name": "FireBurst_SkillTest",
                        "archetype": "impact_radial",
                        "duration": 1.2,
                        "looping": False,
                        "scale_meters": 1.5,
                        "render_pipeline": "URP",
                        "layers": [
                            {
                                "layer_id": "core",
                                "emitter_template": "tpl_billboard_burst_core",
                                "timing": {
                                    "delay": 0.0,
                                    "lifetime_min": 0.12,
                                    "lifetime_max": 0.2,
                                    "burst_count": 2,
                                },
                                "transform": {
                                    "size_min": 1.0,
                                    "size_max": 1.4,
                                    "speed_min": 0.0,
                                    "speed_max": 0.0,
                                    "shape_radius": 0.05,
                                },
                                "color": {
                                    "blend_mode": "Additive",
                                    "hdr_intensity": 3.0,
                                    "gradient_hex": ["#FFFFFF", "#FF7B1C"],
                                },
                                "assets": [
                                    {
                                        "slot": "main_tex",
                                        "source": "vfxmento_texture",
                                        "generator_id": "Glow",
                                        "size": 512,
                                    }
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            # 3. Run `build --mode create`
            payload_out = work_dir / "unity_payload.json"
            build_proc = subprocess.run(
                [
                    sys.executable,
                    str(SKILL_CLI),
                    "build",
                    "--mode",
                    "create",
                    "--input",
                    str(spec_path),
                    "--out",
                    str(payload_out),
                    "--unity-root",
                    str(unity_root),
                    "--dry-run-assets",
                ],
                cwd=str(tmp_path),
                capture_output=True,
                text=True,
                check=True,
            )
            build_out = json.loads(build_proc.stdout)
            self.assertEqual(build_out["status"], "ok")
            self.assertEqual(
                build_out["target_prefab"], "Assets/VFX/Generated/FireBurst_SkillTest.prefab"
            )
            payload_json = json.loads(payload_out.read_text(encoding="utf-8"))
            self.assertIn("resolved_assets", payload_json["layers"][0])

            # 4. Run `build --mode patch` with invalid layer_path -> expect exit code 3 + crisp error
            ast_path = work_dir / "ast.json"
            ast_path.write_text(
                json.dumps(
                    {
                        "prefab_path": "Assets/ClientVFX/Slash.prefab",
                        "root_name": "Slash",
                        "total_layers": 1,
                        "layers": [
                            {
                                "layer_path": "Slash/Arc",
                                "duration": 0.5,
                                "looping": False,
                                "lifetime_summary": "0.2",
                                "size_summary": "1.0",
                                "speed_summary": "0",
                                "emission_summary": "rate=0",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            bad_patch = work_dir / "bad_patch.json"
            bad_patch.write_text(
                json.dumps(
                    {
                        "target_prefab": "Assets/ClientVFX/Slash.prefab",
                        "ops": [
                            {
                                "op": "recolor_layer",
                                "layer_path": "Slash/WrongLayer",
                                "gradient_hex": ["#FFFFFF", "#00FFAA"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            fail_proc = subprocess.run(
                [
                    sys.executable,
                    str(SKILL_CLI),
                    "build",
                    "--mode",
                    "patch",
                    "--input",
                    str(bad_patch),
                    "--out",
                    str(work_dir / "bad_out.json"),
                    "--unity-root",
                    str(unity_root),
                    "--ast",
                    str(ast_path),
                    "--dry-run-assets",
                ],
                cwd=str(tmp_path),
                capture_output=True,
                text=True,
            )
            self.assertEqual(fail_proc.returncode, 3)
            self.assertIn("ERROR[LINT]", fail_proc.stderr)
            self.assertIn("Slash/Arc", fail_proc.stderr)


if __name__ == "__main__":
    unittest.main()
