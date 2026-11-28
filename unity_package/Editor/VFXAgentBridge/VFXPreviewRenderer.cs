using System;
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace VFXAgentBridge
{
    /// <summary>
    /// Simulates Shuriken deterministically in an isolated Editor PreviewScene
    /// (zero Play Mode overhead) and outputs a single 1x3 PNG contact sheet + metrics.
    /// </summary>
    public static class VFXPreviewRenderer
    {
        public static string RenderPreviewStripJson(string prefabPath, string timestampsCsv = "0.1,0.35,0.7")
        {
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(prefabPath);
            if (prefab == null)
            {
                return JsonUtility.ToJson(new PreviewMetricsDto
                {
                    prefab_path = prefabPath,
                    has_missing_material = true
                });
            }

            float[] timestamps = ParseTimestamps(timestampsCsv);
            const int frameSize = 256;
            int totalWidth = frameSize * timestamps.Length;

            var scene = EditorSceneManager.NewPreviewScene();
            GameObject instance = null;
            GameObject camGo = null;
            RenderTexture rt = null;
            Texture2D strip = null;

            int maxParticlesObserved = 0;
            Bounds combinedBounds = new Bounds(Vector3.zero, Vector3.zero);
            bool missingMaterial = false;
            bool nullTexture = false;

            try
            {
                instance = (GameObject)PrefabUtility.InstantiatePrefab(prefab, scene);
                instance.transform.position = Vector3.zero;

                var systems = instance.GetComponentsInChildren<ParticleSystem>(true);
                foreach (var ps in systems)
                {
                    var psr = ps.GetComponent<ParticleSystemRenderer>();
                    if (psr == null || psr.sharedMaterial == null)
                    {
                        missingMaterial = true;
                    }
                    else
                    {
                        var mat = psr.sharedMaterial;
                        bool hasTex = (mat.HasProperty("_BaseMap") && mat.GetTexture("_BaseMap") != null)
                                      || mat.mainTexture != null;
                        if (!hasTex) nullTexture = true;
                    }
                }

                camGo = new GameObject("VFXPreviewCamera");
                UnityEngine.SceneManagement.SceneManager.MoveGameObjectToScene(camGo, scene);
                var cam = camGo.AddComponent<Camera>();
                cam.scene = scene;
                cam.clearFlags = CameraClearFlags.SolidColor;
                cam.backgroundColor = new Color(0.09f, 0.09f, 0.11f, 1f);
                cam.transform.position = new Vector3(0f, 2.4f, -3.2f);
                cam.transform.LookAt(Vector3.zero);

                rt = new RenderTexture(frameSize, frameSize, 16, RenderTextureFormat.ARGB32);
                cam.targetTexture = rt;
                strip = new Texture2D(totalWidth, frameSize, TextureFormat.RGBA32, false);

                for (int i = 0; i < timestamps.Length; i++)
                {
                    float t = timestamps[i];
                    int frameCount = 0;
                    foreach (var ps in systems)
                    {
                        ps.Simulate(t, withChildren: false, restart: true, fixedTimeStep: false);
                        frameCount += ps.particleCount;
                        var psr = ps.GetComponent<ParticleSystemRenderer>();
                        if (psr != null && psr.bounds.size != Vector3.zero)
                            combinedBounds.Encapsulate(psr.bounds);
                    }
                    if (frameCount > maxParticlesObserved) maxParticlesObserved = frameCount;

                    cam.Render();
                    RenderTexture.active = rt;
                    strip.ReadPixels(new Rect(0, 0, frameSize, frameSize), i * frameSize, 0);
                    RenderTexture.active = null;
                }
                strip.Apply();

                string outDir = "Logs/VFXPreviews";
                Directory.CreateDirectory(outDir);
                string outPng = Path.Combine(outDir, $"{Path.GetFileNameWithoutExtension(prefabPath)}_strip.png");
                File.WriteAllBytes(outPng, strip.EncodeToPNG());

                return JsonUtility.ToJson(new PreviewMetricsDto
                {
                    prefab_path = prefabPath,
                    preview_image_path = outPng.Replace("\\", "/"),
                    total_active_particles = maxParticlesObserved,
                    bounds_size = new[] { combinedBounds.size.x, combinedBounds.size.y, combinedBounds.size.z },
                    has_missing_material = missingMaterial,
                    has_null_texture = nullTexture
                });
            }
            finally
            {
                if (rt != null) UnityEngine.Object.DestroyImmediate(rt);
                if (strip != null) UnityEngine.Object.DestroyImmediate(strip);
                if (camGo != null) UnityEngine.Object.DestroyImmediate(camGo);
                if (instance != null) UnityEngine.Object.DestroyImmediate(instance);
                EditorSceneManager.ClosePreviewScene(scene);
            }
        }

        private static float[] ParseTimestamps(string csv)
        {
            if (string.IsNullOrEmpty(csv)) return new[] { 0.1f, 0.35f, 0.7f };
            var parts = csv.Split(',');
            var result = new float[parts.Length];
            for (int i = 0; i < parts.Length; i++)
            {
                if (!float.TryParse(parts[i].Trim(), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out result[i]))
                    result[i] = 0.25f * (i + 1);
            }
            return result;
        }
    }
}
