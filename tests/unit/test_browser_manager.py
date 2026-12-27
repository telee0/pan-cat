import asyncio
from pathlib import Path
import pytest

from backend.engine.browser_manager import BrowserManager
from backend.models.responses import StorageError
from backend.models.session import BrowserLaunchOptions


def test_missing_executable_path_raises_storage_error(tmp_path: Path) -> None:
    mgr = BrowserManager(max_sessions=1)
    missing = tmp_path / "Google Chrome"
    opts = BrowserLaunchOptions(executable_path=str(missing))

    with pytest.raises(StorageError) as exc:
        asyncio.run(mgr.open_lease(opts))
    assert exc.value.context["executable_path"] == str(missing)
    assert mgr.active_count == 0