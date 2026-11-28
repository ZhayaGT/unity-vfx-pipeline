---
name: unity-vfx-pipeline
description: >-
  Token-efficient, deterministic workflow for creating new Unity 6.3 URP Shuriken VFX
  or modifying existing client VFX prefabs using VFXMento Local and ai-game-developer MCP.
  Use whenever the user asks to create, edit, recolor, rescale, or inspect Unity VFX / ParticleSystem prefabs.
---

# Unity 6.3 URP + VFXMento VFX Pipeline

Follow this strict 4-step workflow to minimize token usage and guarantee deterministic results across all models (Hydrogen, DeepSeek v4.1 Flash, GPT Luna, GLM 5.3 Flash).

**CRITICAL RULES:**
- **NEVER** inspect or edit `ParticleSystem` modules property-by-property with `rql-query` or `rql-mutate`. Always use `script-execute` calling `VFXAgentBridge.VFXMcpEntrypoint`.
- **NEVER** run `node bin/vfxmento.mjs texture search/show/generate` directly via shell. Always use [vfx_cli.py](./scripts/vfx_cli.py).
- **NEVER** keep client reference images in the main conversation context across build/MCP turns. Delegate visual inspection to a single-turn `flash` subagent when a reference image/video exists.

---

## Step 1: Prepare Context (0 LLM Tokens)

1. **If modifying an existing client prefab**, extract its stripped AST to disk in 1 MCP call (`script-execute`):
   - `className`: `"VFXAgentBridge.VFXMcpEntrypoint"`
   - `methodName`: `"InspectCompactToFile"`
   - `parameters`: `{"prefabPath": "<Assets/.../Client.prefab>", "outJsonPath": "<UnityProject>/Temp/vfx_work/ast.json"}`
   *(Include `["VFXAgentBridge"]` only if the C# files live in `.ai-game-dev/snippets/VFXAgentBridge` instead of `Assets/Editor/VFXAgentBridge`).*

2. **Run `prep`** via `run_command` using the `scripts/vfx_cli.py` sibling of this `SKILL.md` (e.g. `~/.gemini/config/skills/unity-vfx-pipeline/scripts/vfx_cli.py`):
   ```bash
   python "<SKILL_DIR>/scripts/vfx_cli.py" prep \
     --query "<short effect keywords>" \
     --ref "<optional local image/gif/video>" \
     --url "<optional YouTube or video URL>" \
     --ast "<optional Temp/vfx_work/ast.json>" \
     --work-dir "<UnityProject>/Temp/vfx_work"
   ```

---

## Step 2: Compile Spec/Patch JSON (Isolate Vision in Subagent)

- **If `processed_image_path` exists**: Call `invoke_subagent` with `TypeName: "self"` and `Model: "flash"` using this prompt:
  1. Read [spec_cheatsheet.md](./references/spec_cheatsheet.md) and `<work_dir>/prep_context.json`.
  2. View `<processed_image_path>` ONCE.
  3. Write valid JSON to `<work_dir>/spec.json` (for `create`) or `<work_dir>/patch.json` (for `modify`) and return ONLY the file path.
  *(Image tokens stay isolated in the subagent and never pollute the main thread!)*
- **If text-only (no reference image)**: Read [spec_cheatsheet.md](./references/spec_cheatsheet.md) and `<work_dir>/prep_context.json`, then write `<work_dir>/spec.json` or `<work_dir>/patch.json` directly.

---

## Step 3: Validate, Cache & Generate Assets (0 LLM Tokens)

Run `build` via `run_command`:
```bash
python "<SKILL_DIR>/scripts/vfx_cli.py" build \
  --mode create|patch \
  --input "<work_dir>/spec.json" \
  --out "<work_dir>/unity_payload.json" \
  --unity-root "<UnityProject>" \
  --ast "<optional Temp/vfx_work/ast.json>"
```
- If exit code != 0, fix ONLY the reported 1-line `ERROR[SCHEMA]` or `ERROR[LINT]` field in `spec.json`/`patch.json` using `replace_file_content` and re-run `build` (max 1 retry).

---

## Step 4: Single-Call Unity Assembly (`script-execute`)

Call `script-execute` ONCE with zero JSON escaping overhead:
- `className`: `"VFXAgentBridge.VFXMcpEntrypoint"`
- `methodName`: `"CompileOrPatchFromFile"`
- `parameters`:
  ```json
  {
    "mode": "create",
    "targetPath": "Assets/VFX/Generated/<vfx_name>.prefab",
    "payloadFilePath": "<UnityProject>/Temp/vfx_work/unity_payload.json"
  }
  ```

### Optional Visual QA (Only on Explicit Request or Hero VFX)
Call `script-execute` on `VFXAgentBridge.VFXMcpEntrypoint.RenderPreviewStrip` (`prefabPath`, `timestampsCsv: "0.1,0.35,0.7"`) to inspect `total_active_particles`, `has_missing_material`, `has_null_texture`, and the 1x3 contact sheet PNG.
