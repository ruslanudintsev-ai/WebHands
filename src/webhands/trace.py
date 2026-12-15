"""JSONL audit trace and redaction helpers."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .policy import SecretStore, truncate


class TraceWriter:
    """Append-only JSONL trace. Never log raw page text or secret values."""

    def __init__(self, path: str | Path, secrets: SecretStore | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.secrets = secrets or SecretStore()
        self._fh = self.path.open("a", encoding="utf-8")

    def clean(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.secrets.redact(value)
        if isinstance(value, dict):
            return {str(k): self.clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.clean(v) for v in value]
        return value

    def event(self, kind: str, **data: Any) -> dict[str, Any]:
        record: dict[str, Any] = {"ts": round(time.time(), 3), "kind": kind}
        for key, value in data.items():
            if isinstance(value, str) and len(value) > 500:
                value = truncate(value, 500)
            record[key] = self.clean(value)
        self._fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._fh.flush()
        return record

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass

    def __enter__(self) -> "TraceWriter":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()
