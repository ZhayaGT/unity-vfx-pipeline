"""Runnable end-to-end demo of the Unity 6.3 URP + VFXMento AI VFX Pipeline.

Demonstrates both scenarios:
1. CREATE from scratch (Client Reference Image -> Preprocess -> Top-K Catalog -> VFXSpec -> Asset Cache -> 1x Unity `script-execute`)
2. MODIFY existing client prefab (`InspectCompact` -> `VFXPatch` -> 1x `CompileOrPatch` -> `RenderPreviewStrip`)

Usage:
    PYTHONPATH=. python3 scripts/demo_workflow.py
    PYTHONPATH=. python3 scripts/demo_workflow.py --real-vfxmento  # also executes real VFXMento CLI texture generation
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

from vfx_pipeline.catalog_indexer import DEFAULT_VFXMENTO_ROOT, VFXMentoCatalogIndex
from vfx_pipeline.orchestrator import PipelineConfig, VFXPipelineOrchestrator
from vfx_pipeline.schemas import CompactLayerAST, CompactVFXAST
from vfx_pipeline.unity_mcp_client import AiGameDeveloperUnityBridge
from vfx_pipeline.vfxmento_runner import VFXMentoAssetCacheRunner


class DemoNonFrontierVLM:
    """Simulates a non-frontier structured JSON model (Hydrogen / DeepSeek Flash / GLM Flash)."""

    def __init__(self, mode: str) -> None:
        self.mode = mode

    def generate_structured_json(
        self,
        system_prompt: str,
        user_text: str,
        json_schema: Dict[str, Any],
        image_path: Optional[str] = None,
        reasoning_effort: str = "low",
    ) -> Dict[str, Any]:
        print(f"\n[VLM Call] reasoning={reasoning_effort}, image_attached={image_path is not None}")
        print(f"[VLM Prompt Size] ~{len(user_text)} chars (~{len(user_text)//4} est. tokens)")

        if self.mode == "create":
            return {
                "vfx_name": "FireImpact_Demo_01",
                "archetype": "impact_radial",
                "duration": 1.2,
                "looping": False,
                "scale_meters": 1.8,
                "render_pipeline": "URP",
                "layers": [
                    {
                        "layer_id": "core_flash",
                        "emitter_template": "tpl_billboard_burst_core",
                        "timing": {
                            "delay": 0.0,
                            "lifetime_min": 0.14,
                            "lifetime_max": 0.22,
                            "burst_count": 2,
                            "rate_over_time": 0.0,
                        },
                        "transform": {
                            "size_min": 1.2,
                            "size_max": 1.6,
                            "speed_min": 0.0,
                            "speed_max": 0.0,
                            "shape_radius": 0.05,
                        },
                        "color": {
                            "blend_mode": "Additive",
                            "hdr_intensity": 3.2,
                            "gradient_hex": ["#FFF6D6", "#FF7B1C", "#5E1105"],
                        },
                        "assets": [
                            {
                                "slot": "main_tex",
                                "source": "vfxmento_texture",
                                "generator_id": "Glow",
                                "params": {"radius": 0.5, "corePower": 1.8},
                                "size": 512,
                                "seed": 42,
                            }
                        ],
                    },
                    {
                        "layer_id": "sparks_burst",
                        "emitter_template": "tpl_stretched_sparks_gravity",
                        "timing": {
                            "delay": 0.02,
                            "lifetime_min": 0.35,
                            "lifetime_max": 0.65,
                            "burst_count": 24,
                            "rate_over_time": 0.0,
                        },
                        "transform": {
                            "size_min": 0.08,
                            "size_max": 0.15,
                            "speed_min": 5.0,
                            "speed_max": 10.0,
                            "shape_radius": 0.2,
                        },
                        "color": {
                            "blend_mode": "Additive",
                            "hdr_intensity": 2.6,
                            "gradient_hex": ["#FFF6D6", "#FF5500"],
                        },
                        "assets": [],
                    },
                ],
            }

        return {
            "target_prefab": "Assets/ClientVFX/Slash_Blue.prefab",
            "backup_before_patch": True,
            "ops": [
                {"op": "scale_global", "factor": 1.5},
                {
                    "op": "recolor_layer",
                    "layer_path": "Slash_Blue/ArcMesh",
                    "gradient_hex": ["#E8FFF8", "#00FFAA", "#004D33"],
                    "hdr_intensity": 3.0,
                    "preserve_alpha_curve": True,
                },
            ],
        }


def make_demo_reference_image(out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.zeros((1024, 1024, 3), dtype=np.uint8)
    y, x = np.ogrid[:1024, :1024]
    dist = np.sqrt((x - 512) ** 2 + (y - 512) ** 2)
    halo = np.clip(1.0 - dist / 380.0, 0.0, 1.0) ** 2.2
    core = np.clip(1.0 - dist / 140.0, 0.0, 1.0) ** 1.5
    arr[..., 0] = np.clip((halo * 255 + core * 255), 0, 255).astype(np.uint8)
    arr[..., 1] = np.clip((halo * 115 + core * 245), 0, 255).astype(np.uint8)
    arr[..., 2] = np.clip((halo * 15 + core * 210), 0, 255).astype(np.uint8)
    Image.fromarray(arr, mode="RGB").save(out_path)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--real-vfxmento", action="store_true", help="Run actual VFXMento CLI for Glow texture")
    args = parser.parse_args()

    demo_dir = Path("demo_workspace")
    unity_root = demo_dir / "FakeUnityProject"
    cache_dir = unity_root / "Assets" / "VFX" / "_GeneratedCache"

    index_path = Path("catalog_index.json")
    catalog = VFXMentoCatalogIndex(index_path, vfxmento_root=DEFAULT_VFXMENTO_ROOT)
    if not catalog.texture_ids:
        catalog.build_base_index()

    runner = VFXMentoAssetCacheRunner(cache_dir, unity_root, vfxmento_root=DEFAULT_VFXMENTO_ROOT)
    ref_img = make_demo_reference_image(demo_dir / "client_fire_ref.png")

    def demo_mcp_invoker(tool_name: str, tool_args: Dict[str, Any]) -> Dict[str, Any]:
        method = tool_args.get("methodName")
        print(f"\n[Unity MCP -> {tool_name}] class={tool_args.get('className')} method={method}")
        if method == "InspectCompact":
            ast = CompactVFXAST(
                prefab_path="Assets/ClientVFX/Slash_Blue.prefab",
                root_name="Slash_Blue",
                total_layers=2,
                layers=[
                    CompactLayerAST(
                        layer_path="Slash_Blue/ArcMesh",
                        duration=0.6,
                        looping=False,
                        lifetime_summary="0.25",
                        size_summary="2.2",
                        speed_summary="0.0",
                        emission_summary="rate=0,burst0=1@0s",
                        active_modules=["Emission", "ColorOverLifetime", "SizeOverLifetime"],
                        shader_name="Universal Render Pipeline/Particles/Unlit",
                        blend_mode="Additive",
                        mesh_name="vfx_ring_arc",
                        color_summary="#3399FF",
                    ),
                    CompactLayerAST(
                        layer_path="Slash_Blue/Embers",
                        duration=0.6,
                        looping=False,
                        lifetime_summary="[0.3, 0.5]",
                        size_summary="[0.06, 0.12]",
                        speed_summary="[4, 8]",
                        emission_summary="rate=0,burst0=18@0.02s",
                        active_modules=["Emission", "Shape:Sphere", "Noise"],
                        shader_name="Universal Render Pipeline/Particles/Unlit",
                        blend_mode="Additive",
                    ),
                ],
            )
            return {"result": ast.model_dump_json()}
        if method == "RenderPreviewStrip":
            return {
                "result": json.dumps(
                    {
                        "prefab_path": json.loads(tool_args["parameters"])["prefabPath"],
                        "preview_image_path": "Logs/VFXPreviews/Slash_Blue_strip.png",
                        "total_active_particles": 19,
                        "bounds_size": [3.2, 1.4, 3.2],
                        "has_missing_material": False,
                        "has_null_texture": False,
                    }
                )
            }
        return {
            "result": json.dumps(
                {
                    "status": "ok",
                    "mode": json.loads(tool_args["parameters"])["mode"],
                    "prefab_path": json.loads(tool_args["parameters"])["targetPath"],
                    "layers_processed": 2,
                    "warnings": [],
                }
            )
        }

    bridge = AiGameDeveloperUnityBridge(demo_mcp_invoker)

    print("=" * 64)
    print("DEMO 1: CREATE VFX FROM SCRATCH (Client Reference -> Unity 6.3)")
    print("=" * 64)
    orch_create = VFXPipelineOrchestrator(
        vlm=DemoNonFrontierVLM("create"),
        catalog=catalog,
        asset_runner=runner,
        unity_bridge=bridge,
        config=PipelineConfig(work_dir=demo_dir / "work_create", enable_visual_qa=False),
    )
    report1 = orch_create.run(
        user_request="Create a fiery radial impact burst matching the reference",
        reference_media=[ref_img],
        dry_run_assets=not args.real_vfxmento,
    )
    print(f"\n[Result 1] Prefab: {report1.prefab_path} | LLM Calls: {report1.llm_calls_used}")
    print("[Resolved Assets]:", {k: [a.unity_asset_path for a in v] for k, v in report1.resolved_assets.items()})

    print("\n" + "=" * 64)
    print("DEMO 2: MODIFY EXISTING CLIENT PREFAB (Non-Destructive Patch)")
    print("=" * 64)
    orch_modify = VFXPipelineOrchestrator(
        vlm=DemoNonFrontierVLM("modify"),
        catalog=catalog,
        asset_runner=runner,
        unity_bridge=bridge,
        config=PipelineConfig(work_dir=demo_dir / "work_modify", enable_visual_qa=True),
    )
    report2 = orch_modify.run(
        user_request="Scale up 1.5x and recolor ArcMesh to toxic emerald green",
        target_prefab="Assets/ClientVFX/Slash_Blue.prefab",
        dry_run_assets=True,
    )
    print(f"\n[Result 2] Patched Prefab: {report2.prefab_path} | LLM Calls: {report2.llm_calls_used}")
    print("[Preview Metrics]:", report2.preview_metrics)


if __name__ == "__main__":
    main()
