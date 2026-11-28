# Unity 6.3 URP + VFXMento AI VFX Pipeline

Arsitektur pipeline VFX terotomasi yang dirancang ulang untuk **hemat token drastis**, **deterministik pada model non-frontier** (*Hydrogen*, *DeepSeek v4.1 Flash*, *GPT Luna*, *GLM 5.3 Flash*), serta mendukung pembuatan VFX baru (*from scratch*) maupun modifikasi prefab klien secara *non-destructive*.

## Struktur Proyek

```text
unity-vfx-pipeline/
├── vfx_pipeline/
│   ├── schemas.py           # Strict Pydantic v2 / JSON Schema (VFXSpec, VFXPatch, CompactVFXAST)
│   ├── preprocess.py        # 0-token resize <=768px, 2x2 grid temporal, K-Means palette & blend hint
│   ├── catalog_indexer.py   # Index lokal 445 texture + 18 model VFXMento & top-K retriever
│   ├── linter.py            # Tech-Art Budget & bounds validator (0-token guardrail)
│   ├── vfxmento_runner.py   # SHA-256 asset cache + typed runner untuk bin/vfxmento.mjs
│   ├── unity_mcp_client.py  # Adapter 1-call `script-execute` untuk ai-game-developer MCP (Unity 6.3)
│   └── orchestrator.py      # Deterministic FSM Orchestrator (image eviction + max 1 repair)
├── unity_package/
│   ├── Editor/VFXAgentBridge/
│   │   ├── VFXModels.cs             # Zero-dependency JsonUtility DTOs
│   │   ├── VFXTemplateRegistry.cs   # Preset Shuriken URP + Particles/Unlit blend configurator
│   │   ├── VFXCompactInspector.cs   # vfx_inspect_compact (~300-600 token AST)
│   │   ├── VFXCompilerAndPatcher.cs # Atomic Create & Non-Destructive Patch + HDR linear conversion
│   │   ├── VFXPreviewRenderer.cs    # Offscreen 1x3 contact sheet via ParticleSystem.Simulate
│   │   ├── VFXAssetPostprocessor.cs # Auto sRGB/wrapMode/isReadable untuk Assets/VFX/_GeneratedCache/
│   │   └── VFXMcpEntrypoint.cs      # Static entrypoint untuk `script-execute`
│   └── Tests/Editor/VFXAgentBridgeTests.cs
└── tests/
    └── test_pipeline.py
```

## Setup di Device Baru (Windows / Linux / macOS)

1. **Clone & Install Dependensi Python**:
   ```bash
   git clone https://github.com/ZhayaGT/unity-vfx-pipeline.git
   cd unity-vfx-pipeline
   pip install -e .
   ```
   *(Atau cukup `pip install numpy pillow pydantic` tanpa `pip install -e .`.)*
2. **Pasang Global Skill Antigravity**:
   ```bash
   python scripts/install_skill.py
   ```
   Ini menyalin `antigravity_skill/unity-vfx-pipeline/` ke `~/.gemini/config/skills/unity-vfx-pipeline/` (Windows: `%USERPROFILE%\.gemini\config\skills\unity-vfx-pipeline\`) dan menautkan path repo lokalnya.
3. **Konfigurasi Lokasi `vfxmento-local` (jika tidak di path default)**:
   Set environment variable `VFXMENTO_ROOT` ke folder repo `vfxmento-local` di device tersebut (mis. Windows PowerShell: `$env:VFXMENTO_ROOT = 'C:\Tools\vfxmento-local'`).
4. **Pasang C# Bridge di Unity 6.3 (URP)**:
   Salin folder `unity_package/Editor/VFXAgentBridge/` ke proyek Unity 6.3 Anda di:
   - `Assets/Editor/VFXAgentBridge/` (agar otomatis terkompilasi di Editor), **atau**
   - `<UnityProject>/.ai-game-dev/snippets/VFXAgentBridge/` (untuk dipanggil lewat parameter `include` di tool `script-execute`).
5. **Pasang Workspace Rule (Opsional, Sangat Disarankan)**:
   Salin `.agents/rules/unity-vfx.md` ke `.agents/rules/unity-vfx.md` di proyek Unity Anda agar agen tidak pernah memakai `rql-query`/`rql-mutate` secara granular ke `ParticleSystem`.
6. **Siapkan Cache Folder di Unity**:
   Buat folder `Assets/VFX/_GeneratedCache/` di proyek Unity Anda. `VFXAssetPostprocessor` otomatis mengatur import texture (`_mask`/`_noise` non-sRGB repeat, glow clamp) dan `isReadable = true` pada mesh FBX/GLB.
7. **Opsional (Untuk Referensi Link YouTube / Video `.mp4`/`.webm`)**:
   Pastikan `yt-dlp` dan `ffmpeg` tersedia di `PATH` agar `vfx_cli.py prep --url <link>` bisa mengunduh stream low-res dan mengekstrak *burst keyframe* otomatis (Windows: `winget install yt-dlp.yt-dlp Gyan.FFmpeg`).

## Menjalankan Test Python

```bash
python3 -m unittest discover -s tests -v
```


