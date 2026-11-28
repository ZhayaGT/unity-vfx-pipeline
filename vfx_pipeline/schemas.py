"""Strict Pydantic v2 schemas for VFXSpec, VFXPatch, and CompactVFXAST.

Designed for JSON Schema Structured Outputs on non-frontier models
(Hydrogen, DeepSeek v4.1 Flash, GPT Luna, GLM 5.3 Flash).
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, field_validator


class BlendMode(str, Enum):
    ADDITIVE = "Additive"
    ALPHA_BLEND = "AlphaBlend"
    MULTIPLY = "Multiply"


class EmitterTemplateId(str, Enum):
    BILLBOARD_BURST_CORE = "tpl_billboard_burst_core"
    STRETCHED_SPARKS_GRAVITY = "tpl_stretched_sparks_gravity"
    SLASH_MESH_ARC = "tpl_slash_mesh_arc"
    RING_SHOCKWAVE = "tpl_ring_shockwave"
    SMOKE_DISSOLVE_ALPHA = "tpl_smoke_dissolve_alpha"
    TRAIL_RIBBON = "tpl_trail_ribbon"
    AURA_LOOP_ORBIT = "tpl_aura_loop_orbit"


class ArchetypeId(str, Enum):
    IMPACT_RADIAL = "impact_radial"
    GROUND_SLASH = "ground_slash"
    PROJECTILE_TRAIL = "projectile_trail"
    AURA_LOOP = "aura_loop"
    EXPLOSION_BURST = "explosion_burst"
    BEAM_CHANNEL = "beam_channel"


class AssetSource(str, Enum):
    VFXMENTO_TEXTURE = "vfxmento_texture"
    VFXMENTO_MODEL = "vfxmento_model"
    UNITY_BUILTIN_DEFAULT = "unity_builtin_default"
    EXISTING_ASSET_PATH = "existing_asset_path"


class AssetRequest(BaseModel):
    slot: Literal["main_tex", "dissolve_tex", "mesh"] = "main_tex"
    source: AssetSource
    generator_id: Optional[str] = Field(
        default=None,
        description="Exact VFXMento texture or model generator ID from catalog.",
    )
    preset_id: Optional[str] = Field(
        default=None,
        description="Optional VFXMento model preset ID (e.g. 'ring', 'half').",
    )
    params: Dict[str, Union[int, float, bool, str]] = Field(
        default_factory=dict,
        description="Generator parameters matching VFXMento catalog keys.",
    )
    size: int = Field(default=512, ge=128, le=1024)
    seed: int = Field(default=42, ge=0, le=999999)
    mesh_format: Literal["glb", "fbx", "obj"] = "fbx"
    existing_path: Optional[str] = Field(
        default=None,
        description="Used when source == 'existing_asset_path'.",
    )


class LayerTiming(BaseModel):
    delay: float = Field(default=0.0, ge=0.0, le=10.0)
    lifetime_min: float = Field(default=0.3, gt=0.01, le=20.0)
    lifetime_max: float = Field(default=0.5, gt=0.01, le=20.0)
    burst_count: int = Field(default=0, ge=0, le=250)
    rate_over_time: float = Field(default=0.0, ge=0.0, le=200.0)


class LayerTransform(BaseModel):
    size_min: float = Field(default=0.5, gt=0.005, le=25.0)
    size_max: float = Field(default=1.0, gt=0.005, le=25.0)
    speed_min: float = Field(default=0.0, ge=0.0, le=50.0)
    speed_max: float = Field(default=1.0, ge=0.0, le=50.0)
    shape_radius: float = Field(default=0.1, ge=0.0, le=15.0)
    rotation_deg: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    noise_strength: float = Field(default=0.0, ge=0.0, le=10.0)


class LayerColor(BaseModel):
    blend_mode: BlendMode = BlendMode.ADDITIVE
    hdr_intensity: float = Field(default=2.0, ge=0.1, le=8.0)
    gradient_hex: List[str] = Field(
        default_factory=lambda: ["#FFFFFF", "#FF7B1C", "#330800"],
        min_length=1,
        max_length=4,
    )

    @field_validator("gradient_hex")
    @classmethod
    def validate_hex_colors(cls, colors: List[str]) -> List[str]:
        normalized: List[str] = []
        for raw in colors:
            c = raw.strip()
            if not c.startswith("#"):
                c = f"#{c}"
            if len(c) not in (7, 9):
                raise ValueError(f"Invalid hex color '{raw}'; expected #RRGGBB or #RRGGBBAA")
            int(c[1:], 16)
            normalized.append(c.upper())
        return normalized


class VFXLayerSpec(BaseModel):
    layer_id: str = Field(min_length=2, max_length=48, pattern=r"^[a-zA-Z0-9_-]+$")
    emitter_template: EmitterTemplateId
    timing: LayerTiming = Field(default_factory=LayerTiming)
    transform: LayerTransform = Field(default_factory=LayerTransform)
    color: LayerColor = Field(default_factory=LayerColor)
    assets: List[AssetRequest] = Field(default_factory=list, max_length=3)


class VFXSpec(BaseModel):
    vfx_name: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    archetype: ArchetypeId
    duration: float = Field(default=1.5, gt=0.05, le=30.0)
    looping: bool = False
    scale_meters: float = Field(default=1.0, gt=0.05, le=20.0)
    render_pipeline: Literal["URP", "HDRP", "BuiltIn"] = "URP"
    layers: List[VFXLayerSpec] = Field(min_length=1, max_length=8)


# --- Scenario 2: Non-Destructive Client Prefab Patch Schemas ---


class PatchOpScaleGlobal(BaseModel):
    op: Literal["scale_global"] = "scale_global"
    factor: float = Field(gt=0.05, le=10.0)


class PatchOpRecolorLayer(BaseModel):
    op: Literal["recolor_layer"] = "recolor_layer"
    layer_path: str = Field(min_length=1)
    gradient_hex: List[str] = Field(min_length=1, max_length=4)
    hdr_intensity: Optional[float] = Field(default=None, ge=0.1, le=8.0)
    preserve_alpha_curve: bool = True

    @field_validator("gradient_hex")
    @classmethod
    def validate_patch_hex(cls, colors: List[str]) -> List[str]:
        return LayerColor.validate_hex_colors(colors)


class LayerOverrides(BaseModel):
    delay: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    lifetime_mult: Optional[float] = Field(default=None, gt=0.05, le=10.0)
    burst_count: Optional[int] = Field(default=None, ge=0, le=250)
    rate_over_time: Optional[float] = Field(default=None, ge=0.0, le=200.0)
    size_mult: Optional[float] = Field(default=None, gt=0.05, le=10.0)
    speed_mult: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    noise_strength: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    blend_mode: Optional[BlendMode] = None


class PatchOpUpdateLayer(BaseModel):
    op: Literal["update_layer"] = "update_layer"
    layer_path: str = Field(min_length=1)
    overrides: LayerOverrides
    replace_assets: List[AssetRequest] = Field(default_factory=list, max_length=2)


class PatchOpAddLayer(BaseModel):
    op: Literal["add_layer_from_spec"] = "add_layer_from_spec"
    parent_path: str = "Root"
    layer_spec: VFXLayerSpec


class PatchOpToggleLayer(BaseModel):
    op: Literal["toggle_layer"] = "toggle_layer"
    layer_path: str = Field(min_length=1)
    enabled: bool


PatchOperation = Annotated[
    Union[
        PatchOpScaleGlobal,
        PatchOpRecolorLayer,
        PatchOpUpdateLayer,
        PatchOpAddLayer,
        PatchOpToggleLayer,
    ],
    Field(discriminator="op"),
]


class VFXPatch(BaseModel):
    target_prefab: str = Field(min_length=1)
    backup_before_patch: bool = True
    ops: List[PatchOperation] = Field(min_length=1, max_length=12)


# --- Token-Compressed Prefab AST returned by Unity C# VFXCompactInspector ---


class CompactLayerAST(BaseModel):
    layer_path: str
    active: bool = True
    duration: float
    looping: bool
    lifetime_summary: str
    size_summary: str
    speed_summary: str
    emission_summary: str
    active_modules: List[str] = Field(default_factory=list)
    shader_name: str = ""
    blend_mode: str = "Unknown"
    main_tex_name: str = ""
    mesh_name: str = ""
    color_summary: str = ""
    extra: Dict[str, Any] = Field(default_factory=dict)


class CompactVFXAST(BaseModel):
    prefab_path: str
    root_name: str
    render_pipeline: str = "URP"
    total_layers: int
    has_non_particle_components: List[str] = Field(default_factory=list)
    layers: List[CompactLayerAST] = Field(default_factory=list)
