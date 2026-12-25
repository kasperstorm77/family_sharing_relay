# Family sharing relay

An optional mailbox in Home Assistant for the *Family Sharing* app. The phones
of a family leave small encrypted packets here for each other, for when they
are not online at the same time.

- **Home Assistant can't read the packets.** The app encrypts them on the phone,
  with a key that is never sent here. An administrator can see how many there
  are, how large they are and when they came.
- **It is never needed.** The phones also exchange changes directly, and keep
  what they sent until the others have it.
- **It is small.** At most 10 MB for each family, for 30 days; the oldest go
  first. It has no entities or services, and reads nothing else in Home Assistant.

**The app is not released yet.** This page will say where to get it.

## Goes well with Intelligent Shopping List

[Intelligent Shopping List](https://github.com/kasperstorm77/intelligent_shopping_list)
is another integration that the app can use: with it, the family's phones and
your dashboards share the same shopping lists.

The app and the two integrations are separate and don't need each other. Each
works fully by itself, and you can add or remove any of them at any time.
Together, the app syncs its shopping lists with Home Assistant through
Intelligent Shopping List, and the rest between the phones through this relay.

## Installation

1. In Home Assistant, go to **Settings → Marketplace**, open the menu (⋮) and
   choose **Custom repositories**. Add
   `https://github.com/kasperstorm77/family_sharing_relay` as an integration.
2. Download **Family sharing relay** and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration**, choose **Family
   sharing relay**, and choose the user the app signs in with. A user of its own,
   without administrator rights, is best. No other user can use the relay.

Away from home, the phones need a Home Assistant they can reach from outside.

**To remove it**, delete the integration under **Devices & services**. This also
deletes everything that is stored. Copies may remain in older backups of Home
Assistant.

## Storage

One file, `.storage/family_sharing_relay.db`, which is part of Home Assistant's
backup. If it can't be read, the relay starts with an empty one, and the phones
send again what is missing. **Download diagnostics** gives only the number of
boxes, packets and bytes.

## For developers

WebSocket commands, all starting with `family_sharing_relay/`. `box` is 32 hex
characters (0–9, a–f), chosen by the app.

| Command | |
| --- | --- |
| `get` `{box, after?, limit?}` | `{store, first, last, packets: [{seq, packet_id, data}]}`: the packets with a `seq` greater than `after` (0). At most `limit` (100, up to 500) and about 1 MB; ask again from the last `seq` until it is `last`. |
| `put` `{box, packet_id, data}` | `{store, seq}`, once it is on the disk. `packet_id` has 1–64 characters, `data` is base64. A `packet_id` that is there already gives its `seq` and stores nothing. |
| `subscribe` `{box, after?}` | Events in the form of `get`: first what is there after `after` (one event at least, also if it is empty), then each packet as it comes. |
| `clear` `{box}` | Removes the box. |

- `store` changes when a box starts anew. It is `null` in the last event before
  the relay is turned off.
- Every packet from `first` on is still there. If `after + 1` is less than
  `first`, some have been forgotten.
- `seq` follows the clock (ms since 1970) and always grows, also after a backup
  is restored. A device sees that a packet it sent was lost that way by asking
  for it: `get` with `after: seq - 1, limit: 1`.
- A packet that was forgotten and is put again gets a new `seq`.
- Limits: 64 kB (65,536 bytes) in a packet before base64, 10 MB in a box, 4
  boxes, 120 packets at once and 60 a minute after that.
- Errors: `not_enabled`, `unauthorized`, `invalid_data`, `too_big`, `too_fast`,
  `too_many_boxes`, `storage_failed`, `invalid_format`. `unknown_command` means
  that the integration is not installed, or was not added yet.

Run the tests with `pip install -r requirements_test.txt` and `pytest`.
