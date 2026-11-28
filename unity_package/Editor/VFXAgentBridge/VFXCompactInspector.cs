using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace VFXAgentBridge
{
    /// <summary>
    /// Compresses a Unity Shuriken Prefab (~15k-35k tokens raw YAML/RQL)
    /// into a semantic CompactVFXAST (~300-600 tokens) by stripping disabled modules.
    /// </summary>
    public static class VFXCompactInspector
    {
        public static string InspectCompactToFileJson(string prefabPath, string outJsonPath)
        {
            string json = InspectCompactJson(prefabPath);
            string dir = Path.GetDirectoryName(outJsonPath);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            File.WriteAllText(outJsonPath, json);
            return $"{{\"status\":\"ok\",\"ast_path\":\"{outJsonPath.Replace("\\", "/")}\"}}";
        }

        public static string InspectCompactJson(string prefabPath)
        {
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(prefabPath);
            if (prefab == null)
            {
                return JsonUtility.ToJson(new CompactVFXASTDto
                {
                    prefab_path = prefabPath,
                    root_name = "ERROR_NOT_FOUND",
                    total_layers = 0,
                    layers = new CompactLayerASTDto[0]
                });
            }

            var systems = prefab.GetComponentsInChildren<ParticleSystem>(true);
            var layerDtos = new List<CompactLayerASTDto>(systems.Length);
            foreach (var ps in systems)
            {
                layerDtos.Add(SummarizeLayer(prefab.transform, ps));
            }

            var extraComponents = new List<string>();
            foreach (var comp in prefab.GetComponentsInChildren<Component>(true))
            {
                if (comp == null || comp is Transform || comp is ParticleSystem || comp is ParticleSystemRenderer)
                    continue;
                string typeName = comp.GetType().Name;
                if (!extraComponents.Contains(typeName))
                    extraComponents.Add(typeName);
            }

            var ast = new CompactVFXASTDto
            {
                prefab_path = prefabPath,
                root_name = prefab.name,
                render_pipeline = "URP",
                total_layers = layerDtos.Count,
                has_non_particle_components = extraComponents.ToArray(),
                layers = layerDtos.ToArray()
            };
            return JsonUtility.ToJson(ast);
        }

        private static CompactLayerASTDto SummarizeLayer(Transform root, ParticleSystem ps)
        {
            var main = ps.main;
            var emission = ps.emission;
            var psr = ps.GetComponent<ParticleSystemRenderer>();

            var activeMods = new List<string>();
            if (ps.emission.enabled) activeMods.Add("Emission");
            if (ps.shape.enabled) activeMods.Add("Shape:" + ps.shape.shapeType);
            if (ps.velocityOverLifetime.enabled) activeMods.Add("VelocityOverLifetime");
            if (ps.colorOverLifetime.enabled) activeMods.Add("ColorOverLifetime");
            if (ps.sizeOverLifetime.enabled) activeMods.Add("SizeOverLifetime");
            if (ps.rotationOverLifetime.enabled) activeMods.Add("RotationOverLifetime");
            if (ps.noise.enabled) activeMods.Add("Noise");
            if (ps.trails.enabled) activeMods.Add("Trails");
            if (ps.textureSheetAnimation.enabled) activeMods.Add("TextureSheet");

            string emissionSummary = $"rate={emission.rateOverTime.constant:0.##}";
            if (emission.burstCount > 0)
            {
                var burst = emission.GetBurst(0);
                emissionSummary += $",burst0={burst.count.constant:0}@{burst.time:0.##}s";
            }

            string shaderName = "";
            string blendMode = "Unknown";
            string mainTexName = "";
            if (psr != null && psr.sharedMaterial != null)
            {
                var mat = psr.sharedMaterial;
                shaderName = mat.shader != null ? mat.shader.name : "";
                if (mat.HasProperty("_Blend"))
                {
                    float b = mat.GetFloat("_Blend");
                    blendMode = b == 2f ? "Additive" : (b == 3f ? "Multiply" : "AlphaBlend");
                }
                else if (mat.IsKeywordEnabled("_BLENDMODE_ADD"))
                {
                    blendMode = "Additive";
                }
                if (mat.HasProperty("_BaseMap") && mat.GetTexture("_BaseMap") != null)
                    mainTexName = mat.GetTexture("_BaseMap").name;
                else if (mat.mainTexture != null)
                    mainTexName = mat.mainTexture.name;
            }

            string meshName = (psr != null && psr.renderMode == ParticleSystemRenderMode.Mesh && psr.mesh != null)
                ? psr.mesh.name
                : "";

            return new CompactLayerASTDto
            {
                layer_path = GetRelativePath(root, ps.transform),
                active = ps.gameObject.activeSelf,
                duration = main.duration,
                looping = main.loop,
                lifetime_summary = SummarizeMinMax(main.startLifetime),
                size_summary = SummarizeMinMax(main.startSize),
                speed_summary = SummarizeMinMax(main.startSpeed),
                emission_summary = emissionSummary,
                active_modules = activeMods.ToArray(),
                shader_name = shaderName,
                blend_mode = blendMode,
                main_tex_name = mainTexName,
                mesh_name = meshName,
                color_summary = ColorToHex(main.startColor.color)
            };
        }

        private static string GetRelativePath(Transform root, Transform target)
        {
            if (target == root) return root.name;
            var stack = new Stack<string>();
            var cur = target;
            while (cur != null && cur != root)
            {
                stack.Push(cur.name);
                cur = cur.parent;
            }
            return root.name + "/" + string.Join("/", stack);
        }

        private static string SummarizeMinMax(ParticleSystem.MinMaxCurve curve)
        {
            switch (curve.mode)
            {
                case ParticleSystemCurveMode.Constant:
                    return $"{curve.constant:0.###}";
                case ParticleSystemCurveMode.TwoConstants:
                    return $"[{curve.constantMin:0.###}, {curve.constantMax:0.###}]";
                default:
                    return $"curve(mult={curve.curveMultiplier:0.###})";
            }
        }

        private static string ColorToHex(Color c)
        {
            Color32 c32 = c;
            return $"#{c32.r:X2}{c32.g:X2}{c32.b:X2}";
        }
    }
}
