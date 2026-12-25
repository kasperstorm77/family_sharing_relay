"""The mailbox: small encrypted packets, kept for a while.

It is not a source. Packets are forgotten by age and size, and the devices
keep what they sent. So a database that can't be read is replaced by an empty
one.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import sqlite3
import time
import uuid
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .const import (
    KEEP_DAYS,
    MAX_BOX_BYTES,
    MAX_BOXES,
    MAX_REPLY_BYTES,
    PUTS_AT_ONCE,
    PUTS_PER_MINUTE,
    STORAGE_PATH,
)

_LOGGER = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS boxes (
    box TEXT PRIMARY KEY,
    store TEXT NOT NULL,     -- new whenever the box starts anew
    first INTEGER NOT NULL,  -- every packet from this number on is still there
    last INTEGER NOT NULL,
    bytes INTEGER NOT NULL,
    used INTEGER NOT NULL    -- ms since 1970
);
CREATE TABLE IF NOT EXISTS packets (
    box TEXT NOT NULL,
    seq INTEGER NOT NULL,
    id TEXT NOT NULL,
    data BLOB NOT NULL,
    PRIMARY KEY (box, seq),
    UNIQUE (box, id)
);
"""


class RelayError(Exception):
    """`code` is sent to the app.

    Codes: too_many_boxes, too_fast, not_enabled, storage_failed.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class RelayStore:
    """The database. Its methods block, so they run in the executor."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._db: sqlite3.Connection | None = None

    def open(self) -> None:
        try:
            self._connect()
        except sqlite3.OperationalError:
            self.close()
            raise  # e.g. no room on the disk; what is stored may be fine
        except sqlite3.DatabaseError as err:
            _LOGGER.warning("Starting with an empty database: %s", err)
            self.close()
            self.delete()
            self._connect()

    def _connect(self) -> None:
        self._db = sqlite3.connect(self._path, check_same_thread=False)
        # Only written to disk is stored; what is deleted is overwritten.
        self._db.execute("PRAGMA synchronous = FULL")
        self._db.execute("PRAGMA secure_delete = ON")
        self._db.executescript(_SCHEMA)
        self.forget_old()

    def close(self) -> None:
        if self._db:
            self._db.close()
        self._db = None

    def delete(self) -> None:
        for suffix in ("", "-journal"):
            Path(f"{self._path}{suffix}").unlink(missing_ok=True)

    def _box(self, box: str) -> tuple[str, int, int, int]:
        """`(store, first, last, bytes)` of a box, which is made if needed."""
        query = "SELECT store, first, last, bytes FROM boxes WHERE box = ?"
        if row := self._db.execute(query, (box,)).fetchone():
            return row
        (count,) = self._db.execute("SELECT COUNT(*) FROM boxes").fetchone()
        if count >= MAX_BOXES:
            raise RelayError("too_many_boxes", "Clear a box that is no longer used")
        self._db.execute(
            "INSERT INTO boxes VALUES (?, ?, 0, 0, 0, ?)",
            (box, uuid.uuid4().hex, _now()),
        )
        return self._db.execute(query, (box,)).fetchone()

    def head(self, box: str) -> dict[str, Any]:
        with self._db:
            store, first, last, _ = self._box(box)
        return {"store": store, "first": first, "last": last}

    def get(self, box: str, after: int, limit: int) -> dict[str, Any]:
        """The packets after a number, as many as fit in one answer."""
        head = self.head(box)
        packets: list[dict[str, Any]] = []
        size = 0
        with closing(
            self._db.execute(
                "SELECT seq, id, data FROM packets WHERE box = ? AND seq > ?"
                " ORDER BY seq LIMIT ?",
                (box, after, limit),
            )
        ) as rows:
            for seq, packet_id, data in rows:
                size += len(data)
                if packets and size > MAX_REPLY_BYTES:
                    break
                packets.append(_packet(seq, packet_id, data))
        return {**head, "packets": packets}

    def put(self, box: str, packet_id: str, data: bytes) -> tuple[int, bool]:
        """`(number, is it new)`, once it is on the disk."""
        with self._db:
            _, _, last, size = self._box(box)
            if row := self._db.execute(
                "SELECT seq FROM packets WHERE box = ? AND id = ?", (box, packet_id)
            ).fetchone():
                return row[0], False
            now = _now()
            # The clock, so that a restored backup does not reuse numbers.
            seq = max(last + 1, now)
            self._db.execute(
                "INSERT INTO packets VALUES (?, ?, ?, ?)", (box, seq, packet_id, data)
            )
            self._db.execute(
                "UPDATE boxes SET last = ?, bytes = bytes + ?, used = ? WHERE box = ?",
                (seq, len(data), now, box),
            )
            over = size + len(data) - MAX_BOX_BYTES
            if over > 0:
                self._forget_oldest(box, over)
        return seq, True

    def _forget_oldest(self, box: str, over: int) -> None:
        through = 0
        with closing(
            self._db.execute(
                "SELECT seq, LENGTH(data) FROM packets WHERE box = ? ORDER BY seq",
                (box,),
            )
        ) as rows:
            for seq, size in rows:
                through, over = seq, over - size
                if over <= 0:
                    break
        self._forget_through(box, through)

    def _forget_through(self, box: str, seq: int) -> None:
        (size,) = self._db.execute(
            "SELECT SUM(LENGTH(data)) FROM packets WHERE box = ? AND seq <= ?",
            (box, seq),
        ).fetchone()
        if size is None:
            return
        self._db.execute("DELETE FROM packets WHERE box = ? AND seq <= ?", (box, seq))
        self._db.execute(
            "UPDATE boxes SET first = ?, bytes = bytes - ? WHERE box = ?",
            (seq + 1, size, box),
        )

    def forget_old(self) -> None:
        """What is too old, and boxes nobody has put anything in since."""
        old = _now() - KEEP_DAYS * 24 * 60 * 60 * 1000
        with self._db:
            for (box,) in self._db.execute("SELECT box FROM boxes").fetchall():
                (seq,) = self._db.execute(
                    "SELECT MAX(seq) FROM packets WHERE box = ? AND seq < ?", (box, old)
                ).fetchone()
                if seq is not None:
                    self._forget_through(box, seq)
            self._db.execute(
                "DELETE FROM boxes WHERE used < ?"
                " AND NOT EXISTS (SELECT 1 FROM packets WHERE packets.box = boxes.box)",
                (old,),
            )

    def clear(self, box: str) -> None:
        with self._db:
            self._db.execute("DELETE FROM packets WHERE box = ?", (box,))
            self._db.execute("DELETE FROM boxes WHERE box = ?", (box,))

    def totals(self) -> dict[str, int]:
        boxes, size = self._db.execute(
            "SELECT COUNT(*), COALESCE(SUM(bytes), 0) FROM boxes"
        ).fetchone()
        (packets,) = self._db.execute("SELECT COUNT(*) FROM packets").fetchone()
        return {"boxes": boxes, "packets": packets, "bytes": size}


