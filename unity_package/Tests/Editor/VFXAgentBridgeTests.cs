using System.IO;
using NUnit.Framework;
using UnityEditor;
using UnityEngine;

namespace VFXAgentBridge.Tests
{
    public class VFXAgentBridgeTests
    {
        private const string TestDir = "Assets/VFX/_BridgeTestTmp";

        [SetUp]
        public void SetUp()
        {
            if (!AssetDatabase.IsValidFolder("Assets/VFX"))
                AssetDatabase.CreateFolder("Assets", "VFX");
            if (!AssetDatabase.IsValidFolder(TestDir))
                AssetDatabase.CreateFolder("Assets/VFX", "_BridgeTestTmp");
        }

        [TearDown]
        public void TearDown()
        {
            if (AssetDatabase.IsValidFolder(TestDir))
                AssetDatabase.DeleteAsset(TestDir);
        }

        [Test]
        public void CreateFromFile_InspectToFile_And_NonDestructivePatch_Works()
        {
            string prefabPath = $"{TestDir}/TestImpact.prefab";
            string specFile = "Temp/vfx_test_spec.json";
            string astFile = "Temp/vfx_test_ast.json";
            string patchFile = "Temp/vfx_test_patch.json";

            Directory.CreateDirectory("Temp");
            File.WriteAllText(specFile, @"{
                ""vfx_name"": ""TestImpact"",
                ""archetype"": ""impact_radial"",
                ""duration"": 1.2,
                ""looping"": false,
                ""scale_meters"": 1.0,
                ""render_pipeline"": ""URP"",
                ""layers"": [
                    {
                        ""layer_id"": ""core_flash"",
                        ""emitter_template"": ""tpl_billboard_burst_core"",
                        ""timing"": { ""delay"": 0.0, ""lifetime_min"": 0.15, ""lifetime_max"": 0.2, ""burst_count"": 2, ""rate_over_time"": 0.0 },
                        ""transform"": { ""size_min"": 1.0, ""size_max"": 1.5, ""speed_min"": 0.0, ""speed_max"": 0.0, ""shape_radius"": 0.05 },
                        ""color"": { ""blend_mode"": ""Additive"", ""hdr_intensity"": 3.0, ""gradient_hex"": [""#FFFFFF"", ""#FF7B1C""] }
                    }
                ]
            }");

            string createReceiptJson = VFXMcpEntrypoint.CompileOrPatchFromFile("create", prefabPath, specFile);
            var createReceipt = JsonUtility.FromJson<CompileReceiptDto>(createReceiptJson);
            Assert.AreEqual("ok", createReceipt.status);
            Assert.IsNotNull(AssetDatabase.LoadAssetAtPath<GameObject>(prefabPath));

            VFXMcpEntrypoint.InspectCompactToFile(prefabPath, astFile);
            var ast = JsonUtility.FromJson<CompactVFXASTDto>(File.ReadAllText(astFile));
            Assert.AreEqual(1, ast.total_layers);
            Assert.AreEqual("TestImpact/core_flash", ast.layers[0].layer_path);

            File.WriteAllText(patchFile, $@"{{
                ""target_prefab"": ""{prefabPath}"",
                ""backup_before_patch"": false,
                ""ops"": [
                    {{ ""op"": ""scale_global"", ""factor"": 2.0 }},
                    {{ ""op"": ""recolor_layer"", ""layer_path"": ""TestImpact/core_flash"", ""gradient_hex"": [""#E8FFF8"", ""#00FFAA""], ""hdr_intensity"": 2.5 }}
                ]
            }}");

            string patchReceiptJson = VFXMcpEntrypoint.CompileOrPatchFromFile("patch", prefabPath, patchFile);
            var patchReceipt = JsonUtility.FromJson<CompileReceiptDto>(patchReceiptJson);
            Assert.AreEqual("ok", patchReceipt.status);

            var patchedPrefab = AssetDatabase.LoadAssetAtPath<GameObject>(prefabPath);
            var ps = patchedPrefab.GetComponentInChildren<ParticleSystem>();
            Assert.AreEqual(2.0f, ps.main.startSizeMultiplier, 0.01f);
        }
    }
}
