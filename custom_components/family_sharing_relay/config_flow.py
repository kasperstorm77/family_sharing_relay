"""Settings: which user may use the relay."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import CONF_USER, DOMAIN

TITLE = "Family sharing relay"


async def _schema(hass: HomeAssistant) -> vol.Schema:
    users = [
        SelectOptionDict(value=user.id, label=user.name or user.id)
        for user in await hass.auth.async_get_users()
        if user.is_active and not user.system_generated
    ]
    selector = SelectSelector(
        SelectSelectorConfig(options=users, mode=SelectSelectorMode.DROPDOWN, sort=True)
    )
    return vol.Schema({vol.Required(CONF_USER): selector})


class RelayConfigFlow(ConfigFlow, domain=DOMAIN):
    """Turn the relay on. The manifest allows only one entry."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title=TITLE, data={}, options=user_input)
        return self.async_show_form(
            step_id="user", data_schema=await _schema(self.hass)
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return RelayOptionsFlow()


class RelayOptionsFlow(OptionsFlowWithReload):
    """Choose another user."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                await _schema(self.hass), self.config_entry.options
            ),
        )