def _now() -> int:
    return int(time.time() * 1000)


def _packet(seq: int, packet_id: str, data: bytes) -> dict[str, Any]:
    return {"seq": seq, "packet_id": packet_id, "data": base64.b64encode(data).decode()}


class Relay:
    """One database, one call at a time, and who listens to which box."""

    def __init__(self, hass: HomeAssistant, user_id: str) -> None:
        self.user_id = user_id
        self._hass = hass
        self._store = RelayStore(Path(hass.config.path(STORAGE_PATH)))
        self._lock = asyncio.Lock()
        self._closed = False
        self._listeners: dict[str, list[Callable[[dict[str, Any]], None]]] = {}
        # Puts that may come at once; refills with time.
        self._allowed = float(PUTS_AT_ONCE)
        self._allowed_at = time.monotonic()

    async def delete(self) -> None:
        """Forget everything; used when the integration is removed."""
        await self._hass.async_add_executor_job(self._store.delete)

    async def _run(self, func: Callable, *args: Any) -> Any:
        if self._closed:
            raise RelayError("not_enabled", "The relay was turned off")
        try:
            return await self._hass.async_add_executor_job(func, *args)
        except sqlite3.Error as err:
            _LOGGER.error("The database failed: %s", err)
            raise RelayError("storage_failed", "Nothing was stored") from err

    async def open(self) -> None:
        await self._hass.async_add_executor_job(self._store.open)

    async def close(self) -> None:
        async with self._lock:
            await self._run(self._store.close)
            self._closed = True
        for box in list(self._listeners):
            self._tell(box, {"store": None, "first": 0, "last": 0, "packets": []})
        self._listeners.clear()

    async def get(self, box: str, after: int, limit: int) -> dict[str, Any]:
        async with self._lock:
            return await self._run(self._store.get, box, after, limit)

    async def put(self, box: str, packet_id: str, data: bytes) -> dict[str, Any]:
        self._count_put()
        async with self._lock:
            seq, new = await self._run(self._store.put, box, packet_id, data)
            head = await self._run(self._store.head, box)
            if new:
                self._tell(box, {**head, "packets": [_packet(seq, packet_id, data)]})
        return {"store": head["store"], "seq": seq}

    async def clear(self, box: str) -> None:
        async with self._lock:
            await self._run(self._store.clear, box)
            if self._listeners.get(box):
                head = await self._run(self._store.head, box)
                self._tell(box, {**head, "packets": []})

    async def forget_old(self) -> None:
        async with self._lock:
            await self._run(self._store.forget_old)

    async def totals(self) -> dict[str, int]:
        async with self._lock:
            return await self._run(self._store.totals)

    async def listen(
        self, box: str, after: int, send: Callable[[dict[str, Any]], None]
    ) -> None:
        """Send what is there after a number, and then whatever comes."""
        listeners = self._listeners.setdefault(box, [])
        listeners.append(send)
        try:
            async with self._lock:  # nothing new can come in between
                while send in listeners:
                    answer = await self._run(self._store.get, box, after, 500)
                    if send in listeners:
                        send(answer)
                    if not answer["packets"]:
                        break
                    after = answer["packets"][-1]["seq"]
                    if after >= answer["last"]:
                        break
        except BaseException:
            self.stop_listening(box, send)
            raise

    @callback
    def stop_listening(self, box: str, send: Callable[[dict[str, Any]], None]) -> None:
        listeners = self._listeners.get(box, [])
        if send in listeners:
            listeners.remove(send)

    @callback
    def _tell(self, box: str, event: dict[str, Any]) -> None:
        for send in list(self._listeners.get(box, [])):
            send(event)

    @callback
    def _count_put(self) -> None:
        now = time.monotonic()
        gained = (now - self._allowed_at) * PUTS_PER_MINUTE / 60
        self._allowed = min(PUTS_AT_ONCE, self._allowed + gained)
        self._allowed_at = now
        if self._allowed < 1:
            raise RelayError("too_fast", "Too many packets, try again in a while")
        self._allowed -= 1
