"""Model registry tests: registration, activation/retirement, sha256 verification failure paths."""

from __future__ import annotations

from pathlib import Path

import pytest

from cv_core.field_detector import FieldDetector
from cv_core.model_registry import ModelIntegrityError, ModelRegistry, sha256_file


def _model(tmp: Path, name: str, payload: bytes) -> Path:
    p = tmp / "models" / "detector" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(payload)
    return p


def test_register_activate_retire(tmp_path: Path) -> None:
    reg = ModelRegistry(tmp_path / "models" / "registry.json")
    a = reg.register(task="field_detector", version="r1", file_path=_model(tmp_path, "a.pt", b"AAA"),
                     training_data_version="synth-1.0.0", params={"imgsz": 1024})
    assert a.sha256 == sha256_file(tmp_path / "models/detector/a.pt")
    assert a.status == "candidate" and a.file_path == "models/detector/a.pt"  # stored relative to repo root
    assert reg.get_active("field_detector") is None
    reg.set_status(a.id, "active")
    b = reg.register(task="field_detector", version="r2", file_path=_model(tmp_path, "b.pt", b"BBB"))
    reg.set_status(b.id, "active")
    assert reg.get(a.id).status == "retired"
    assert reg.get_active("field_detector").id == b.id  # type: ignore[union-attr]
    assert reg.verified_path(reg.get(b.id)) == (tmp_path / "models/detector/b.pt").resolve()
    with pytest.raises(ValueError):
        reg.register(task="field_detector", version="r2", file_path=tmp_path / "models/detector/b.pt")
    # persisted to JSON and reloadable
    assert ModelRegistry(tmp_path / "models" / "registry.json").get(b.id).params == {}


def test_sha256_mismatch_and_missing_file(tmp_path: Path) -> None:
    reg = ModelRegistry(tmp_path / "models" / "registry.json")
    path = _model(tmp_path, "m.pt", b"original weights")
    e = reg.register(task="field_detector", version="r1", file_path=path)
    path.write_bytes(b"tampered weights")
    with pytest.raises(ModelIntegrityError, match="sha256 mismatch"):
        reg.verified_path(e)
    with pytest.raises(ModelIntegrityError):
        reg.set_status(e.id, "active")  # never activate an unverifiable model
    assert reg.get(e.id).status == "candidate"
    path.unlink()
    with pytest.raises(ModelIntegrityError, match="missing"):
        reg.verified_path(e)


def test_detector_load_refuses_tampered_active_model(tmp_path: Path) -> None:
    reg = ModelRegistry(tmp_path / "models" / "registry.json")
    path = _model(tmp_path, "m.pt", b"weights")
    e = reg.register(task="field_detector", version="r1", file_path=path)
    reg.set_status(e.id, "active")
    path.write_bytes(b"swapped")
    with pytest.raises(ModelIntegrityError):
        FieldDetector.from_registry(reg)


def test_no_active_model(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        FieldDetector.from_registry(ModelRegistry(tmp_path / "models" / "registry.json"))
