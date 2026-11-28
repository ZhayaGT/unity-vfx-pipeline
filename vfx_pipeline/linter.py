"""Deterministic Technical Art Linter & Budget Guardrail (0 LLM tokens).

Validates VFXSpec and VFXPatch against URP Shuriken performance budgets,
VFXMento catalog IDs, and physical sanity rules before touching CLI or Unity.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from .catalog_indexer import VFXMentoCatalogIndex
from .schemas import (
    AssetRequest,
    AssetSource,
    CompactVFXAST,
    EmitterTemplateId,
    PatchOpAddLayer,
    PatchOpRecolorLayer,
    PatchOpToggleLayer,
    PatchOpUpdateLayer,
    VFXLayerSpec,
    VFXPatch,
    VFXSpec,
)


@dataclass
class TechArtBudget:
    max_layers: int = 8
    max_total_burst_particles: int = 300
    max_rate_over_time_sum: float = 250.0
    max_texture_size: int = 1024
    max_hdr_intensity: float = 6.0


@dataclass
class LintResult:
    ok: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_repair_prompt(self) -> str:
        return "\n".join(f"- {err}" for err in self.errors)


def _validate_asset(
    asset: AssetRequest,
    layer_label: str,
    catalog: Optional[VFXMentoCatalogIndex],
    budget: TechArtBudget,
    errors: List[str],
    warnings: List[str],
) -> None:
    if asset.size > budget.max_texture_size:
        errors.append(
            f"{layer_label}: asset.size={asset.size} exceeds budget max_texture_size={budget.max_texture_size}"
        )

    if asset.source == AssetSource.VFXMENTO_TEXTURE:
        if not asset.generator_id:
            errors.append(f"{layer_label}: vfxmento_texture requires generator_id")
        elif catalog and catalog.texture_ids and not catalog.has_texture(asset.generator_id):
            errors.append(
                f"{layer_label}: unknown VFXMento texture generator_id='{asset.generator_id}'"
            )

    elif asset.source == AssetSource.VFXMENTO_MODEL:
        if not asset.generator_id:
            errors.append(f"{layer_label}: vfxmento_model requires generator_id")
        elif catalog and catalog.model_ids and not catalog.has_model(
            asset.generator_id, asset.preset_id
        ):
            errors.append(
                f"{layer_label}: unknown VFXMento model='{asset.generator_id}' preset='{asset.preset_id}'"
            )

    elif asset.source == AssetSource.EXISTING_ASSET_PATH:
        if not asset.existing_path or not asset.existing_path.startswith("Assets/"):
            errors.append(
                f"{layer_label}: existing_asset_path requires Unity path starting with 'Assets/'"
            )

    if asset.slot == "mesh" and asset.source == AssetSource.VFXMENTO_TEXTURE:
        errors.append(f"{layer_label}: slot='mesh' cannot use source='vfxmento_texture'")
    if asset.slot in ("main_tex", "dissolve_tex") and asset.source == AssetSource.VFXMENTO_MODEL:
        warnings.append(f"{layer_label}: texture slot '{asset.slot}' paired with model source")


def _validate_layer(
    layer: VFXLayerSpec,
    catalog: Optional[VFXMentoCatalogIndex],
    budget: TechArtBudget,
    errors: List[str],
    warnings: List[str],
) -> None:
    lbl = f"layer '{layer.layer_id}'"
    if layer.timing.lifetime_min > layer.timing.lifetime_max:
        errors.append(
            f"{lbl}: lifetime_min ({layer.timing.lifetime_min}) > lifetime_max ({layer.timing.lifetime_max})"
        )
    if layer.transform.size_min > layer.transform.size_max:
        errors.append(
            f"{lbl}: size_min ({layer.transform.size_min}) > size_max ({layer.transform.size_max})"
        )
    if layer.transform.speed_min > layer.transform.speed_max:
        errors.append(
            f"{lbl}: speed_min ({layer.transform.speed_min}) > speed_max ({layer.transform.speed_max})"
        )
    if layer.timing.burst_count == 0 and layer.timing.rate_over_time == 0.0:
        errors.append(f"{lbl}: emission is zero (both burst_count and rate_over_time are 0)")
    if layer.color.hdr_intensity > budget.max_hdr_intensity:
        errors.append(
            f"{lbl}: hdr_intensity={layer.color.hdr_intensity} exceeds URP bloom cap {budget.max_hdr_intensity}"
        )

    has_mesh_asset = any(a.slot == "mesh" for a in layer.assets)
    if layer.emitter_template == EmitterTemplateId.SLASH_MESH_ARC and not has_mesh_asset:
        warnings.append(
            f"{lbl}: template '{layer.emitter_template.value}' has no explicit mesh asset; Unity bridge will fallback to quad/arc default"
        )

    for asset in layer.assets:
        _validate_asset(asset, lbl, catalog, budget, errors, warnings)


def lint_vfx_spec(
    spec: VFXSpec,
    catalog: Optional[VFXMentoCatalogIndex] = None,
    budget: Optional[TechArtBudget] = None,
) -> LintResult:
    budget = budget or TechArtBudget()
    errors: List[str] = []
    warnings: List[str] = []

    if len(spec.layers) > budget.max_layers:
        errors.append(f"Total layers {len(spec.layers)} exceeds budget max_layers={budget.max_layers}")

    seen_ids = set()
    total_burst = 0
    total_rate = 0.0
    for layer in spec.layers:
        if layer.layer_id in seen_ids:
            errors.append(f"Duplicate layer_id '{layer.layer_id}'")
        seen_ids.add(layer.layer_id)
        total_burst += layer.timing.burst_count
        total_rate += layer.timing.rate_over_time
        _validate_layer(layer, catalog, budget, errors, warnings)

    if total_burst > budget.max_total_burst_particles:
        errors.append(
            f"Total burst particles {total_burst} exceeds budget {budget.max_total_burst_particles}"
        )
    if total_rate > budget.max_rate_over_time_sum:
        errors.append(
            f"Total rate_over_time {total_rate:.1f} exceeds budget {budget.max_rate_over_time_sum}"
        )

    return LintResult(ok=len(errors) == 0, errors=errors, warnings=warnings)


def lint_vfx_patch(
    patch: VFXPatch,
    existing_ast: Optional[CompactVFXAST] = None,
    catalog: Optional[VFXMentoCatalogIndex] = None,
    budget: Optional[TechArtBudget] = None,
) -> LintResult:
    budget = budget or TechArtBudget()
    errors: List[str] = []
    warnings: List[str] = []

    valid_paths: Optional[Sequence[str]] = (
        [layer.layer_path for layer in existing_ast.layers] if existing_ast else None
    )

    for idx, op in enumerate(patch.ops):
        if isinstance(op, (PatchOpRecolorLayer, PatchOpUpdateLayer, PatchOpToggleLayer)):
            if valid_paths is not None and op.layer_path not in valid_paths:
                errors.append(
                    f"op[{idx}] ({op.op}): layer_path '{op.layer_path}' not found in prefab. Available: {list(valid_paths)}"
                )
        if isinstance(op, PatchOpRecolorLayer):
            if op.hdr_intensity is not None and op.hdr_intensity > budget.max_hdr_intensity:
                errors.append(
                    f"op[{idx}] recolor_layer: hdr_intensity={op.hdr_intensity} exceeds cap {budget.max_hdr_intensity}"
                )
        if isinstance(op, PatchOpUpdateLayer):
            for asset in op.replace_assets:
                _validate_asset(asset, f"op[{idx}].replace_assets", catalog, budget, errors, warnings)
        if isinstance(op, PatchOpAddLayer):
            _validate_layer(op.layer_spec, catalog, budget, errors, warnings)

    return LintResult(ok=len(errors) == 0, errors=errors, warnings=warnings)
