using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace VFXAgentBridge
{
    /// <summary>
    /// Atomic Unity 6.3 URP Shuriken Compiler & Non-Destructive Prefab Patcher.
    /// Executes Create or Patch in 1 single MCP round-trip inside an AssetDatabase batch.
    /// </summary>
    public static class VFXCompilerAndPatcher
    {
        public static string CompileOrPatchFromFileJson(string mode, string targetPath, string payloadFilePath)
        {
            if (string.IsNullOrEmpty(payloadFilePath) || !File.Exists(payloadFilePath))
            {
                return JsonUtility.ToJson(new CompileReceiptDto
                {
                    status = "error",
                    mode = mode,
                    prefab_path = targetPath,
                    layers_processed = 0,
                    warnings = new[] { $"Payload file not found: '{payloadFilePath}'" }
                });
            }
            AssetDatabase.Refresh();
            string payloadJson = File.ReadAllText(payloadFilePath);
            return CompileOrPatchJson(mode, targetPath, payloadJson);
        }

        public static string CompileOrPatchJson(string mode, string targetPath, string payloadJson)
        {
            var warnings = new List<string>();
            int processed = 0;

            EnsureParentFolder(targetPath);

            if (mode == "patch")
            {
                var prePatch = JsonUtility.FromJson<VFXPatchDto>(payloadJson);
                if (prePatch != null && prePatch.backup_before_patch && File.Exists(targetPath))
                {
                    string backupPath = targetPath.Replace(".prefab", "_backup.prefab");
                    AssetDatabase.CopyAsset(targetPath, backupPath);
                }
            }

            try
            {
                AssetDatabase.StartAssetEditing();
                if (mode == "create")
                {
                    var spec = JsonUtility.FromJson<VFXSpecDto>(payloadJson);
                    processed = ExecuteCreate(targetPath, spec, warnings);
                }
                else if (mode == "patch")
                {
                    var patch = JsonUtility.FromJson<VFXPatchDto>(payloadJson);
                    processed = ExecutePatch(targetPath, patch, warnings);
                }
                else
                {
                    return JsonUtility.ToJson(new CompileReceiptDto
                    {
                        status = "error",
                        mode = mode,
                        prefab_path = targetPath,
                        layers_processed = 0,
                        warnings = new[] { $"Unknown mode '{mode}'" }
                    });
                }
            }
            finally
            {
                AssetDatabase.StopAssetEditing();
                AssetDatabase.SaveAssets();
                AssetDatabase.Refresh();
            }

            return JsonUtility.ToJson(new CompileReceiptDto
            {
                status = "ok",
                mode = mode,
                prefab_path = targetPath,
                layers_processed = processed,
                warnings = warnings.ToArray()
            });
        }

        private static int ExecuteCreate(string prefabPath, VFXSpecDto spec, List<string> warnings)
        {
            var root = new GameObject(spec.vfx_name);
            string matDir = Path.GetDirectoryName(prefabPath).Replace("\\", "/") + "/Materials";
            EnsureFolderHierarchy(matDir);

            try
            {
                if (spec.layers == null) return 0;

                foreach (var layer in spec.layers)
                {
                    BuildLayerGameObject(root.transform, layer, spec.duration, spec.looping, spec.scale_meters, spec.render_pipeline, matDir, warnings);
                }

                PrefabUtility.SaveAsPrefabAsset(root, prefabPath);
                return spec.layers.Length;
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(root);
            }
        }

        private static int ExecutePatch(string prefabPath, VFXPatchDto patch, List<string> warnings)
        {
            var root = PrefabUtility.LoadPrefabContents(prefabPath);
            string matDir = Path.GetDirectoryName(prefabPath).Replace("\\", "/") + "/Materials";
            EnsureFolderHierarchy(matDir);
            int opsApplied = 0;

            try
            {
                if (patch.ops != null)
                {
                    foreach (var op in patch.ops)
                    {
                        ApplyPatchOp(root, op, matDir, warnings);
                        opsApplied++;
                    }
                }
                PrefabUtility.SaveAsPrefabAsset(root, prefabPath);
            }
            finally
            {
                PrefabUtility.UnloadPrefabContents(root);
            }
            return opsApplied;
        }

        private static void ApplyPatchOp(GameObject root, VFXPatchOpDto op, string matDir, List<string> warnings)
        {
            switch (op.op)
            {
                case "scale_global":
                    foreach (var ps in root.GetComponentsInChildren<ParticleSystem>(true))
                    {
                        ScaleParticleSystem(ps, op.factor);
                    }
                    break;

                case "recolor_layer":
                    var recolorGo = FindLayerByPath(root, op.layer_path);
                    if (recolorGo == null)
                    {
                        warnings.Add($"recolor_layer: path '{op.layer_path}' not found");
                        return;
                    }
                    var rPs = recolorGo.GetComponent<ParticleSystem>();
                    if (rPs != null)
                    {
                        ApplyGradientToLayer(rPs, op.gradient_hex, op.hdr_intensity > 0 ? op.hdr_intensity : 1.0f, op.preserve_alpha_curve);
                    }
                    break;

                case "update_layer":
                    var updateGo = FindLayerByPath(root, op.layer_path);
                    if (updateGo == null)
                    {
                        warnings.Add($"update_layer: path '{op.layer_path}' not found");
                        return;
                    }
                    var uPs = updateGo.GetComponent<ParticleSystem>();
                    if (uPs != null && op.overrides != null)
                    {
                        ApplyOverrides(uPs, uPs.GetComponent<ParticleSystemRenderer>(), op.overrides);
                    }
                    if (uPs != null && op.resolved_assets != null && op.resolved_assets.Length > 0)
                    {
                        BindResolvedAssets(uPs.GetComponent<ParticleSystemRenderer>(), op.resolved_assets, warnings);
                    }
                    break;

                case "add_layer_from_spec":
                    if (op.layer_spec != null)
                    {
                        var parent = string.IsNullOrEmpty(op.parent_path) || op.parent_path == "Root"
                            ? root.transform
                            : (FindLayerByPath(root, op.parent_path)?.transform ?? root.transform);
                        BuildLayerGameObject(parent, op.layer_spec, 1.5f, false, 1.0f, "URP", matDir, warnings);
                    }
                    break;

                case "toggle_layer":
                    var toggleGo = FindLayerByPath(root, op.layer_path);
                    if (toggleGo != null) toggleGo.SetActive(op.enabled);
                    else warnings.Add($"toggle_layer: path '{op.layer_path}' not found");
                    break;
            }
        }

        private static void BuildLayerGameObject(
            Transform parent,
            VFXLayerSpecDto layer,
            float rootDuration,
            bool rootLooping,
            float scaleMeters,
            string renderPipeline,
            string matDir,
            List<string> warnings)
        {
            var go = new GameObject(layer.layer_id);
            go.transform.SetParent(parent, false);
            if (layer.transform != null && layer.transform.rotation_deg != null && layer.transform.rotation_deg.Length == 3)
            {
                go.transform.localEulerAngles = new Vector3(
                    layer.transform.rotation_deg[0],
                    layer.transform.rotation_deg[1],
                    layer.transform.rotation_deg[2]
                );
            }

            var ps = go.AddComponent<ParticleSystem>();
            var psr = go.GetComponent<ParticleSystemRenderer>();
            VFXTemplateRegistry.ApplyTemplate(ps, psr, layer.emitter_template);

            var main = ps.main;
            main.duration = rootDuration;
            main.loop = rootLooping;

            if (layer.timing != null)
            {
                main.startDelay = layer.timing.delay;
                main.startLifetime = new ParticleSystem.MinMaxCurve(layer.timing.lifetime_min, layer.timing.lifetime_max);
                var emission = ps.emission;
                emission.rateOverTime = layer.timing.rate_over_time;
                if (layer.timing.burst_count > 0)
                {
                    emission.SetBursts(new[] { new ParticleSystem.Burst(0f, (short)layer.timing.burst_count) });
                }
            }

            if (layer.transform != null)
            {
                main.startSize = new ParticleSystem.MinMaxCurve(layer.transform.size_min * scaleMeters, layer.transform.size_max * scaleMeters);
                main.startSpeed = new ParticleSystem.MinMaxCurve(layer.transform.speed_min * scaleMeters, layer.transform.speed_max * scaleMeters);
                var shape = ps.shape;
                if (shape.enabled) shape.radius = layer.transform.shape_radius * scaleMeters;
                if (layer.transform.noise_strength > 0f)
                {
                    var noise = ps.noise;
                    noise.enabled = true;
                    noise.strength = layer.transform.noise_strength * scaleMeters;
                }
            }

            // Create and bind material
            string matPath = $"{matDir}/{parent.name}_{layer.layer_id}.mat";
            var mat = new Material(VFXTemplateRegistry.ResolveParticleShader(renderPipeline));
            string blendMode = layer.color != null ? layer.color.blend_mode : "Additive";
            VFXTemplateRegistry.ConfigureURPMaterialBlend(mat, blendMode);
            AssetDatabase.CreateAsset(mat, matPath);
            psr.sharedMaterial = mat;

            if (layer.color != null)
            {
                ApplyGradientToLayer(ps, layer.color.gradient_hex, layer.color.hdr_intensity, preserveAlphaCurve: false);
            }

            if (layer.resolved_assets != null)
            {
                BindResolvedAssets(psr, layer.resolved_assets, warnings);
            }
        }

        private static void BindResolvedAssets(ParticleSystemRenderer psr, ResolvedAssetDto[] assets, List<string> warnings)
        {
            if (psr == null || assets == null) return;
            var mat = psr.sharedMaterial;

            foreach (var asset in assets)
            {
                if (string.IsNullOrEmpty(asset.unity_path) || asset.unity_path.StartsWith("BUILTIN:"))
                    continue;

                if (asset.slot == "mesh")
                {
                    var mesh = AssetDatabase.LoadAssetAtPath<Mesh>(asset.unity_path);
                    if (mesh == null)
                    {
                        foreach (var sub in AssetDatabase.LoadAllAssetsAtPath(asset.unity_path))
                        {
                            if (sub is Mesh subMesh)
                            {
                                mesh = subMesh;
                                break;
                            }
                        }
                    }
                    if (mesh != null)
                    {
                        psr.renderMode = ParticleSystemRenderMode.Mesh;
                        psr.mesh = mesh;
                    }
                    else
                    {
                        warnings.Add($"Mesh not found at '{asset.unity_path}'");
                    }
                }
                else if (mat != null)
                {
                    var tex = AssetDatabase.LoadAssetAtPath<Texture2D>(asset.unity_path);
                    if (tex != null)
                    {
                        if (asset.slot == "main_tex")
                        {
                            if (mat.HasProperty("_BaseMap")) mat.SetTexture("_BaseMap", tex);
                            else mat.mainTexture = tex;
                        }
                        EditorUtility.SetDirty(mat);
                    }
                    else
                    {
                        warnings.Add($"Texture not found at '{asset.unity_path}'");
                    }
                }
            }
        }

        private static void ApplyGradientToLayer(ParticleSystem ps, string[] hexColors, float hdrIntensity, bool preserveAlphaCurve)
        {
            if (hexColors == null || hexColors.Length == 0) return;

            var colMod = ps.colorOverLifetime;
            colMod.enabled = true;

            var colorKeys = new GradientColorKey[hexColors.Length];
            for (int i = 0; i < hexColors.Length; i++)
            {
                if (!ColorUtility.TryParseHtmlString(hexColors[i], out Color parsed))
                    parsed = Color.white;
                // Convert sRGB hex to linear HDR for URP bloom accuracy
                Color hdr = parsed.linear * Mathf.Max(0.1f, hdrIntensity);
                hdr.a = 1f;
                float t = hexColors.Length == 1 ? 0f : (float)i / (hexColors.Length - 1);
                colorKeys[i] = new GradientColorKey(hdr, t);
            }

            GradientAlphaKey[] alphaKeys;
            if (preserveAlphaCurve && colMod.color.gradient != null && colMod.color.gradient.alphaKeys.Length > 0)
            {
                alphaKeys = colMod.color.gradient.alphaKeys;
            }
            else
            {
                alphaKeys = new[]
                {
                    new GradientAlphaKey(0f, 0f),
                    new GradientAlphaKey(1f, 0.12f),
                    new GradientAlphaKey(0.8f, 0.7f),
                    new GradientAlphaKey(0f, 1f)
                };
            }

            var grad = new Gradient();
            grad.SetKeys(colorKeys, alphaKeys);
            colMod.color = new ParticleSystem.MinMaxGradient(grad);
        }

        private static void ScaleParticleSystem(ParticleSystem ps, float factor)
        {
            var main = ps.main;
            main.startSizeMultiplier *= factor;
            main.startSpeedMultiplier *= factor;

            var shape = ps.shape;
            if (shape.enabled)
            {
                shape.radius *= factor;
                shape.scale *= factor;
            }
            var noise = ps.noise;
            if (noise.enabled) noise.strengthMultiplier *= factor;
        }

        private static void ApplyOverrides(ParticleSystem ps, ParticleSystemRenderer psr, LayerOverridesDto ov)
        {
            var main = ps.main;
            var emission = ps.emission;
            if (ov.delay >= 0f) main.startDelay = ov.delay;
            if (ov.lifetime_mult > 0f) main.startLifetimeMultiplier *= ov.lifetime_mult;
            if (ov.size_mult > 0f) main.startSizeMultiplier *= ov.size_mult;
            if (ov.speed_mult >= 0f) main.startSpeedMultiplier *= ov.speed_mult;
            if (ov.burst_count >= 0) emission.SetBursts(new[] { new ParticleSystem.Burst(0f, (short)ov.burst_count) });
            if (ov.rate_over_time >= 0f) emission.rateOverTime = ov.rate_over_time;
            if (ov.noise_strength >= 0f)
            {
                var noise = ps.noise;
                noise.enabled = ov.noise_strength > 0f;
                noise.strengthMultiplier = ov.noise_strength;
            }
            if (!string.IsNullOrEmpty(ov.blend_mode) && psr != null && psr.sharedMaterial != null)
            {
                VFXTemplateRegistry.ConfigureURPMaterialBlend(psr.sharedMaterial, ov.blend_mode);
            }
        }

        private static GameObject FindLayerByPath(GameObject root, string layerPath)
        {
            if (string.IsNullOrEmpty(layerPath) || layerPath == root.name) return root;
            string prefix = root.name + "/";
            string rel = layerPath.StartsWith(prefix) ? layerPath.Substring(prefix.Length) : layerPath;
            var found = root.transform.Find(rel);
            return found != null ? found.gameObject : null;
        }

        private static void EnsureParentFolder(string assetPath)
        {
            string dir = Path.GetDirectoryName(assetPath)?.Replace("\\", "/");
            if (!string.IsNullOrEmpty(dir)) EnsureFolderHierarchy(dir);
        }

        private static void EnsureFolderHierarchy(string folderPath)
        {
            if (AssetDatabase.IsValidFolder(folderPath)) return;
            var parts = folderPath.Split('/');
            string current = parts[0];
            for (int i = 1; i < parts.Length; i++)
            {
                string next = $"{current}/{parts[i]}";
                if (!AssetDatabase.IsValidFolder(next))
                    AssetDatabase.CreateFolder(current, parts[i]);
                current = next;
            }
        }
    }
}
