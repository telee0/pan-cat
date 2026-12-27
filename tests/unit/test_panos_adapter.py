from types import SimpleNamespace
import pytest

from backend.adapters.panos.panos_adapter import PanosAdapter
from backend.adapters.panos.panos_login import PanosLogin
from backend.models.responses import ValidationError
from backend.models.session import NavigationRequest


def test_origin_check_and_route_resolution() -> None:
    assert PanosLogin.is_same_origin(
        "https://10.0.0.1:443/php/frameset.php",
        "https://10.0.0.1:443",
    ) is True
    assert PanosLogin.is_same_origin(
        "https://evil.example/phish",
        "https://10.0.0.1:443",
    ) is False

    session = SimpleNamespace(
        info=SimpleNamespace(base_url="https://10.0.0.1:443"),
        profile={
            "landing_path": "/php/frameset.php",
            "navigation_map": {"policies_security": "#/policies/security"},
        },
    )
    adapter = PanosAdapter()
    url = adapter.nav_helper.resolve_url(
        session,
        NavigationRequest(route_key="policies_security"),
    )
    assert url == "https://10.0.0.1:443/php/frameset.php#/policies/security"

    with pytest.raises(ValidationError):
        adapter.nav_helper.resolve_url(session, NavigationRequest(url_path="https://evil.example"))


@pytest.mark.parametrize(
    "credentials",
    [
        {"username": "", "secret": "pass"},
        {"username": "admin", "secret": ""},
    ],
)
def test_submit_credentials_requires_username_and_secret(credentials: dict[str, str]) -> None:
    import asyncio

    adapter = PanosAdapter()
    session = SimpleNamespace(
        info=SimpleNamespace(device_id="FW-001", base_url="https://10.0.0.1:443"),
        profile={"selectors": {}},
        lease=SimpleNamespace(page=SimpleNamespace()),
    )
    with pytest.raises(ValidationError):
        asyncio.run(adapter.login_helper.submit_credentials(session, credentials, timeout_ms=1000))