import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from app.semantic.model import load_domain_models  # noqa: E402


@pytest.fixture(scope="session")
def models():
    return load_domain_models(ROOT / "domains")
