"""Installs the unity-vfx-pipeline Antigravity Global Skill on the current device."""

from __future__ import annotations

import shutil
from pathlib import Path


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    src_skill = repo_root / "antigravity_skill" / "unity-vfx-pipeline"
    dest_skill = Path.home() / ".gemini" / "config" / "skills" / "unity-vfx-pipeline"

    if dest_skill.exists():
        shutil.rmtree(dest_skill)
    dest_skill.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src_skill, dest_skill)

    marker = dest_skill / "scripts" / ".pipeline_root"
    marker.write_text(str(repo_root), encoding="utf-8")

    print(f"Installed Antigravity skill -> {dest_skill}")
    print(f"Linked pipeline repo root -> {repo_root}")


if __name__ == "__main__":
    main()
