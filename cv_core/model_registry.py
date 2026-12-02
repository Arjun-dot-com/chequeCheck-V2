"""Tiny model registry (JSON backend) with sha256 verification on load.

    reg = ModelRegistry("models/registry.json")
    entry = reg.register(task="field_detector", version="...", file_path=..., training_data_version=...)
    reg.set_status(entry.id, "active")          # retires the previous active model of that task
    path = reg.verified_path(reg.get_active("field_detector"))   # raises ModelIntegrityError on mismatch

The backend is behind ``RegistryBackend`` so it can be swapped for SQLite later.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field

ModelStatus = Literal["candidate", "active", "retired"]
REGISTRY_SCHEMA_VERSION = "registry-1.1.0"  # 1.1.0: optional model-card fields (Phase 6)


class ModelIntegrityError(RuntimeError):
    """The model file on disk does not match the sha256 recorded in the registry."""


class ModelEntry(BaseModel):
    id: str
    task: str
    version: str
    file_path: str  # relative to the registry file's directory's parent (repo root) or absolute
    sha256: str
    training_data_version: str | None = None
    eval_report_path: str | None = None
    status: ModelStatus = "candidate"
    created_at: str = Field(default_factory=lambda: dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
    metrics: dict[str, float] = Field(default_factory=dict)
    params: dict[str, object] = Field(default_factory=dict)  # e.g. {"imgsz": 1024, "classes": [...]}
    notes: str | None = None
    # --- Phase 6 model card fields (optional so registry-1.0.0 entries still load) ---
    name: str | None = None  # human-readable model name
    architecture: str | None = None  # e.g. "YOLOv8s (ultralytics 8.4), 9 classes"
    training_datasets: list[dict[str, object]] = Field(default_factory=list)  # [{dataset, version, split, n}]
    dataset_version: str | None = None  # one id for the exact training data (e.g. manifest hash)
    training_config: dict[str, object] = Field(default_factory=dict)  # hyper-parameters, seed, base model
    hardware: dict[str, object] = Field(default_factory=dict)  # see hardware_info()
    known_limitations: list[str] = Field(default_factory=list)


class RegistryDoc(BaseModel):
    schema_version: str = REGISTRY_SCHEMA_VERSION
    models: list[ModelEntry] = Field(default_factory=list)


class RegistryBackend(Protocol):
    def load(self) -> RegistryDoc: ...
    def save(self, doc: RegistryDoc) -> None: ...


class JsonBackend:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> RegistryDoc:
        if not self.path.is_file():
            return RegistryDoc()
        return RegistryDoc.model_validate_json(self.path.read_text(encoding="utf-8"))

    def save(self, doc: RegistryDoc) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")  # atomic replace
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(doc.model_dump_json(indent=1))
        os.replace(tmp, self.path)


def hardware_info() -> dict[str, object]:
    """What the CURRENT machine is (call it in the training process, not later)."""
    import platform

    info: dict[str, object] = {"os": platform.platform(), "cpu": platform.processor() or platform.machine(),
                               "python": platform.python_version()}
    try:
        import psutil

        info["ram_gb"] = round(psutil.virtual_memory().total / 2**30, 1)
    except ImportError:  # pragma: no cover
        pass
    try:
        import torch

        info["torch"] = torch.__version__
        if torch.cuda.is_available():
            p = torch.cuda.get_device_properties(0)
            info.update(gpu=p.name, gpu_mem_gb=round(p.total_memory / 2**30, 1), cuda=torch.version.cuda)
        else:
            info["gpu"] = None
    except ImportError:  # pragma: no cover
        pass
    return info


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class ModelRegistry:
    def __init__(self, path: str | Path = "models/registry.json", backend: RegistryBackend | None = None) -> None:
        self.path = Path(path)
        self.root = self.path.resolve().parent.parent  # registry lives at <root>/models/registry.json
        self.backend = backend or JsonBackend(self.path)

    # ---------------------------------------------------------------- paths
    def _abs(self, file_path: str) -> Path:
        p = Path(file_path)
        return p if p.is_absolute() else self.root / p

    def _rel(self, file_path: str | Path) -> str:
        p = Path(file_path).resolve()
        try:
            return p.relative_to(self.root).as_posix()
        except ValueError:
            return str(p)

    # ---------------------------------------------------------------- API
    def list(self, task: str | None = None) -> list[ModelEntry]:
        return [m for m in self.backend.load().models if task is None or m.task == task]

    def get(self, model_id: str) -> ModelEntry:
        for m in self.backend.load().models:
            if m.id == model_id:
                return m
        raise KeyError(f"model {model_id!r} not in registry {self.path}")

    def get_active(self, task: str) -> ModelEntry | None:
        active = [m for m in self.list(task) if m.status == "active"]
        return active[-1] if active else None

    def register(self, *, task: str, version: str, file_path: str | Path, training_data_version: str | None = None,
                 eval_report_path: str | None = None, metrics: dict[str, float] | None = None,
                 params: dict[str, object] | None = None, notes: str | None = None,
                 model_id: str | None = None, **card: object) -> ModelEntry:
        """``card``: the optional model-card fields (name, architecture, training_datasets, dataset_version,
        training_config, hardware, known_limitations)."""
        doc = self.backend.load()
        mid = model_id or f"{task}:{version}"
        if any(m.id == mid for m in doc.models):
            raise ValueError(f"model id {mid!r} already registered")
        unknown = set(card) - set(ModelEntry.model_fields)
        if unknown:
            raise TypeError(f"unknown model-card fields: {sorted(unknown)}")
        entry = ModelEntry(id=mid, task=task, version=version, file_path=self._rel(file_path),
                           sha256=sha256_file(file_path), training_data_version=training_data_version,
                           eval_report_path=eval_report_path, metrics=metrics or {}, params=params or {},
                           notes=notes, **card)
        doc.models.append(entry)
        self.backend.save(doc)
        return entry

    def update(self, model_id: str, **changes: object) -> ModelEntry:
        doc = self.backend.load()
        for i, m in enumerate(doc.models):
            if m.id == model_id:
                doc.models[i] = ModelEntry.model_validate({**m.model_dump(), **changes})
                self.backend.save(doc)
                return doc.models[i]
        raise KeyError(model_id)

    def set_status(self, model_id: str, status: ModelStatus) -> ModelEntry:
        """Set status; activating a model retires the previously active model of the same task."""
        doc = self.backend.load()
        target = next((m for m in doc.models if m.id == model_id), None)
        if target is None:
            raise KeyError(model_id)
        if status == "active":
            self.verified_path(target)  # never activate a model whose file does not verify
            for m in doc.models:
                if m.task == target.task and m.status == "active" and m.id != model_id:
                    m.status = "retired"
        target.status = status
        self.backend.save(doc)
        return target

    def verified_path(self, entry: ModelEntry) -> Path:
        """Absolute path to the model file after checking its sha256; raises on any mismatch."""
        path = self._abs(entry.file_path)
        if not path.is_file():
            raise ModelIntegrityError(f"{entry.id}: model file missing: {path}")
        actual = sha256_file(path)
        if actual != entry.sha256:
            raise ModelIntegrityError(f"{entry.id}: sha256 mismatch for {path} (registry {entry.sha256[:12]}…, file {actual[:12]}…)")
        return path

    def dump(self) -> dict:
        return json.loads(self.backend.load().model_dump_json())
