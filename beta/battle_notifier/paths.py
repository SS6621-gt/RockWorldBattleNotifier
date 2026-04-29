from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    bundle_root: Path
    writable_root: Path


def get_app_paths() -> AppPaths:
    if getattr(sys, "frozen", False):
        bundle_root = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        writable_root = Path(sys.executable).resolve().parent
        return AppPaths(bundle_root=bundle_root, writable_root=writable_root)

    project_root = Path(__file__).resolve().parent.parent
    return AppPaths(bundle_root=project_root, writable_root=project_root)
