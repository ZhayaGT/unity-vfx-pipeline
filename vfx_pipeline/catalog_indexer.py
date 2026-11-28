"""Pre-indexed VFXMento catalog & top-K retriever.

Eliminates redundant `texture search` / `texture show` / `model search` LLM tool turns
by indexing VFXMento's 445 texture generators and 18 model families locally and injecting
only compact top-K relevant candidates into the single-shot compiler prompt.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


def find_default_vfxmento_root() -> Path:
    env_root = os.environ.get("VFXMENTO_ROOT")
    if env_root:
        return Path(env_root).expanduser()

    repo_parent = Path(__file__).resolve().parent.parent.parent
    candidates = [
        repo_parent / "vfxmento-local",
        repo_parent / "vfxmento copy",
        Path.home() / "orca" / "projects" / "vfxmento copy",
        Path.home() / "Tools" / "vfxmento-local",
        Path("C:/Tools/vfxmento-local"),
    ]
    for candidate in candidates:
        if (candidate / "bin" / "vfxmento.mjs").exists():
            return candidate
    return candidates[0]


DEFAULT_VFXMENTO_ROOT = find_default_vfxmento_root()


class VFXMentoCatalogIndex:
    """Caches VFXMento texture/model catalogs and parameter schemas on disk."""

    def __init__(
        self,
        index_path: str | Path,
        vfxmento_root: str | Path = DEFAULT_VFXMENTO_ROOT,
        node_bin: str = "node",
    ) -> None:
        self.index_path = Path(index_path)
        self.vfxmento_root = Path(vfxmento_root)
        self.cli_path = self.vfxmento_root / "bin" / "vfxmento.mjs"
        self.node_bin = node_bin
        self._data: Dict[str, Any] = {"textures": {}, "models": {}}
        if self.index_path.exists():
            self._data = json.loads(self.index_path.read_text(encoding="utf-8"))

    @property
    def texture_ids(self) -> List[str]:
        return sorted(self._data.get("textures", {}).keys())

    @property
    def model_ids(self) -> List[str]:
        return sorted(self._data.get("models", {}).keys())

    def _run_cli_json(self, args: Sequence[str]) -> Any:
        proc = subprocess.run(
            [self.node_bin, str(self.cli_path), *args],
            cwd=str(self.vfxmento_root),
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        return json.loads(proc.stdout)

    def build_base_index(self) -> Dict[str, int]:
        """Fetches full texture & model catalogs without starting a browser."""
        textures_raw = self._run_cli_json(["texture", "catalog"])
        models_raw = self._run_cli_json(["model", "catalog"])

        textures_map: Dict[str, Any] = self._data.get("textures", {})
        for item in textures_raw:
            tid = item["id"]
            existing = textures_map.get(tid, {})
            textures_map[tid] = {
                "id": tid,
                "name": item.get("name", tid),
                "category": item.get("category", "other"),
                "description": item.get("description", ""),
                "params": existing.get("params"),
            }

        models_map: Dict[str, Any] = self._data.get("models", {})
        for item in models_raw:
            mid = item["id"]
            models_map[mid] = {
                "id": mid,
                "name": item.get("name", mid),
                "presets": [
                    {"id": p["id"], "name": p.get("name", p["id"])}
                    for p in item.get("presets", [])
                ],
                "defaults": item.get("defaults", {}),
            }

        self._data = {"textures": textures_map, "models": models_map}
        self.save()
        return {"textures": len(textures_map), "models": len(models_map)}

    def hydrate_texture_params(self, texture_id: str) -> Dict[str, Any]:
        """Lazily fetches and caches `texture show <id>` parameter bounds."""
        entry = self._data.get("textures", {}).get(texture_id)
        if entry and entry.get("params") is not None:
            return entry
        info = self._run_cli_json(["texture", "show", texture_id])
        compact_params = {
            p["key"]: {
                "kind": p.get("kind", "range"),
                "default": p.get("default"),
                "min": p.get("min"),
                "max": p.get("max"),
            }
            for p in info.get("parameters", [])
        }
        self._data.setdefault("textures", {})[texture_id] = {
            "id": info["id"],
            "name": info.get("name", info["id"]),
            "category": info.get("category", "other"),
            "description": info.get("description", ""),
            "params": compact_params,
        }
        self.save()
        return self._data["textures"][texture_id]

    def save(self) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(json.dumps(self._data, indent=2), encoding="utf-8")

    def has_texture(self, texture_id: str) -> bool:
        return texture_id in self._data.get("textures", {})

    def has_model(self, model_id: str, preset_id: Optional[str] = None) -> bool:
        model = self._data.get("models", {}).get(model_id)
        if not model:
            return False
        if preset_id is None:
            return True
        return any(p["id"] == preset_id for p in model.get("presets", []))

    def retrieve_candidates(
        self, query_text: str, top_textures: int = 10, top_models: int = 4
    ) -> Dict[str, Any]:
        """Scores and returns compact top-K textures & models for prompt injection."""
        tokens = set(re.findall(r"[a-z0-9]+", query_text.lower()))
        # Expand common VFX synonyms for better zero-shot recall
        synonym_boost = {
            "fire": {"flame", "ember", "glow", "burn", "smoke", "spark"},
            "slash": {"blade", "arc", "swipe", "trail", "crescent", "ring", "vfx-sheet"},
            "impact": {"glow", "ring", "shockwave", "radial", "star", "burst"},
            "smoke": {"cloud", "fog", "noise", "fbm", "dissolve", "wispy"},
            "magic": {"rune", "circle", "energy", "glow", "spiral", "aura"},
            "lightning": {"bolt", "electric", "arc", "plasma", "energy"},
        }
        expanded = set(tokens)
        for t in tokens:
            expanded.update(synonym_boost.get(t, set()))

        tex_scored = []
        for tid, entry in self._data.get("textures", {}).items():
            hay = f"{tid} {entry.get('name', '')} {entry.get('category', '')} {entry.get('description', '')}".lower()
            hay_tokens = set(re.findall(r"[a-z0-9]+", hay))
            score = len(expanded & hay_tokens)
            if tid.lower() in expanded:
                score += 3
            if entry.get("category", "").lower() in expanded:
                score += 1
            if score > 0:
                tex_scored.append((score, tid, entry))

        tex_scored.sort(key=lambda x: (-x[0], x[1]))
        chosen_tex = [
            {
                "id": e["id"],
                "cat": e["category"],
                "desc": e["description"][:90],
                **(
                    {"param_keys": list(e["params"].keys())}
                    if e.get("params")
                    else {}
                ),
            }
            for _, _, e in tex_scored[:top_textures]
        ]

        model_scored = []
        for mid, entry in self._data.get("models", {}).items():
            preset_str = " ".join(f"{p['id']} {p['name']}" for p in entry.get("presets", []))
            hay = f"{mid} {entry.get('name', '')} {preset_str}".lower()
            hay_tokens = set(re.findall(r"[a-z0-9]+", hay))
            score = len(expanded & hay_tokens)
            if mid == "vfx-sheet" and ({"slash", "arc", "ring", "trail", "blade"} & expanded):
                score += 4
            model_scored.append((score, mid, entry))

        model_scored.sort(key=lambda x: (-x[0], x[1]))
        chosen_models = [
            {
                "id": e["id"],
                "presets": [p["id"] for p in e.get("presets", [])],
                "default_keys": list(e.get("defaults", {}).keys())[:10],
            }
            for _, _, e in model_scored[:top_models]
        ]
        return {"textures": chosen_tex, "models": chosen_models}
