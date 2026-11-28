using UnityEditor;
using UnityEngine;

namespace VFXAgentBridge
{
    /// <summary>
    /// Automatically enforces URP VFX import settings for assets dropped into
    /// Assets/VFX/_GeneratedCache/ so the AI never wastes MCP calls in the Inspector.
    /// </summary>
    public class VFXAssetPostprocessor : AssetPostprocessor
    {
        private const string CacheFolderPrefix = "Assets/VFX/_GeneratedCache/";

        private void OnPreprocessTexture()
        {
            if (!assetPath.StartsWith(CacheFolderPrefix)) return;

            var importer = (TextureImporter)assetImporter;
            bool isMaskOrNoise = assetPath.Contains("_mask") || assetPath.Contains("_noise") || assetPath.Contains("Noise");

            importer.textureType = TextureImporterType.Default;
            importer.sRGBTexture = !isMaskOrNoise;
            importer.alphaSource = TextureImporterAlphaSource.FromInput;
            importer.alphaIsTransparency = !isMaskOrNoise;
            importer.wrapMode = isMaskOrNoise ? TextureWrapMode.Repeat : TextureWrapMode.Clamp;
            importer.maxTextureSize = 512;
            importer.mipmapEnabled = true;
        }

        private void OnPreprocessModel()
        {
            if (!assetPath.StartsWith(CacheFolderPrefix)) return;

            var importer = (ModelImporter)assetImporter;
            importer.isReadable = true; // Required by ParticleSystem Mesh renderer at runtime
            importer.importBlendShapes = false;
            importer.importCameras = false;
            importer.importLights = false;
            importer.materialImportMode = ModelImporterMaterialImportMode.None;
            importer.animationType = ModelImporterAnimationType.None;
        }
    }
}
