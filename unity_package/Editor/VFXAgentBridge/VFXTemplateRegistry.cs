using UnityEngine;
using UnityEditor;

namespace VFXAgentBridge
{
    /// <summary>
    /// Pre-authored URP Shuriken emitter archetypes so non-frontier models
    /// do not need to hallucinate curve tangents, shape math, or renderer defaults.
    /// </summary>
    public static class VFXTemplateRegistry
    {
        public static void ApplyTemplate(ParticleSystem ps, ParticleSystemRenderer psr, string templateId)
        {
            var main = ps.main;
            var emission = ps.emission;
            var shape = ps.shape;
            var col = ps.colorOverLifetime;
            var sol = ps.sizeOverLifetime;
            var noise = ps.noise;
            var trails = ps.trails;

            main.playOnAwake = true;
            main.simulationSpace = ParticleSystemSimulationSpace.Local;
            emission.enabled = true;
            shape.enabled = true;
            col.enabled = true;
            sol.enabled = false;
            noise.enabled = false;
            trails.enabled = false;

            switch (templateId)
            {
                case "tpl_billboard_burst_core":
                    psr.renderMode = ParticleSystemRenderMode.Billboard;
                    shape.shapeType = ParticleSystemShapeType.Sphere;
                    shape.radius = 0.05f;
                    sol.enabled = true;
                    sol.size = new ParticleSystem.MinMaxCurve(1f, AnimationCurve.EaseInOut(0f, 0.25f, 1f, 1.15f));
                    break;

                case "tpl_stretched_sparks_gravity":
                    psr.renderMode = ParticleSystemRenderMode.Stretch;
                    psr.velocityScale = 0.08f;
                    psr.lengthScale = 2.0f;
                    main.gravityModifier = 0.65f;
                    shape.shapeType = ParticleSystemShapeType.Sphere;
                    shape.radius = 0.2f;
                    sol.enabled = true;
                    sol.size = new ParticleSystem.MinMaxCurve(1f, AnimationCurve.Linear(0f, 1f, 1f, 0.1f));
                    noise.enabled = true;
                    noise.strength = 0.8f;
                    noise.frequency = 1.5f;
                    break;

                case "tpl_slash_mesh_arc":
                    psr.renderMode = ParticleSystemRenderMode.Mesh;
                    psr.alignment = ParticleSystemRenderSpace.Local;
                    shape.enabled = false;
                    sol.enabled = true;
                    sol.size = new ParticleSystem.MinMaxCurve(1f, AnimationCurve.EaseInOut(0f, 0.85f, 1f, 1.05f));
                    break;

                case "tpl_ring_shockwave":
                    psr.renderMode = ParticleSystemRenderMode.HorizontalBillboard;
                    shape.enabled = false;
                    sol.enabled = true;
                    sol.size = new ParticleSystem.MinMaxCurve(1f, new AnimationCurve(
                        new Keyframe(0f, 0.1f, 0f, 3.5f),
                        new Keyframe(1f, 1.25f, 0.1f, 0f)
                    ));
                    break;

                case "tpl_smoke_dissolve_alpha":
                    psr.renderMode = ParticleSystemRenderMode.Billboard;
                    shape.shapeType = ParticleSystemShapeType.Cone;
                    shape.angle = 25f;
                    shape.radius = 0.25f;
                    main.gravityModifier = -0.15f;
                    sol.enabled = true;
                    sol.size = new ParticleSystem.MinMaxCurve(1f, AnimationCurve.EaseInOut(0f, 0.4f, 1f, 1.6f));
                    noise.enabled = true;
                    noise.strength = 0.45f;
                    noise.frequency = 0.6f;
                    break;

                case "tpl_trail_ribbon":
                    psr.renderMode = ParticleSystemRenderMode.Billboard;
                    shape.shapeType = ParticleSystemShapeType.Sphere;
                    shape.radius = 0.1f;
                    trails.enabled = true;
                    trails.ratio = 1.0f;
                    trails.lifetime = new ParticleSystem.MinMaxCurve(0.25f);
                    trails.widthOverTrail = new ParticleSystem.MinMaxCurve(1f, AnimationCurve.Linear(0f, 1f, 1f, 0f));
                    break;

                case "tpl_aura_loop_orbit":
                    psr.renderMode = ParticleSystemRenderMode.Billboard;
                    shape.shapeType = ParticleSystemShapeType.Circle;
                    shape.radius = 0.8f;
                    shape.radiusThickness = 0.2f;
                    var vol = ps.velocityOverLifetime;
                    vol.enabled = true;
                    vol.orbitalY = new ParticleSystem.MinMaxCurve(2.2f);
                    break;

                default:
                    psr.renderMode = ParticleSystemRenderMode.Billboard;
                    shape.shapeType = ParticleSystemShapeType.Sphere;
                    break;
            }
        }

