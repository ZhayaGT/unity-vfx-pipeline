"""Builds the local VFXMento catalog index for zero-search prompt injection."""

from __future__ import annotations

import argparse
from pathlib import Path

from vfx_pipeline.catalog_indexer import DEFAULT_VFXMENTO_ROOT, VFXMentoCatalogIndex


def main() -> None:
    parser = argparse.ArgumentParser(description="Build compact VFXMento catalog index.")
    parser.add_argument(
        "--vfxmento-root",
        default=str(DEFAULT_VFXMENTO_ROOT),
        help="Path to vfxmento-local repository.",
    )
    parser.add_argument(
        "--out",
        default="catalog_index.json",
        help="Output JSON index path.",
    )
    args = parser.parse_args()

    indexer = VFXMentoCatalogIndex(Path(args.out), vfxmento_root=Path(args.vfxmento_root))
    counts = indexer.build_base_index()
    print(f"Indexed {counts['textures']} textures and {counts['models']} models -> {args.out}")


if __name__ == "__main__":
    main()
