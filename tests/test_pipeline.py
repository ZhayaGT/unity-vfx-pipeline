"""Automated test suite for the Unity 6.3 URP + VFXMento AI VFX Pipeline."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

from vfx_pipeline.catalog_indexer import DEFAULT_VFXMENTO_ROOT, VFXMentoCatalogIndex
from vfx_pipeline.linter import TechArtBudget, lint_vfx_patch, lint_vfx_spec
from vfx_pipeline.orchestrator import PipelineConfig, VFXPipelineOrchestrator
from vfx_pipeline.preprocess import preprocess_reference
from vfx_pipeline.schemas import (
    AssetRequest,
    AssetSource,
    CompactLayerAST,
    CompactVFXAST,
    VFXSpec,
)
from vfx_pipeline.unity_mcp_client import AiGameDeveloperUnityBridge
from vfx_pipeline.vfxmento_runner import VFXMentoAssetCacheRunner


class FakeVLMClient:
    """Simulates a non-frontier structured JSON model and records all calls."""

    def __init__(self, responses: List[Dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.calls: List[Dict[str, Any]] = []

    def generate_structured_json(
        self,
        system_prompt: str,
        user_text: str,
        json_schema: Dict[str, Any],
        image_path: Optional[str] = None,
        reasoning_effort: str = "low",
    ) -> Dict[str, Any]:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_text": user_text,
                "image_path": image_path,
                "reasoning_effort": reasoning_effort,
            }
        )
        return self.responses.pop(0)


class TestPreprocess(unittest.TestCase):
    def test_static_image_downscale_and_palette_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Create a 1600x1200 dark image with bright orange-white radial core
            arr = np.zeros((1200, 1600, 3), dtype=np.uint8)
            arr[500:700, 700:900] = [255, 140, 20]
            arr[560:640, 760:840] = [255, 250, 230]
            src = tmp_path / "fire_ref.png"
            Image.fromarray(arr, mode="RGB").save(src)

            res = preprocess_reference([src], tmp_path / "out", max_edge=768)
            self.assertLessEqual(max(res.width, res.height), 768)
            self.assertFalse(res.is_temporal_grid)
            self.assertIn("Additive", res.estimated_blend)
            self.assertGreaterEqual(len(res.extracted_palette_hex), 2)
            self.assertTrue(Path(res.processed_image_path).exists())

    def test_animated_gif_packs_into_2x2_grid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            frames = []
            for intensity in (40, 240, 180, 60):
                arr = np.full((300, 300, 3), intensity, dtype=np.uint8)
                frames.append(Image.fromarray(arr, mode="RGB"))
            gif_path = tmp_path / "slash_anim.gif"
            frames[0].save(gif_path, save_all=True, append_images=frames[1:], duration=80, loop=0)

            res = preprocess_reference([gif_path], tmp_path / "out", max_edge=768)
            self.assertTrue(res.is_temporal_grid)
            self.assertEqual((res.width, res.height), (768, 768))


class TestCatalogAndCache(unittest.TestCase):
    def test_vfxmento_real_catalog_indexing_and_retrieval(self) -> None:
        if not (DEFAULT_VFXMENTO_ROOT / "bin" / "vfxmento.mjs").exists():
            self.skipTest("vfxmento local repo not present")

        with tempfile.TemporaryDirectory() as tmp:
            idx_path = Path(tmp) / "catalog_index.json"
            indexer = VFXMentoCatalogIndex(idx_path, vfxmento_root=DEFAULT_VFXMENTO_ROOT)
            counts = indexer.build_base_index()
            self.assertGreater(counts["textures"], 300)
            self.assertGreaterEqual(counts["models"], 2)
            self.assertTrue(indexer.has_texture("Glow"))
            self.assertTrue(indexer.has_model("vfx-sheet", "ring"))

            candidates = indexer.retrieve_candidates("fire slash arc glow", top_textures=6, top_models=2)
            self.assertLessEqual(len(candidates["textures"]), 6)
            self.assertTrue(any(m["id"] == "vfx-sheet" for m in candidates["models"]))

    def test_asset_cache_hit_skips_cli_execution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            unity_root = tmp_path / "UnityProj"
            cache_dir = unity_root / "Assets" / "VFX" / "_GeneratedCache"
            runner = VFXMentoAssetCacheRunner(cache_dir, unity_root)

            req = AssetRequest(
                slot="main_tex",
                source=AssetSource.VFXMENTO_TEXTURE,
                generator_id="Glow",
                params={"radius": 0.5},
                size=512,
                seed=42,
            )
            r1 = runner.resolve_asset(req, dry_run=True)
            self.assertFalse(r1.cache_hit)
            # Simulate file generated on disk + manifest persisted
            out_file = unity_root / r1.unity_asset_path
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(b"PNG_STUB")
            runner._save_manifest()

            r2 = runner.resolve_asset(req, dry_run=False)
            self.assertTrue(r2.cache_hit)
            self.assertEqual(r1.cache_key, r2.cache_key)


class TestLinterAndOrchestrator(unittest.TestCase):
    def _make_catalog(self, tmp_path: Path) -> VFXMentoCatalogIndex:
        idx_path = tmp_path / "catalog.json"
        idx_path.write_text(
            json.dumps(
                {
                    "textures": {
                        "Glow": {"id": "Glow", "name": "Glow", "category": "radial", "description": "Glow core"},
                        "Smoke": {"id": "Smoke", "name": "Smoke", "category": "natural", "description": "Soft smoke"},
                    },
                    "models": {
                        "vfx-sheet": {
                            "id": "vfx-sheet",
                            "name": "Blade Trail Mesh",
                            "presets": [{"id": "ring", "name": "Ring"}],
                            "defaults": {"sweep": 160},
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        return VFXMentoCatalogIndex(idx_path)

    def test_create_scenario_with_linter_auto_repair_and_image_eviction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            unity_root = tmp_path / "UnityProj"
            catalog = self._make_catalog(tmp_path)
            runner = VFXMentoAssetCacheRunner(unity_root / "Assets/VFX/_GeneratedCache", unity_root)

            # Reference image
            ref_img = tmp_path / "ref.png"
            Image.new("RGB", (512, 512), (255, 120, 20)).save(ref_img)

            # First VLM response violates particle budget (burst_count=500 > 300),
            # second response repairs it cleanly.
            bad_spec = {
                "vfx_name": "FireImpact_01",
                "archetype": "impact_radial",
                "duration": 1.2,
                "looping": False,
                "scale_meters": 1.5,
                "render_pipeline": "URP",
                "layers": [
                    {
                        "layer_id": "core",
                        "emitter_template": "tpl_billboard_burst_core",
                        "timing": {"delay": 0.0, "lifetime_min": 0.15, "lifetime_max": 0.25, "burst_count": 250},
                        "transform": {"size_min": 1.0, "size_max": 1.4, "speed_min": 0.0, "speed_max": 0.0, "shape_radius": 0.1},
                        "color": {"blend_mode": "Additive", "hdr_intensity": 3.0, "gradient_hex": ["#FFFFFF", "#FF7B1C"]},
                        "assets": [{"slot": "main_tex", "source": "vfxmento_texture", "generator_id": "Glow", "size": 512}],
                    },
                    {
                        "layer_id": "sparks",
                        "emitter_template": "tpl_stretched_sparks_gravity",
                        "timing": {"delay": 0.0, "lifetime_min": 0.3, "lifetime_max": 0.6, "burst_count": 200},
                        "transform": {"size_min": 0.1, "size_max": 0.2, "speed_min": 4.0, "speed_max": 8.0, "shape_radius": 0.2},
                        "color": {"blend_mode": "Additive", "hdr_intensity": 2.5, "gradient_hex": ["#FFE8A3", "#FF5500"]},
                    },
                ],
            }
            fixed_spec = json.loads(json.dumps(bad_spec))
            fixed_spec["layers"][0]["timing"]["burst_count"] = 2
            fixed_spec["layers"][1]["timing"]["burst_count"] = 28

            vlm = FakeVLMClient([bad_spec, fixed_spec])

            mcp_calls: List[tuple[str, Dict[str, Any]]] = []

            def fake_mcp(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
                mcp_calls.append((tool_name, args))
                return {"result": json.dumps({"status": "ok", "mode": "create", "prefab_path": "Assets/VFX/Generated/FireImpact_01.prefab"})}

            bridge = AiGameDeveloperUnityBridge(fake_mcp)
            orch = VFXPipelineOrchestrator(
                vlm=vlm,
                catalog=catalog,
                asset_runner=runner,
                unity_bridge=bridge,
                config=PipelineConfig(work_dir=tmp_path / "work"),
            )

            report = orch.run("Create fire impact burst", reference_media=[ref_img], dry_run_assets=True)
            self.assertEqual(report.mode, "create")
            self.assertEqual(report.llm_calls_used, 2)
            # First VLM call receives preprocessed image; repair call MUST have evicted image!
            self.assertIsNotNone(vlm.calls[0]["image_path"])
            self.assertIsNone(vlm.calls[1]["image_path"])
            self.assertIn("REPAIR_TECH_ART_ERRORS", vlm.calls[1]["user_text"])
            # Exactly 1 script-execute MCP call for Unity assembly!
            self.assertEqual(len(mcp_calls), 1)
            self.assertEqual(mcp_calls[0][0], "script-execute")
            self.assertEqual(mcp_calls[0][1]["methodName"], "CompileOrPatch")

    def test_modify_client_prefab_scenario(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            unity_root = tmp_path / "UnityProj"
            catalog = self._make_catalog(tmp_path)
            runner = VFXMentoAssetCacheRunner(unity_root / "Assets/VFX/_GeneratedCache", unity_root)

            patch_json = {
                "target_prefab": "Assets/ClientVFX/Slash_Blue.prefab",
                "backup_before_patch": True,
                "ops": [
                    {"op": "scale_global", "factor": 1.5},
                    {
                        "op": "recolor_layer",
                        "layer_path": "Slash_Blue/ArcMesh",
                        "gradient_hex": ["#E8FFF8", "#00FFAA"],
                        "hdr_intensity": 3.0,
                        "preserve_alpha_curve": True,
                    },
                ],
            }
            vlm = FakeVLMClient([patch_json])

            mcp_calls: List[tuple[str, Dict[str, Any]]] = []

            def fake_mcp(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
                mcp_calls.append((tool_name, args))
                if args["methodName"] == "InspectCompact":
                    ast = CompactVFXAST(
                        prefab_path="Assets/ClientVFX/Slash_Blue.prefab",
                        root_name="Slash_Blue",
                        total_layers=1,
                        layers=[
                            CompactLayerAST(
                                layer_path="Slash_Blue/ArcMesh",
                                duration=0.8,
                                looping=False,
                                lifetime_summary="0.25",
                                size_summary="2.0",
                                speed_summary="0.0",
                                emission_summary="rate=0,burst0=1@0s",
                                active_modules=["Emission", "ColorOverLifetime"],
                                shader_name="Universal Render Pipeline/Particles/Unlit",
                                blend_mode="Additive",
                            )
                        ],
                    )
                    return {"result": ast.model_dump_json()}
                return {"result": json.dumps({"status": "ok", "mode": "patch", "layers_processed": 2})}

            bridge = AiGameDeveloperUnityBridge(fake_mcp)
            orch = VFXPipelineOrchestrator(
                vlm=vlm,
                catalog=catalog,
                asset_runner=runner,
                unity_bridge=bridge,
                config=PipelineConfig(work_dir=tmp_path / "work", enable_visual_qa=True),
            )

            report = orch.run(
                "Make the slash 1.5x bigger and recolor ArcMesh to toxic green",
                target_prefab="Assets/ClientVFX/Slash_Blue.prefab",
                dry_run_assets=True,
            )
            self.assertEqual(report.mode, "modify")
            self.assertEqual(report.llm_calls_used, 1)
            self.assertEqual([c[1]["methodName"] for c in mcp_calls], ["InspectCompact", "CompileOrPatch", "RenderPreviewStrip"])

            # Verify invalid layer_path is caught by linter
            bad_patch = json.loads(json.dumps(patch_json))
            bad_patch["ops"][1]["layer_path"] = "Slash_Blue/NonExistent"
            from vfx_pipeline.schemas import VFXPatch

            res = lint_vfx_patch(
                VFXPatch.model_validate(bad_patch),
                existing_ast=CompactVFXAST(
                    prefab_path="Assets/ClientVFX/Slash_Blue.prefab",
                    root_name="Slash_Blue",
                    total_layers=1,
                    layers=[
                        CompactLayerAST(
                            layer_path="Slash_Blue/ArcMesh",
                            duration=0.8,
                            looping=False,
                            lifetime_summary="0.25",
                            size_summary="2.0",
                            speed_summary="0.0",
                            emission_summary="rate=0",
                        )
                    ],
                ),
            )
            self.assertFalse(res.ok)
            self.assertIn("not found in prefab", res.errors[0])


if __name__ == "__main__":
    unittest.main()
