"""Generate a CycloneDX 1.5 JSON SBOM (`docs/sbom.json`) from all three lockfiles (M9).

Parses:
  - backend/uv.lock
  - frontend/package-lock.json
  - src-tauri/Cargo.lock

Usage:
  cd backend && uv run python ../scripts/generate-sbom.py
"""

from __future__ import annotations

import json
import tomllib
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _parse_uv_lock(path: Path) -> list[dict[str, str]]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = []
    for pkg in data.get("package", []):
        name = pkg.get("name")
        ver = pkg.get("version")
        if name and ver:
            out.append({"type": "library", "name": name, "version": ver, "purl": f"pkg:pypi/{name}@{ver}"})
    return out


def _parse_npm_lock(path: Path) -> list[dict[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    seen: set[tuple[str, str]] = set()
    for key, info in (data.get("packages") or {}).items():
        if not key or info.get("dev"):
            continue
        name = key.split("node_modules/")[-1]
        ver = info.get("version")
        if name and ver and (name, ver) not in seen:
            seen.add((name, ver))
            out.append({"type": "library", "name": name, "version": ver, "purl": f"pkg:npm/{name}@{ver}"})
    return out


def _parse_cargo_lock(path: Path) -> list[dict[str, str]]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = []
    seen: set[tuple[str, str]] = set()
    for pkg in data.get("package", []):
        name = pkg.get("name")
        ver = pkg.get("version")
        if name and ver and (name, ver) not in seen:
            seen.add((name, ver))
            out.append({"type": "library", "name": name, "version": ver, "purl": f"pkg:cargo/{name}@{ver}"})
    return out


def main() -> None:
    components = (
        _parse_uv_lock(REPO_ROOT / "backend" / "uv.lock")
        + _parse_npm_lock(REPO_ROOT / "frontend" / "package-lock.json")
        + _parse_cargo_lock(REPO_ROOT / "src-tauri" / "Cargo.lock")
    )
    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
            "component": {"type": "application", "name": "INTEK-PI", "version": "0.1.0"},
        },
        "components": components,
    }
    out_path = REPO_ROOT / "docs" / "sbom.json"
    out_path.write_text(json.dumps(sbom, indent=2), encoding="utf-8")
    print(f"Wrote {out_path} with {len(components)} components.")


if __name__ == "__main__":
    main()
