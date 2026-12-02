"""Copy the backend RUNTIME into a local checkout of the Hugging Face Space repository (Phase 10).

    venv\\Scripts\\python scripts\\sync_hf_space.py --space-dir C:\\path\\to\\chequecheck-v2-api            # dry run: shows the plan
    venv\\Scripts\\python scripts\\sync_hf_space.py --space-dir C:\\path\\to\\chequecheck-v2-api --apply    # copy files
    venv\\Scripts\\python scripts\\sync_hf_space.py --space-dir ... --apply --prune                         # also delete stale files

It never runs git and never pushes: review the result in the Space checkout, then commit and push there yourself.

Copied: the runtime packages (api, core, cv_core, validation, mock_bank), config/, app.py, deploy/hf_space/* (Space
README, hf_app.py, requirements, packages), models/registry.json plus the files of every ACTIVE model (sha256
re-checked), the MICR font and the mock-bank seed.
NEVER copied: datasets/ (real IDRBT cheques), data/app.db or any database, stored images, eval/, tests/, dataio/,
training scripts, reports, the frontend, .env or anything matching a secret pattern.
"""

from __future__ import annotations

import argparse
import filecmp
import hashlib
import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PACKAGES = ("api", "core", "cv_core", "validation", "mock_bank", "config")
SINGLE = {"app.py": "app.py", "models/registry.json": "models/registry.json", "data/fonts/micr/GnuMICR.otf": "data/fonts/micr/GnuMICR.otf",
          "data/synth/v1/bank_seed.json": "data/synth/v1/bank_seed.json"}
DEPLOY = REPO / "deploy" / "hf_space"
SKIP_PARTS = {"__pycache__", ".pytest_cache"}
SKIP_PREFIXES = ("cv_core/models/",)  # V1 training artefacts (plots, args with local paths): not used at runtime
FORBIDDEN = ("datasets/", ".env", "app.db", "mock_bank.db", "/store/", "_eval/")


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def plan() -> dict[str, Path]:
    """Space-relative path -> source file."""
    out: dict[str, Path] = {}
    for pkg in PACKAGES:
        for f in (REPO / pkg).rglob("*"):
            rel = f.relative_to(REPO).as_posix()
            if f.is_file() and not (SKIP_PARTS & set(f.parts)) and f.suffix not in (".pyc", ".db") \
                    and not rel.startswith(SKIP_PREFIXES):
                out[rel] = f
    for rel, src in SINGLE.items():
        out[src] = REPO / rel
    for f in DEPLOY.iterdir():
        if f.is_file():
            out[f.name] = f
    reg = json.loads((REPO / "models" / "registry.json").read_text(encoding="utf-8"))
    for m in reg["models"]:
        if m["status"] != "active":
            continue
        p = REPO / m["file_path"]
        if not p.is_file():
            sys.exit(f"active model file missing: {m['file_path']}")
        if _sha(p) != m["sha256"]:
            sys.exit(f"sha256 mismatch for {m['file_path']} - refusing to deploy it")
        out[m["file_path"]] = p
        if m["task"] == "signature_verifier":  # thresholds/config sit next to the checkpoint
            for extra in p.parent.glob("*.json"):
                out[extra.relative_to(REPO).as_posix()] = extra
    bad = [k for k in out if any(x in "/" + k for x in FORBIDDEN)]
    if bad:
        sys.exit(f"refusing to deploy forbidden paths: {bad}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--space-dir", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--prune", action="store_true", help="delete files under the managed folders that no longer exist here")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    dst = Path(a.space_dir).resolve()
    if not (dst / ".git").is_dir():
        sys.exit(f"{dst} is not a git checkout of the Space")
    files = plan()
    new = [k for k in files if not (dst / k).exists()]
    changed = [k for k in files if (dst / k).exists() and not filecmp.cmp(files[k], dst / k, shallow=False)]
    stale = sorted(f.relative_to(dst).as_posix() for pkg in PACKAGES if (dst / pkg).is_dir() for f in (dst / pkg).rglob("*")
                   if f.is_file() and not (SKIP_PARTS & set(f.parts)) and f.relative_to(dst).as_posix() not in files)
    print(f"{len(files)} files managed: {len(new)} new, {len(changed)} changed, {len(stale)} stale")
    for k in new:
        print("  + " + k)
    for k in changed:
        print("  ~ " + k)
    for k in stale:
        print("  - " + k + ("" if a.prune else "   (kept; use --prune to delete)"))
    if not a.apply:
        print("\ndry run - nothing copied. Re-run with --apply.")
        return
    for k in new + changed:
        (dst / k).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(files[k], dst / k)
    if a.prune:
        for k in stale:
            (dst / k).unlink()
    print(f"\ncopied {len(new) + len(changed)} files into {dst}.")
    print("Next (in the Space checkout): git status; git lfs track handles *.pt/*.npz; git add -A; git commit; git push")


if __name__ == "__main__":
    main()
