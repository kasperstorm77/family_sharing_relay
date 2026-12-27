"""The relay as the app sees it, and what it leaves on the disk."""

import base64
import json
import re
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import async_fire_time_changed
from pytest_homeassistant.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

from custom_components.family_sharing_relay import relay as relay_module
from custom_components.family_sharing_relay.const import DOMAIN, STORAGE_PATH

A, B = "a" * 32, "b" * 32
DAY = 24 * 60 * 60 * 1000
ROOT = Path(__file__).parent.parent / "custom_components" / DOMAIN


def packet(n: int = 0, size: int = 8) -> dict:
    data = base64.b64encode(bytes([n % 256]) * size).decode()
    return {"packet_id": f"p{n}", "data": data}


def ids(answer) -> list[str]:
    return [p["packet_id"] for p in answer["packets"]]


@pytest.fixture
def clock(monkeypatch):
    now = {"ms": 1_800_000_000_000}
    monkeypatch.setattr(relay_module, "_now", lambda: now["ms"])
    return now


async def test_put_and_get(ws) -> None:
    empty = (await ws("get", box=A))["result"]
    assert empty["packets"] == [] and empty["first"] == empty["last"] == 0
    seqs = []
    for n in range(3):
        res = (await ws("put", box=A, **packet(n)))["result"]
        assert res["store"] == empty["store"]
        seqs.append(res["seq"])
    assert seqs == sorted(set(seqs))
    # The same again: the same number, and stored once, whatever is in it.
    again = {**packet(0), "data": packet(9)["data"]}
    assert (await ws("put", box=A, **again))["result"]["seq"] == seqs[0]

    got = (await ws("get", box=A))["result"]
    assert got == {**empty, "last": seqs[2], "packets": got["packets"]}
    assert got["packets"][0] == {"seq": seqs[0], **packet(0)}
    assert ids(got) == ["p0", "p1", "p2"]
    assert ids((await ws("get", box=A, after=seqs[0], limit=1))["result"]) == ["p1"]
    # Another box knows nothing of it.
    other = (await ws("get", box=B))["result"]
    assert other["packets"] == [] and other["store"] != empty["store"]


@pytest.mark.parametrize(
    ("data", "code"),
    [
        ({"data": "no base64!"}, "invalid_data"),
        ({"data": ""}, "invalid_data"),
        (packet(1, 64 * 1024 + 1), "too_big"),
        ({"packet_id": ""}, "invalid_format"),
        ({"packet_id": "x" * 65}, "invalid_format"),
        ({"box": "A" * 32}, "invalid_format"),
        ({"box": A + "\n"}, "invalid_format"),
        ({"box": "../" + "a" * 29}, "invalid_format"),
    ],
)
async def test_what_is_refused(ws, data, code) -> None:
    res = await ws("put", **{"box": A, **packet(), **data})
    assert res["error"]["code"] == code
    assert (await ws("get", box=A))["result"]["packets"] == []


async def test_the_biggest_packet(ws) -> None:
    big = packet(1, 64 * 1024)
    assert (await ws("put", box=A, **big))["success"]
    assert (await ws("get", box=A))["result"]["packets"][0]["data"] == big["data"]


async def test_large_answers_come_in_parts(ws) -> None:
    for n in range(20):
        await ws("put", box=A, **packet(n, 64 * 1024))
    seen, after = [], 0
    while True:
        part = (await ws("get", box=A, after=after, limit=500))["result"]
        seen += ids(part)
        after = part["packets"][-1]["seq"]
        if after == part["last"]:
            break
        assert len(part["packets"]) < 20
    assert seen == [f"p{n}" for n in range(20)]


