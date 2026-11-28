namespace VFXAgentBridge
{
    /// <summary>
    /// Single-entry MCP endpoints callable via `ai-game-developer` `script-execute`.
    /// Prefer `*FromFile` / `*ToFile` methods from Antigravity to eliminate JSON escaping overhead.
    /// </summary>
    public static class VFXMcpEntrypoint
    {
        public static string InspectCompact(string prefabPath)
        {
            return VFXCompactInspector.InspectCompactJson(prefabPath);
        }

        public static string InspectCompactToFile(string prefabPath, string outJsonPath)
        {
            return VFXCompactInspector.InspectCompactToFileJson(prefabPath, outJsonPath);
        }

        public static string CompileOrPatch(string mode, string targetPath, string payloadJson)
        {
            return VFXCompilerAndPatcher.CompileOrPatchJson(mode, targetPath, payloadJson);
        }

        public static string CompileOrPatchFromFile(string mode, string targetPath, string payloadFilePath)
        {
            return VFXCompilerAndPatcher.CompileOrPatchFromFileJson(mode, targetPath, payloadFilePath);
        }

        public static string RenderPreviewStrip(string prefabPath, string timestampsCsv = "0.1,0.35,0.7")
        {
            return VFXPreviewRenderer.RenderPreviewStripJson(prefabPath, timestampsCsv);
        }
    }
}
