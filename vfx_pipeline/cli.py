"""Antigravity-native CLI entrypoint (`prep`, `build`, `index`).

Designed so Antigravity (using Hydrogen, DeepSeek v4.1 Flash, GPT Luna, or GLM 5.3 Flash)
offloads image preprocessing, catalog retrieval, schema/Tech-Art linting, SHA-256 caching,
and VFXMento execution to deterministic code (0 LLM tokens).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import ValidationError

from .catalog_indexer import DEFAULT_VFXMENTO_ROOT, VFXMentoCatalogIndex
from .linter import TechArtBudget, lint_vfx_patch, lint_vfx_spec
from .orchestrator import VFXPipelineOrchestrator
from .preprocess import download_reference_url, preprocess_reference
from .schemas import CompactVFXAST, VFXPatch, VFXSpec
from .vfxmento_runner import VFXMentoAssetCacheRunner

DEFAULT_CATALOG_PATH = Path(__file__).resolve().parent.parent / "catalog_index.json"


def cmd_index(args: argparse.Namespace) -> int:
    catalog = VFXMentoCatalogIndex(
        Path(args.out), vfxmento_root=Path(args.vfxmento_root)
    )
    counts = catalog.build_base_index()
    print(json.dumps({"status": "ok", **counts, "index_path": str(args.out)}))
    return 0


def cmd_prep(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    catalog = VFXMentoCatalogIndex(
        Path(args.catalog), vfxmento_root=Path(args.vfxmento_root)
    )
    if not catalog.texture_ids:
        catalog.build_base_index()

    ref_paths = list(args.ref) if args.ref else []
    url_title: Optional[str] = None
    if args.url:
        dl_video, url_title = download_reference_url(args.url, work_dir / "downloads")
        ref_paths = [str(dl_video)]

    query_text = args.query or url_title or "vfx burst"

    visual_info = None
    if ref_paths:
        visual_info = preprocess_reference(
            ref_paths, work_dir / "preprocessed", max_edge=args.max_edge
        )

    candidates = catalog.retrieve_candidates(
        query_text, top_textures=args.top_textures, top_models=args.top_models
    )

    prep_context: Dict[str, Any] = {
        "mode": "modify" if args.ast else "create",
        "query": query_text,
        "source_url": args.url,
        "source_title": url_title,
        "visual_hints": visual_info.to_compact_prompt_dict() if visual_info else None,
        "vfxmento_candidates": candidates,
    }
    if args.ast:
        ast_path = Path(args.ast)
        prep_context["existing_prefab_ast"] = json.loads(
            ast_path.read_text(encoding="utf-8")
        )

    out_path = work_dir / "prep_context.json"
    out_path.write_text(json.dumps(prep_context, indent=2), encoding="utf-8")

    summary = {
        "status": "ok",
        "prep_context_path": str(out_path.resolve()),
        "processed_image_path": visual_info.processed_image_path if visual_info else None,
        "source_title": url_title,
        "texture_candidates": len(candidates["textures"]),
        "model_candidates": len(candidates["models"]),
    }
    print(json.dumps(summary))
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    input_path = Path(args.input)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        raw = json.loads(input_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"ERROR[JSON_PARSE]: {exc}", file=sys.stderr)
        return 2

    catalog = VFXMentoCatalogIndex(
        Path(args.catalog), vfxmento_root=Path(args.vfxmento_root)
    )
    budget = TechArtBudget(
        max_layers=args.max_layers,
        max_total_burst_particles=args.max_burst,
        max_hdr_intensity=args.max_hdr,
    )

    try:
        if args.mode == "create":
            parsed: VFXSpec | VFXPatch = VFXSpec.model_validate(raw)
            lint = lint_vfx_spec(parsed, catalog if catalog.texture_ids else None, budget)
        else:
            parsed = VFXPatch.model_validate(raw)
            existing_ast: Optional[CompactVFXAST] = None
            if args.ast:
                existing_ast = CompactVFXAST.model_validate_json(
                    Path(args.ast).read_text(encoding="utf-8")
                )
            lint = lint_vfx_patch(
                parsed, existing_ast, catalog if catalog.texture_ids else None, budget
            )
    except ValidationError as exc:
        for err in exc.errors()[:5]:
            loc = ".".join(str(p) for p in err["loc"])
            print(f"ERROR[SCHEMA] {loc}: {err['msg']}", file=sys.stderr)
        return 2

    if not lint.ok:
        for err in lint.errors:
            print(f"ERROR[LINT] {err}", file=sys.stderr)
        return 3

    unity_root = Path(args.unity_root)
    cache_dir = unity_root / "Assets" / "VFX" / "_GeneratedCache"
    runner = VFXMentoAssetCacheRunner(
        cache_dir, unity_root, vfxmento_root=Path(args.vfxmento_root)
    )

    if isinstance(parsed, VFXSpec):
        resolved = runner.resolve_spec_assets(parsed, dry_run=args.dry_run_assets)
        target_prefab = f"{args.prefab_dir.rstrip('/')}/{parsed.vfx_name}.prefab"
    else:
        resolved = runner.resolve_patch_assets(parsed, dry_run=args.dry_run_assets)
        target_prefab = parsed.target_prefab

    unity_payload = VFXPipelineOrchestrator._inject_resolved_paths(
        parsed.model_dump(exclude_none=True), resolved, args.mode
    )
    out_path.write_text(json.dumps(unity_payload, indent=2), encoding="utf-8")

    cache_hits = sum(1 for lst in resolved.values() for a in lst if a.cache_hit)
    cache_misses = sum(1 for lst in resolved.values() for a in lst if not a.cache_hit)

    print(
        json.dumps(
            {
                "status": "ok",
                "mode": args.mode,
                "target_prefab": target_prefab,
                "unity_payload_path": str(out_path.resolve()),
                "assets_cache_hits": cache_hits,
                "assets_generated": cache_misses,
                "warnings": lint.warnings,
            }
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vfx_cli",
        description="Deterministic VFX preprocessor, linter, and VFXMento asset builder for Antigravity.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_idx = sub.add_parser("index", help="Build local VFXMento catalog index.")
    p_idx.add_argument("--vfxmento-root", default=str(DEFAULT_VFXMENTO_ROOT))
    p_idx.add_argument("--out", default=str(DEFAULT_CATALOG_PATH))
    p_idx.set_defaults(func=cmd_index)

    p_prep = sub.add_parser("prep", help="Preprocess media + extract top-K catalog candidates.")
    p_prep.add_argument("--query", help="Short VFX description for catalog retrieval.")
    p_prep.add_argument("--ref", nargs="*", help="Reference image(s), video, or GIF path(s).")
    p_prep.add_argument("--url", help="YouTube or video URL to download low-res and sample keyframes.")
    p_prep.add_argument("--ast", help="Optional CompactVFXAST JSON path for modify mode.")
    p_prep.add_argument("--work-dir", default="work")
    p_prep.add_argument("--max-edge", type=int, default=768)
    p_prep.add_argument("--top-textures", type=int, default=10)
    p_prep.add_argument("--top-models", type=int, default=4)
    p_prep.add_argument("--catalog", default=str(DEFAULT_CATALOG_PATH))
    p_prep.add_argument("--vfxmento-root", default=str(DEFAULT_VFXMENTO_ROOT))
    p_prep.set_defaults(func=cmd_prep)

    p_build = sub.add_parser("build", help="Validate spec/patch, resolve assets, and emit Unity payload.")
    p_build.add_argument("--mode", choices=["create", "patch"], required=True)
    p_build.add_argument("--input", required=True, help="Path to spec.json or patch.json.")
    p_build.add_argument("--out", required=True, help="Output unity_payload.json path.")
    p_build.add_argument("--unity-root", required=True, help="Root folder of target Unity project.")
    p_build.add_argument("--prefab-dir", default="Assets/VFX/Generated")
    p_build.add_argument("--ast", help="Optional CompactVFXAST JSON path for patch layer verification.")
    p_build.add_argument("--catalog", default=str(DEFAULT_CATALOG_PATH))
    p_build.add_argument("--vfxmento-root", default=str(DEFAULT_VFXMENTO_ROOT))
    p_build.add_argument("--max-layers", type=int, default=8)
    p_build.add_argument("--max-burst", type=int, default=300)
    p_build.add_argument("--max-hdr", type=float, default=6.0)
    p_build.add_argument("--dry-run-assets", action="store_true")
    p_build.set_defaults(func=cmd_build)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