async def test_subscribe(hass, entry, client, hass_ws_client, hass_access_token) -> None:
    other = await hass_ws_client(hass, hass_access_token)

    async def put(n, size=8):
        await other.send_json_auto_id({"type": f"{DOMAIN}/put", "box": A, **packet(n, size)})
        return (await other.receive_json())["result"]["seq"]

    first = await put(0)
    for n in range(1, 21):
        await put(n, 64 * 1024)
    await client.send_json_auto_id({"type": f"{DOMAIN}/subscribe", "box": A, "after": first})
    answer = await client.receive_json()
    assert answer["success"]
    seen = []
    while len(seen) < 20:
        seen += ids((await client.receive_json())["event"])
    assert seen == [f"p{n}" for n in range(1, 21)]
    # As it comes, once.
    seq = await put(21)
    event = (await client.receive_json())["event"]
    assert event["packets"] == [{"seq": seq, **packet(21)}]
    assert event["last"] == seq
    await put(21)
    # Cleared: a new store, so that every device starts anew.
    await other.send_json_auto_id({"type": f"{DOMAIN}/clear", "box": A})
    await other.receive_json()
    cleared = (await client.receive_json())["event"]
    assert cleared["store"] not in (None, event["store"])
    assert (cleared["last"], cleared["packets"]) == (0, [])
    # No longer listening.
    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": answer["id"]})
    assert (await client.receive_json())["success"]
    await put(22)
    assert not any(entry.runtime_data._listeners.values())


async def test_turned_off_while_listening(hass, entry, client, ws) -> None:
    await client.send_json_auto_id({"type": f"{DOMAIN}/subscribe", "box": A})
    await client.receive_json()
    await client.receive_json()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert (await client.receive_json())["event"]["store"] is None
    for command, data in (("get", {}), ("put", packet()), ("subscribe", {}), ("clear", {})):
        assert (await ws(command, box=A, **data))["error"]["code"] == "not_enabled"


async def test_only_for_the_chosen_user(
    hass, entry, ws, hass_ws_client, hass_read_only_access_token
) -> None:
    await ws("put", box=A, **packet())
    stranger = await hass_ws_client(hass, hass_read_only_access_token)
    for command, data in (("get", {}), ("put", packet(1)), ("subscribe", {}), ("clear", {})):
        await stranger.send_json_auto_id({"type": f"{DOMAIN}/{command}", "box": A, **data})
        assert (await stranger.receive_json())["error"]["code"] == "unauthorized"
    assert ids((await ws("get", box=A))["result"]) == ["p0"]


async def test_no_administrator_is_needed(
    hass, entry, hass_ws_client, hass_read_only_user, hass_read_only_access_token
) -> None:
    form = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        form["flow_id"], {"user": hass_read_only_user.id}
    )
    await hass.async_block_till_done()
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id({"type": f"{DOMAIN}/put", "box": A, **packet()})
    assert (await client.receive_json())["success"]


async def test_survives_a_restart(hass, entry, ws) -> None:
    before = (await ws("put", box=A, **packet()))["result"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    after = (await ws("get", box=A))["result"]
    assert after["store"] == before["store"] and after["last"] == before["seq"]
    assert (await ws("put", box=A, **packet()))["result"] == before


async def test_a_restored_backup_does_not_reuse_numbers(hass, entry, ws, clock) -> None:
    path = Path(hass.config.path(STORAGE_PATH))
    await ws("put", box=A, **packet(1))
    backup = await hass.async_add_executor_job(path.read_bytes)
    clock["ms"] += 1000
    lost = (await ws("put", box=A, **packet(2)))["result"]["seq"]
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_add_executor_job(path.write_bytes, backup)
    await hass.config_entries.async_setup(entry.entry_id)
    clock["ms"] += 1000
    assert (await ws("put", box=A, **packet(3)))["result"]["seq"] > lost
    # How a device finds out that what it sent is gone.
    assert ids((await ws("get", box=A, after=lost - 1, limit=1))["result"]) == ["p3"]


async def test_a_clock_that_was_put_back(ws, clock) -> None:
    first = (await ws("put", box=A, **packet(1)))["result"]["seq"]
    clock["ms"] -= 5000
    assert (await ws("put", box=A, **packet(2)))["result"]["seq"] == first + 1


async def test_old_packets_are_forgotten(hass, entry, ws, clock) -> None:
    old = (await ws("put", box=A, **packet(1)))["result"]
    clock["ms"] += 20 * DAY
    await ws("put", box=A, **packet(2))
    clock["ms"] += 11 * DAY
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(days=1, minutes=1))
    await hass.async_block_till_done(wait_background_tasks=True)
    got = (await ws("get", box=A))["result"]
    assert ids(got) == ["p2"]
    assert got["store"] == old["store"]
    # A device that was at the forgotten packet has missed nothing.
    assert got["first"] == old["seq"] + 1
    # Nobody uses it any more: the box itself goes, and makes room.
    clock["ms"] += 31 * DAY
    await entry.runtime_data.forget_old()
    assert await entry.runtime_data.totals() == {"boxes": 0, "packets": 0, "bytes": 0}


