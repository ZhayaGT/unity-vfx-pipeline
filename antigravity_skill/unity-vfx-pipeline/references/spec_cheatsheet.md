# VFXSpec & VFXPatch Compact Cheatsheet

Use ONLY these exact keys and enums when writing `spec.json` or `patch.json`.

## Valid Enums
- `archetype`: `"impact_radial" | "ground_slash" | "projectile_trail" | "aura_loop" | "explosion_burst" | "beam_channel"`
- `emitter_template`:
  - `"tpl_billboard_burst_core"` (central flash / glow burst)
  - `"tpl_stretched_sparks_gravity"` (velocity-stretched sparks with gravity & noise)
  - `"tpl_slash_mesh_arc"` (mesh renderer arc for `vfx-sheet` slashes)
  - `"tpl_ring_shockwave"` (horizontal expanding ground/air ring)
  - `"tpl_smoke_dissolve_alpha"` (soft rising cone smoke)
  - `"tpl_trail_ribbon"` (ribbon trails)
  - `"tpl_aura_loop_orbit"` (orbital looping aura particles)
- `color.blend_mode`: `"Additive" | "AlphaBlend" | "Multiply"`
- `assets[].slot`: `"main_tex" | "dissolve_tex" | "mesh"`
- `assets[].source`: `"vfxmento_texture" | "vfxmento_model" | "unity_builtin_default" | "existing_asset_path"`

## Minimal `spec.json` (`--mode create`)
```json
{
  "vfx_name": "FireImpact_01",
  "archetype": "impact_radial",
  "duration": 1.2,
  "looping": false,
  "scale_meters": 1.5,
  "render_pipeline": "URP",
  "layers": [
    {
      "layer_id": "core_flash",
      "emitter_template": "tpl_billboard_burst_core",
      "timing": { "delay": 0.0, "lifetime_min": 0.12, "lifetime_max": 0.2, "burst_count": 2, "rate_over_time": 0.0 },
      "transform": { "size_min": 1.2, "size_max": 1.6, "speed_min": 0.0, "speed_max": 0.0, "shape_radius": 0.05, "noise_strength": 0.0 },
      "color": { "blend_mode": "Additive", "hdr_intensity": 3.0, "gradient_hex": ["#FFF6D6", "#FF7B1C", "#5E1105"] },
      "assets": [
        { "slot": "main_tex", "source": "vfxmento_texture", "generator_id": "Glow", "params": { "radius": 0.5 }, "size": 512, "seed": 42 }
      ]
    }
  ]
}
```

## Minimal `patch.json` (`--mode patch`)
Use exact `layer_path` strings from `existing_prefab_ast.layers[].layer_path`.
```json
{
  "target_prefab": "Assets/ClientVFX/Slash_Blue.prefab",
  "backup_before_patch": true,
  "ops": [
    { "op": "scale_global", "factor": 1.5 },
    { "op": "recolor_layer", "layer_path": "Slash_Blue/ArcMesh", "gradient_hex": ["#E8FFF8", "#00FFAA"], "hdr_intensity": 3.0, "preserve_alpha_curve": true },
    { "op": "update_layer", "layer_path": "Slash_Blue/Embers", "overrides": { "burst_count": 32, "lifetime_mult": 1.2, "size_mult": 1.1, "noise_strength": 1.2 } },
    { "op": "toggle_layer", "layer_path": "Slash_Blue/OptionalGlow", "enabled": false }
  ]
}
```
