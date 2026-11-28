#!/usr/bin/env python3
"""Cross-platform Antigravity skill wrapper invoking vfx_pipeline.cli from any directory."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _resolve_pipeline_root() -> Path:
    env_root = os.environ.get("VFX_PIPELINE_ROOT")
    if env_root:
        return Path(env_root).expanduser()

    marker = Path(__file__).resolve().parent / ".pipeline_root"
    if marker.exists():
        candidate = Path(marker.read_text(encoding="utf-8").strip()).expanduser()
        if (candidate / "vfx_pipeline").exists():
            return candidate

    repo_root = Path(__file__).resolve().parents[3]
    if (repo_root / "vfx_pipeline").exists():
        return repo_root

    raise RuntimeError(
        "Cannot locate unity-vfx-pipeline repo. Run scripts/install_skill.py or set VFX_PIPELINE_ROOT."
    )


try:
    import vfx_pipeline.cli  # noqa: F401
except ImportError:
    root = _resolve_pipeline_root()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

from vfx_pipeline.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
