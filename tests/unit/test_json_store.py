from pathlib import Path
import pytest

from backend.models.responses import ValidationError
from backend.storage.json_store import JsonStore


def test_atomic_write_and_read(tmp_path: Path) -> None:
    store = JsonStore(tmp_path)
    store.write_json_atomic("config/app.json", {"version": "0.1.0"})
    assert store.exists("config/app.json")
    assert store.read_json("config/app.json") == {"version": "0.1.0"}
    assert list((tmp_path / "config").glob("*.tmp")) == []


def test_rejects_path_traversal(tmp_path: Path) -> None:
    store = JsonStore(tmp_path)
    with pytest.raises(ValidationError):
        store.read_json("../outside.json")