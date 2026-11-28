"""Content-addressed asset cache & typed VFXMento CLI runner.

Avoids booting VFXMento's headless Chromium when an identical procedural
texture or mesh has already been generated in the project cache.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from .catalog_indexer import DEFAULT_VFXMENTO_ROOT
from .schemas import AssetRequest, AssetSource, PatchOpAddLayer, PatchOpUpdateLayer, VFXPatch, VFXSpec


@dataclass(frozen=True)
class ResolvedAsset:
    slot: str
    unity_asset_path: str
    cache_hit: bool
    cache_key: str


class VFXMentoAssetCacheRunner:
    """Resolves AssetRequests via SHA-256 cache before calling bin/vfxmento.mjs."""

    def __init__(
        self,
        unity_assets_cache_dir: str | Path,
        unity_project_root: str | Path,
        vfxmento_root: str | Path = DEFAULT_VFXMENTO_ROOT,
        node_bin: str = "node",
    ) -> None:
        self.cache_dir = Path(unity_assets_cache_dir)
        self.unity_project_root = Path(unity_project_root)
        self.vfxmento_root = Path(vfxmento_root)
        self.cli_path = self.vfxmento_root / "bin" / "vfxmento.mjs"
        self.node_bin = node_bin
        self.manifest_path = self.cache_dir / "manifest.json"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._manifest: Dict[str, Dict[str, Any]] = (
            json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if self.manifest_path.exists()
            else {}
        )

    @staticmethod
    def compute_cache_key(req: AssetRequest) -> str:
        payload = {
            "source": req.source.value,
            "generator_id": req.generator_id,
            "preset_id": req.preset_id,
            "params": req.params,
            "size": req.size if req.source == AssetSource.VFXMENTO_TEXTURE else None,
            "seed": req.seed if req.source == AssetSource.VFXMENTO_TEXTURE else None,
            "mesh_format": req.mesh_format if req.source == AssetSource.VFXMENTO_MODEL else None,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def _to_unity_asset_path(self, abs_file: Path) -> str:
        try:
            rel = abs_file.resolve().relative_to(self.unity_project_root.resolve())
            return rel.as_posix()
        except ValueError:
            return f"Assets/VFX/_GeneratedCache/{abs_file.name}"

    def _save_manifest(self) -> None:
        self.manifest_path.write_text(json.dumps(self._manifest, indent=2), encoding="utf-8")

    def _run_vfxmento(self, args: List[str], params: Dict[str, Any]) -> Dict[str, Any]:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", encoding="utf-8", delete=True
        ) as tmp:
            json.dump(params, tmp)
            tmp.flush()
            full_cmd = [
                self.node_bin,
                str(self.cli_path),
                *args,
                "--params-file",
                tmp.name,
            ]
            proc = subprocess.run(
                full_cmd,
                cwd=str(self.vfxmento_root),
                capture_output=True,
                text=True,
                check=True,
                timeout=180,
            )
        return json.loads(proc.stdout) if proc.stdout.strip() else {}

    def resolve_asset(self, req: AssetRequest, dry_run: bool = False) -> ResolvedAsset:
        if req.source == AssetSource.EXISTING_ASSET_PATH:
            return ResolvedAsset(
                slot=req.slot,
                unity_asset_path=req.existing_path or "",
                cache_hit=True,
                cache_key="existing",
            )
        if req.source == AssetSource.UNITY_BUILTIN_DEFAULT:
            return ResolvedAsset(
                slot=req.slot,
                unity_asset_path="BUILTIN:Default-Particle",
                cache_hit=True,
                cache_key="builtin",
            )

        key = self.compute_cache_key(req)
        cached = self._manifest.get(key)
        if cached and Path(cached["abs_path"]).exists():
            return ResolvedAsset(
                slot=req.slot,
                unity_asset_path=cached["unity_path"],
                cache_hit=True,
                cache_key=key,
            )

        suffix_tag = "_mask" if req.slot == "dissolve_tex" else ""
        if req.source == AssetSource.VFXMENTO_TEXTURE:
            ext = "png"
            out_file = self.cache_dir / f"{req.generator_id}_{key}{suffix_tag}.{ext}"
            proj_file = self.cache_dir / f"{req.generator_id}_{key}.tex.json"
            args = [
                "texture",
                "generate",
                req.generator_id or "Glow",
                "--size",
                str(req.size),
                "--seed",
                str(req.seed),
                "--out",
                str(out_file),
                "--project",
                str(proj_file),
            ]
        else:
            ext = req.mesh_format
            preset_part = f"_{req.preset_id}" if req.preset_id else ""
            out_file = self.cache_dir / f"{req.generator_id}{preset_part}_{key}.{ext}"
            proj_file = self.cache_dir / f"{req.generator_id}{preset_part}_{key}.model.json"
            args = [
                "model",
                "generate",
                req.generator_id or "vfx-sheet",
                "--format",
                ext,
                "--out",
                str(out_file),
                "--project",
                str(proj_file),
            ]
            if req.preset_id:
                args.extend(["--preset", req.preset_id])

        if not dry_run:
            self._run_vfxmento(args, req.params)

        unity_path = self._to_unity_asset_path(out_file)
        self._manifest[key] = {
            "abs_path": str(out_file),
            "unity_path": unity_path,
            "generator_id": req.generator_id,
            "preset_id": req.preset_id,
        }
        if not dry_run:
            self._save_manifest()

        return ResolvedAsset(
            slot=req.slot,
            unity_asset_path=unity_path,
            cache_hit=False,
            cache_key=key,
        )

    def resolve_spec_assets(
        self, spec: VFXSpec, dry_run: bool = False
    ) -> Dict[str, List[ResolvedAsset]]:
        resolved: Dict[str, List[ResolvedAsset]] = {}
        for layer in spec.layers:
            resolved[layer.layer_id] = [
                self.resolve_asset(asset, dry_run=dry_run) for asset in layer.assets
            ]
        return resolved

    def resolve_patch_assets(
        self, patch: VFXPatch, dry_run: bool = False
    ) -> Dict[str, List[ResolvedAsset]]:
        resolved: Dict[str, List[ResolvedAsset]] = {}
        for idx, op in enumerate(patch.ops):
            if isinstance(op, PatchOpUpdateLayer) and op.replace_assets:
                resolved[f"op_{idx}_{op.layer_path}"] = [
                    self.resolve_asset(a, dry_run=dry_run) for a in op.replace_assets
                ]
            elif isinstance(op, PatchOpAddLayer) and op.layer_spec.assets:
                resolved[f"op_{idx}_{op.layer_spec.layer_id}"] = [
                    self.resolve_asset(a, dry_run=dry_run) for a in op.layer_spec.assets
                ]
        return resolved
