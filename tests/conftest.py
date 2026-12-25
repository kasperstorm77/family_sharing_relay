"""Fixtures: a writable config folder, the relay for the test user, a client."""

from pathlib import Path

import pytest
from pytest_homeassistant.common import MockConfigEntry

DOMAIN = "family_sharing_relay"


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    return hass_tmp_config_dir


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    """Let Home Assistant load the integration."""


@pytest.fixture
async def entry(hass, hass_admin_user):
    entry = MockConfigEntry(domain=DOMAIN, options={"user": hass_admin_user.id})
    entry.add_to_hass(hass)
    Path(hass.config.path(".storage")).mkdir(exist_ok=True)
    assert await hass.config_entries.async_setup(entry.entry_id)
    return entry


@pytest.fixture
async def client(hass, entry, hass_ws_client, hass_access_token):
    return await hass_ws_client(hass, hass_access_token)


@pytest.fixture
def ws(client):
    """Send a command; returns the answer, skipping events."""

    async def _send(command, **data):
        await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **data})
        while (answer := await client.receive_json())["type"] != "result":
            pass
        return answer

    return _send