        public static Shader ResolveParticleShader(string renderPipeline)
        {
            if (renderPipeline == "URP")
            {
                var urp = Shader.Find("Universal Render Pipeline/Particles/Unlit");
                if (urp != null) return urp;
            }
            else if (renderPipeline == "HDRP")
            {
                var hdrp = Shader.Find("HDRP/Particles/Unlit");
                if (hdrp != null) return hdrp;
            }
            var fallback = Shader.Find("Particles/Standard Unlit");
            return fallback != null ? fallback : Shader.Find("Legacy Shaders/Particles/Alpha Blended");
        }

        public static void ConfigureURPMaterialBlend(Material mat, string blendMode)
        {
            if (mat == null) return;

            // URP Particles/Unlit uses _Surface (0=Opaque, 1=Transparent) and _Blend (0=Alpha, 1=Premultiply, 2=Additive, 3=Multiply)
            if (mat.HasProperty("_Surface"))
                mat.SetFloat("_Surface", 1f);

            if (blendMode == "Additive")
            {
                if (mat.HasProperty("_Blend")) mat.SetFloat("_Blend", 2f);
                if (mat.HasProperty("_SrcBlend")) mat.SetFloat("_SrcBlend", (float)UnityEngine.Rendering.BlendMode.SrcAlpha);
                if (mat.HasProperty("_DstBlend")) mat.SetFloat("_DstBlend", (float)UnityEngine.Rendering.BlendMode.One);
                mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
                mat.EnableKeyword("_BLENDMODE_ADD");
                mat.DisableKeyword("_ALPHABLEND_ON");
                mat.renderQueue = 3000;
            }
            else if (blendMode == "Multiply")
            {
                if (mat.HasProperty("_Blend")) mat.SetFloat("_Blend", 3f);
                if (mat.HasProperty("_SrcBlend")) mat.SetFloat("_SrcBlend", (float)UnityEngine.Rendering.BlendMode.DstColor);
                if (mat.HasProperty("_DstBlend")) mat.SetFloat("_DstBlend", (float)UnityEngine.Rendering.BlendMode.Zero);
                mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
                mat.renderQueue = 3000;
            }
            else // AlphaBlend
            {
                if (mat.HasProperty("_Blend")) mat.SetFloat("_Blend", 0f);
                if (mat.HasProperty("_SrcBlend")) mat.SetFloat("_SrcBlend", (float)UnityEngine.Rendering.BlendMode.SrcAlpha);
                if (mat.HasProperty("_DstBlend")) mat.SetFloat("_DstBlend", (float)UnityEngine.Rendering.BlendMode.OneMinusSrcAlpha);
                mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
                mat.EnableKeyword("_ALPHABLEND_ON");
                mat.DisableKeyword("_BLENDMODE_ADD");
                mat.renderQueue = 3000;
            }

            if (mat.HasProperty("_ZWrite"))
                mat.SetFloat("_ZWrite", 0f);

            EditorUtility.SetDirty(mat);
        }
    }
}
