"""WebSocket commands, for the one user that was chosen in the settings."""

from __future__ import annotations

import base64
import binascii
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN, MAX_PACKET_BYTES
from .relay import Relay, RelayError

_BOX = vol.Match(r"^[0-9a-f]{32}\Z")
_AFTER = vol.All(int, vol.Range(min=0))


def _get_relay(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> Relay | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    relay: Relay | None = entries[0].runtime_data if entries else None
    if relay is None:
        connection.send_error(msg["id"], "not_enabled", "The relay is not turned on")
    elif connection.user.id != relay.user_id:
        connection.send_error(
            msg["id"], websocket_api.ERR_UNAUTHORIZED, "The relay is for another user"
        )
    else:
        return relay
    return None


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/get",
        vol.Required("box"): _BOX,
        vol.Optional("after", default=0): _AFTER,
        vol.Optional("limit", default=100): vol.All(int, vol.Range(min=1, max=500)),
    }
)
@websocket_api.async_response
async def ws_get(hass, connection, msg):
    if not (relay := _get_relay(hass, connection, msg)):
        return
    try:
        answer = await relay.get(msg["box"], msg["after"], msg["limit"])
    except RelayError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    connection.send_result(msg["id"], answer)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/put",
        vol.Required("box"): _BOX,
        # Not "id": that is the number of the WebSocket message.
        vol.Required("packet_id"): vol.All(str, vol.Length(min=1, max=64)),
        vol.Required("data"): str,
    }
)
@websocket_api.async_response
async def ws_put(hass, connection, msg):
    if not (relay := _get_relay(hass, connection, msg)):
        return
    try:
        data = base64.b64decode(msg["data"], validate=True)
    except (binascii.Error, ValueError):
        connection.send_error(msg["id"], "invalid_data", "The data is not base64")
        return
    if not 0 < len(data) <= MAX_PACKET_BYTES:
        code = "too_big" if data else "invalid_data"
        connection.send_error(
            msg["id"], code, f"1 to {MAX_PACKET_BYTES} bytes in a packet"
        )
        return
    try:
        answer = await relay.put(msg["box"], msg["packet_id"], data)
    except RelayError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    connection.send_result(msg["id"], answer)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/subscribe",
        vol.Required("box"): _BOX,
        vol.Optional("after", default=0): _AFTER,
    }
)
@websocket_api.async_response
async def ws_subscribe(hass, connection, msg):
    if not (relay := _get_relay(hass, connection, msg)):
        return

    @callback
    def _send(event: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    @callback
    def _unsubscribe() -> None:
        relay.stop_listening(msg["box"], _send)

    connection.subscriptions[msg["id"]] = _unsubscribe
    try:
        # Before the answer, so that a box that can't be made is an error.
        await relay.get(msg["box"], msg["after"], 1)
        connection.send_result(msg["id"])
        await relay.listen(msg["box"], msg["after"], _send)
    except RelayError as err:
        connection.subscriptions.pop(msg["id"], None)
        connection.send_error(msg["id"], err.code, str(err))


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/clear", vol.Required("box"): _BOX}
)
@websocket_api.async_response
async def ws_clear(hass, connection, msg):
    if not (relay := _get_relay(hass, connection, msg)):
        return
    try:
        await relay.clear(msg["box"])
    except RelayError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    connection.send_result(msg["id"])


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    for command in (ws_get, ws_put, ws_subscribe, ws_clear):
        websocket_api.async_register_command(hass, command)
