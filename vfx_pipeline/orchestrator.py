"""Deterministic Finite State Machine (FSM) Orchestrator.

Enforces:
1. 0-token visual preprocessing & palette extraction.
2. Single-shot VLM compilation (`VFXSpec` or `VFXPatch`) with Structured Output.
3. Immediate eviction of image payload from context after SpecCompile.
4. Deterministic Tech-Art Linter with at most 1 repair retry.
5. SHA-256 cached VFXMento asset resolution.
6. Single atomic Unity MCP batch execution + optional 1x preview verification.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Protocol, Sequence

from pydantic import ValidationError

from .catalog_indexer import VFXMentoCatalogIndex
from .linter import TechArtBudget, lint_vfx_patch, lint_vfx_spec
from .preprocess import VisualPreprocessResult, preprocess_reference
from .schemas import CompactVFXAST, VFXPatch, VFXSpec
from .unity_mcp_client import UnityVFXBridge
from .vfxmento_runner import ResolvedAsset, VFXMentoAssetCacheRunner


class StructuredVLMClient(Protocol):
    """Abstract interface for Hydrogen, DeepSeek v4.1 Flash, GPT Luna, GLM 5.3 Flash."""

    def generate_structured_json(
        self,
        system_prompt: str,
        user_text: str,
        json_schema: Dict[str, Any],
        image_path: Optional[str] = None,
        reasoning_effort: Literal["low", "medium"] = "low",
    ) -> Dict[str, Any]:
        ...


@dataclass
class PipelineConfig:
    work_dir: Path
    unity_prefab_output_dir: str = "Assets/VFX/Generated"
    enable_visual_qa: bool = False
    max_lint_retries: int = 1
    reasoning_effort: Literal["low", "medium"] = "low"
    budget: TechArtBudget = field(default_factory=TechArtBudget)


@dataclass
class PipelineRunReport:
    mode: Literal["create", "modify"]
    prefab_path: str
    spec_or_patch: Dict[str, Any]
    resolved_assets: Dict[str, List[ResolvedAsset]]
    unity_receipt: Dict[str, Any]
    preview_metrics: Optional[Dict[str, Any]] = None
    lint_warnings: List[str] = field(default_factory=list)
    llm_calls_used: int = 0
    image_kept_after_compile: bool = False


class VFXPipelineOrchestrator:
    """Runs the 6-stage deterministic VFX pipeline without open-ended agent loops."""

    def __init__(
        self,
        vlm: StructuredVLMClient,
        catalog: VFXMentoCatalogIndex,
        asset_runner: VFXMentoAssetCacheRunner,
        unity_bridge: UnityVFXBridge,
        config: PipelineConfig,
    ) -> None:
        self.vlm = vlm
        self.catalog = catalog
        self.asset_runner = asset_runner
        self.unity_bridge = unity_bridge
        self.config = config

    def _build_create_prompt(
        self,
        user_request: str,
        visual_info: Optional[VisualPreprocessResult],
        candidates: Dict[str, Any],
    ) -> tuple[str, str]:
        system = (
            "You are a Unity 6.3 URP Technical Artist Compiler. "
            "Output ONLY valid JSON matching the VFXSpec schema. "
            "Use ONLY emitter_template enums and generator_id values from the provided catalog slice."
        )
        payload: Dict[str, Any] = {
            "task": "create_vfx_from_scratch",
            "client_request": user_request,
            "vfxmento_candidates": candidates,
        }
        if visual_info:
            payload["visual_hints"] = visual_info.to_compact_prompt_dict()
        return system, json.dumps(payload, separators=(",", ":"))

    def _build_modify_prompt(
        self,
        user_request: str,
        existing_ast: CompactVFXAST,
        visual_info: Optional[VisualPreprocessResult],
        candidates: Dict[str, Any],
    ) -> tuple[str, str]:
        system = (
            "You are a Unity 6.3 URP Technical Artist Patch Compiler. "
            "Output ONLY valid JSON matching the VFXPatch schema. "
            "Modify ONLY requested layers using exact layer_path values from existing_prefab_ast. "
            "Never rewrite unrelated client components."
        )
        payload: Dict[str, Any] = {
            "task": "patch_existing_client_prefab",
            "client_request": user_request,
            "existing_prefab_ast": existing_ast.model_dump(),
            "vfxmento_candidates": candidates,
        }
        if visual_info:
            payload["visual_hints"] = visual_info.to_compact_prompt_dict()
        return system, json.dumps(payload, separators=(",", ":"))

    def _compile_with_repair(
        self,
        mode: Literal["create", "modify"],
        system_prompt: str,
        user_text: str,
        schema: Dict[str, Any],
        image_path: Optional[str],
        existing_ast: Optional[CompactVFXAST],
    ) -> tuple[VFXSpec | VFXPatch, List[str], int]:
        llm_calls = 0
        current_prompt = user_text
        # Image is ONLY passed on the initial visual compilation call, never on text repair.
        current_image = image_path

        for attempt in range(self.config.max_lint_retries + 1):
            llm_calls += 1
            raw_json = self.vlm.generate_structured_json(
                system_prompt=system_prompt,
                user_text=current_prompt,
                json_schema=schema,
                image_path=current_image,
                reasoning_effort=self.config.reasoning_effort,
            )
            # Evict image immediately after first VLM call
            current_image = None

            try:
                if mode == "create":
                    parsed: VFXSpec | VFXPatch = VFXSpec.model_validate(raw_json)
                    lint = lint_vfx_spec(parsed, self.catalog, self.config.budget)
                else:
                    parsed = VFXPatch.model_validate(raw_json)
                    lint = lint_vfx_patch(
                        parsed, existing_ast, self.catalog, self.config.budget
                    )
            except ValidationError as exc:
                if attempt >= self.config.max_lint_retries:
                    raise
                current_prompt = (
                    f"{user_text}\n[REPAIR_SCHEMA_ERROR]: {exc.errors()[0]['msg']}"
                )
                continue

            if lint.ok:
                return parsed, lint.warnings, llm_calls

            if attempt >= self.config.max_lint_retries:
                raise ValueError(f"Tech-Art Linter failed after retries: {lint.errors}")

            current_prompt = (
                f"{user_text}\n[REPAIR_TECH_ART_ERRORS]:\n{lint.to_repair_prompt()}"
            )

        raise RuntimeError("Unreachable lint loop state")

    @staticmethod
    def _inject_resolved_paths(
        payload: Dict[str, Any], resolved: Dict[str, List[ResolvedAsset]], mode: str
    ) -> Dict[str, Any]:
        enriched = json.loads(json.dumps(payload))
        if mode == "create":
            for layer in enriched.get("layers", []):
                lid = layer["layer_id"]
                layer["resolved_assets"] = [
                    {"slot": a.slot, "unity_path": a.unity_asset_path}
                    for a in resolved.get(lid, [])
                ]
        else:
            for idx, op in enumerate(enriched.get("ops", [])):
                if op.get("op") == "update_layer":
                    key = f"op_{idx}_{op['layer_path']}"
                    op["resolved_assets"] = [
                        {"slot": a.slot, "unity_path": a.unity_asset_path}
                        for a in resolved.get(key, [])
                    ]
                elif op.get("op") == "add_layer_from_spec":
                    ls = op["layer_spec"]
                    key = f"op_{idx}_{ls['layer_id']}"
                    ls["resolved_assets"] = [
                        {"slot": a.slot, "unity_path": a.unity_asset_path}
                        for a in resolved.get(key, [])
                    ]
        return enriched

    def run(
        self,
        user_request: str,
        reference_media: Optional[Sequence[str | Path]] = None,
        target_prefab: Optional[str] = None,
        dry_run_assets: bool = False,
    ) -> PipelineRunReport:
        mode: Literal["create", "modify"] = "modify" if target_prefab else "create"

        # Stage 0: Deterministic Visual Preprocessing (0 tokens)
        visual_info: Optional[VisualPreprocessResult] = None
        if reference_media:
            visual_info = preprocess_reference(
                reference_media, self.config.work_dir / "preprocessed"
            )

        # Stage 1a: If modifying client prefab, get Compact AST first (0 LLM tokens)
        existing_ast: Optional[CompactVFXAST] = None
        if mode == "modify":
            assert target_prefab is not None
            existing_ast = self.unity_bridge.inspect_compact(target_prefab)

        # Stage 1b: Retrieve top-K VFXMento candidates (0 LLM tokens)
        candidates = self.catalog.retrieve_candidates(user_request)

        if mode == "create":
            sys_p, usr_p = self._build_create_prompt(user_request, visual_info, candidates)
            schema = VFXSpec.model_json_schema()
        else:
            assert existing_ast is not None
            sys_p, usr_p = self._build_modify_prompt(
                user_request, existing_ast, visual_info, candidates
            )
            schema = VFXPatch.model_json_schema()

        # Stage 2 & 3: Single-Shot Compile + Image Eviction + Tech-Art Linter
        compiled, warnings, llm_calls = self._compile_with_repair(
            mode=mode,
            system_prompt=sys_p,
            user_text=usr_p,
            schema=schema,
            image_path=visual_info.processed_image_path if visual_info else None,
            existing_ast=existing_ast,
        )

        # Stage 4: Asset Cache & VFXMento CLI Resolution (0 LLM tokens)
        if isinstance(compiled, VFXSpec):
            resolved = self.asset_runner.resolve_spec_assets(compiled, dry_run=dry_run_assets)
            out_prefab = (
                f"{self.config.unity_prefab_output_dir}/{compiled.vfx_name}.prefab"
            )
        else:
            resolved = self.asset_runner.resolve_patch_assets(compiled, dry_run=dry_run_assets)
            out_prefab = compiled.target_prefab

        # Stage 5: Single Atomic Unity MCP Batch Call
        unity_payload = self._inject_resolved_paths(
            compiled.model_dump(exclude_none=True), resolved, mode
        )
        receipt = self.unity_bridge.compile_or_patch(
            mode=mode,
            target_path=out_prefab,
            payload=unity_payload,
        )

        # Stage 6: Optional Offscreen Preview Metrics
        preview_metrics: Optional[Dict[str, Any]] = None
        if self.config.enable_visual_qa:
            preview_metrics = self.unity_bridge.render_preview(out_prefab)

        return PipelineRunReport(
            mode=mode,
            prefab_path=out_prefab,
            spec_or_patch=compiled.model_dump(),
            resolved_assets=resolved,
            unity_receipt=receipt,
            preview_metrics=preview_metrics,
            lint_warnings=warnings,
            llm_calls_used=llm_calls,
            image_kept_after_compile=False,
        )
