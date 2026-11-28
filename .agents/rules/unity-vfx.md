# Unity VFX Pipeline Rules

- When creating or modifying Unity Shuriken (`ParticleSystem`) prefabs, activate and follow the `unity-vfx-pipeline` skill.
- Do NOT inspect or mutate `ParticleSystem` module properties one by one using `rql-query` or `rql-mutate`.
- Always use `script-execute` on `VFXAgentBridge.VFXMcpEntrypoint` (`InspectCompactToFile`, `CompileOrPatchFromFile`, `RenderPreviewStrip`).
- Do NOT run `node bin/vfxmento.mjs` catalog searches directly; use `vfx_cli.py prep` and `vfx_cli.py build`.
