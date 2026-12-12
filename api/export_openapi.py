"""Экспорт FastAPI OpenAPI в api/openapi.yaml из действительного исходного кода.

Запуск из корня репозитория: python api/export_openapi.py
Зависимости: backend/requirements.txt; PyYAML (поставляется uvicorn[standard]).
"""
import json
import os
from pathlib import Path

import yaml

os.environ.setdefault("JWT_SECRET", "documentation-only-not-for-production-1234567890")
from backend.app.main import app  # noqa: E402

destination = Path(__file__).with_name("openapi.yaml")
spec = app.openapi()
destination.write_text(
    yaml.safe_dump(json.loads(json.dumps(spec)), allow_unicode=True, sort_keys=False),
    encoding="utf-8",
)
print(f"OpenAPI paths: {len(spec['paths'])}; written to {destination}")
