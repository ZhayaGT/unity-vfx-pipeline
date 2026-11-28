using System;
using System.Collections.Generic;

namespace VFXAgentBridge
{
    [Serializable]
    public class ResolvedAssetDto
    {
        public string slot;
        public string unity_path;
    }

    [Serializable]
    public class LayerTimingDto
    {
        public float delay;
        public float lifetime_min = 0.3f;
        public float lifetime_max = 0.5f;
        public int burst_count;
        public float rate_over_time;
    }

    [Serializable]
    public class LayerTransformDto
    {
        public float size_min = 0.5f;
        public float size_max = 1.0f;
        public float speed_min;
        public float speed_max = 1.0f;
        public float shape_radius = 0.1f;
        public float[] rotation_deg;
        public float noise_strength;
    }

    [Serializable]
    public class LayerColorDto
    {
        public string blend_mode = "Additive";
        public float hdr_intensity = 2.0f;
        public string[] gradient_hex;
    }

    [Serializable]
    public class VFXLayerSpecDto
    {
        public string layer_id;
        public string emitter_template;
        public LayerTimingDto timing;
        public LayerTransformDto transform;
        public LayerColorDto color;
        public ResolvedAssetDto[] resolved_assets;
    }

    [Serializable]
    public class VFXSpecDto
    {
        public string vfx_name;
        public string archetype;
        public float duration = 1.5f;
        public bool looping;
        public float scale_meters = 1.0f;
        public string render_pipeline = "URP";
        public VFXLayerSpecDto[] layers;
    }

    [Serializable]
    public class LayerOverridesDto
    {
        public float delay = -1f;
        public float lifetime_mult = -1f;
        public int burst_count = -1;
        public float rate_over_time = -1f;
        public float size_mult = -1f;
        public float speed_mult = -1f;
        public float noise_strength = -1f;
        public string blend_mode;
    }

    [Serializable]
    public class VFXPatchOpDto
    {
        public string op;
        public float factor = 1.0f;
        public string layer_path;
        public string[] gradient_hex;
        public float hdr_intensity = -1f;
        public bool preserve_alpha_curve = true;
        public LayerOverridesDto overrides;
        public ResolvedAssetDto[] resolved_assets;
        public string parent_path = "Root";
        public VFXLayerSpecDto layer_spec;
        public bool enabled = true;
    }

    [Serializable]
    public class VFXPatchDto
    {
        public string target_prefab;
        public bool backup_before_patch = true;
        public VFXPatchOpDto[] ops;
    }

    [Serializable]
    public class CompactLayerASTDto
    {
        public string layer_path;
        public bool active;
        public float duration;
        public bool looping;
        public string lifetime_summary;
        public string size_summary;
        public string speed_summary;
        public string emission_summary;
        public string[] active_modules;
        public string shader_name;
        public string blend_mode;
        public string main_tex_name;
        public string mesh_name;
        public string color_summary;
    }

    [Serializable]
    public class CompactVFXASTDto
    {
        public string prefab_path;
        public string root_name;
        public string render_pipeline = "URP";
        public int total_layers;
        public string[] has_non_particle_components;
        public CompactLayerASTDto[] layers;
    }

    [Serializable]
    public class CompileReceiptDto
    {
        public string status;
        public string mode;
        public string prefab_path;
        public int layers_processed;
        public string[] warnings;
    }

    [Serializable]
    public class PreviewMetricsDto
    {
        public string prefab_path;
        public string preview_image_path;
        public int total_active_particles;
        public float[] bounds_size;
        public bool has_missing_material;
        public bool has_null_texture;
    }
}