async def test_the_oldest_go_when_it_is_full(entry, ws, monkeypatch) -> None:
    monkeypatch.setattr(relay_module, "MAX_BOX_BYTES", 100)
    seqs = [(await ws("put", box=A, **packet(n, 40)))["result"]["seq"] for n in range(4)]
    got = (await ws("get", box=A))["result"]
    assert ids(got) == ["p2", "p3"]
    assert got["first"] == seqs[1] + 1
    assert (await entry.runtime_data.totals())["bytes"] == 80


async def test_limits_on_boxes_and_speed(ws, monkeypatch) -> None:
    for n in range(16):
        assert (await ws("get", box=f"{n:032x}"))["success"]
    for command in ("get", "subscribe"):
        assert (await ws(command, box=A))["error"]["code"] == "too_many_boxes"
    assert (await ws("clear", box="0" * 32))["success"]
    assert (await ws("get", box=A))["success"]

    codes = [(await ws("put", box=A, **packet(n))).get("error", {}).get("code") for n in range(125)]
    assert codes[:120] == [None] * 120
    assert codes[-1] == "too_fast"


async def test_a_damaged_database_is_replaced(hass, entry, ws) -> None:
    path = Path(hass.config.path(STORAGE_PATH))
    store = (await ws("put", box=A, **packet()))["result"]["store"]
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_add_executor_job(path.write_bytes, b"not a database" * 500)
    assert await hass.config_entries.async_setup(entry.entry_id)
    got = (await ws("get", box=A))["result"]
    assert got["packets"] == [] and got["store"] != store


async def test_no_room_on_the_disk(hass, entry, ws, monkeypatch) -> None:
    def full(*_):
        raise sqlite3.OperationalError("database or disk is full")

    await ws("put", box=A, **packet(1))
    monkeypatch.setattr(entry.runtime_data._store, "put", full)
    assert (await ws("put", box=A, **packet(2)))["error"]["code"] == "storage_failed"
    monkeypatch.undo()
    assert ids((await ws("get", box=A))["result"]) == ["p1"]
    # At start: tried again later, and nothing is thrown away.
    await hass.config_entries.async_unload(entry.entry_id)
    monkeypatch.setattr(relay_module.RelayStore, "_connect", full)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert Path(hass.config.path(STORAGE_PATH)).exists()


async def test_nothing_is_left_when_it_is_removed(hass, entry, ws) -> None:
    path = Path(hass.config.path(STORAGE_PATH))
    await ws("put", box=A, **{**packet(), "data": base64.b64encode(b"SECRET" * 99).decode()})
    assert b"SECRET" in path.read_bytes()
    await ws("clear", box=A)
    assert b"SECRET" not in path.read_bytes()  # overwritten, not only unlisted
    await hass.config_entries.async_remove(entry.entry_id)
    assert not path.exists()


async def test_config_flow(hass, hass_admin_user) -> None:
    Path(hass.config.path(".storage")).mkdir(exist_ok=True)
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"user": hass_admin_user.id}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["reason"] == "single_instance_allowed"


async def test_diagnostics_give_nothing_away(hass, hass_client, entry, ws) -> None:
    await ws("put", box=A, **packet())
    data = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert data == {"boxes": 1, "packets": 1, "bytes": 8}


def test_translations_match() -> None:
    def keys(value, prefix=""):
        if not isinstance(value, dict):
            return {prefix: sorted(re.findall(r"{\w+}", value))}
        return {k: v for n, x in value.items() for k, v in keys(x, f"{prefix}.{n}").items()}

    texts = [json.loads((ROOT / f"translations/{lang}.json").read_text()) for lang in ("en", "da")]
    assert keys(texts[0]) == keys(texts[1])
