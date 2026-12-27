"""Constants for the Family sharing relay integration."""

from __future__ import annotations

DOMAIN = "family_sharing_relay"

CONF_USER = "user"

# In `.storage`, so it survives a restart and is part of a backup.
STORAGE_PATH = ".storage/family_sharing_relay.db"

# Small enough for a Raspberry Pi with an SD card.
KEEP_DAYS = 30
MAX_PACKET_BYTES = 64 * 1024
MAX_BOX_BYTES = 10 * 1024 * 1024
# A family uses two, one of them for photos; two new ones when it takes a new
# code, and the old ones stay for up to KEEP_DAYS.
MAX_BOXES = 16
# Packets in one answer; the app asks again for the rest.
MAX_REPLY_BYTES = 1024 * 1024
# Puts: so many at once, and so many a minute after that.
PUTS_AT_ONCE = 120
PUTS_PER_MINUTE = 60
