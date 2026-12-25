"""Diagnostics: only how much there is, never packets, box names or the user."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import RelayConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: RelayConfigEntry
) -> dict[str, Any]:
    return await entry.runtime_data.totals()
