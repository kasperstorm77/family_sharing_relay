"""Family sharing relay: passes on encrypted packets between a family's devices.

The devices leave small encrypted packets here for each other, for when they
are not online at the same time. Home Assistant has no key for them. Nothing
else in Home Assistant is read or changed: no entities, no services, only four
WebSocket commands for the one user that is chosen in the settings.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from .const import CONF_USER, DOMAIN, STORAGE_PATH
from .relay import Relay
from .websocket import async_register_commands

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type RelayConfigEntry = ConfigEntry[Relay]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_register_commands(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: RelayConfigEntry) -> bool:
    relay = Relay(hass, entry.options[CONF_USER])
    try:
        await relay.open()
    except (OSError, sqlite3.Error) as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="open_failed",
            translation_placeholders={"path": STORAGE_PATH, "error": str(err)},
        ) from err
    entry.runtime_data = relay

    async def _forget_old(_now: datetime) -> None:
        await relay.forget_old()

    entry.async_on_unload(
        async_track_time_interval(hass, _forget_old, timedelta(days=1))
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RelayConfigEntry) -> bool:
    await entry.runtime_data.close()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: RelayConfigEntry) -> None:
    await Relay(hass, "").delete()
