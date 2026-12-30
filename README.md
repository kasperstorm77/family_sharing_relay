# Family sharing relay

An optional mailbox in Home Assistant for the *Family Sharing* app. The phones
of a family leave small encrypted packets here for each other, for when they
are not online at the same time.

<a href="https://buymeacoffee.com/kstorm77"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me a Coffee" height="45"></a>

- **Home Assistant can't read the packets.** The app encrypts them on the phone,
  with a key that is never sent here. An administrator can see how many there
  are, how large they are and when they came.
- **It is never needed.** The phones also exchange changes directly, and keep
  what they sent until the others have it.
- **It is small.** At most 20 MB for each family, for 30 days; the oldest go
  first. It has no entities or services, and reads nothing else in Home Assistant.

**The relay is ready to [install](#installation).** It does nothing by itself: it
needs the [Family Sharing app](#get-the-app), version 1.9.0 or newer.

## Get the app

You need version 1.9.0 or newer.

- **iPhone and iPad** (iOS 15 or newer): [Family Sharing in the App Store](https://apps.apple.com/app/id6762506598).
  It needs a subscription after 7 free days, one for the whole family. It is not
  available in France or mainland China.
- **Android** (7.0 or newer): in a free test that anyone can join. Use the
  Google account on your phone:
  1. [Join the tester group](https://groups.google.com/g/family-sharing-testers).
     You are a member at once.
  2. [Accept the test](https://play.google.com/apps/testing/dk.stormstyrken.familysharing).
  3. [Install Family Sharing](https://play.google.com/store/apps/details?id=dk.stormstyrken.familysharing)
     from Google Play. The page only opens for testers, and a search doesn't find it.

  It can take some hours before Google lets a new member in, and the test is not
  available in France. The developer can see the members' mail addresses; other
  members can't. [More about the test](https://storm-ish.dk/family-sharing/privacy.html#android-test).

[More about the app and Home Assistant](https://storm-ish.dk/family-sharing/#home-assistant).

## Goes well with Intelligent Shopping List

[Intelligent Shopping List](https://github.com/kasperstorm77/intelligent_shopping_list)
is another integration that the app can use: with it, the family's phones and
your dashboards share the same shopping lists.

The app and the two integrations are separate and don't need each other. Each
works fully by itself, and you can add or remove any of them at any time.
Together, the app syncs its shopping lists with Home Assistant through
Intelligent Shopping List, and the rest between the phones through this relay.

## Installation

<!-- ha-marketplace:exclude-start -->
You can install it today, in one of two ways. Both give you the same integration.

**With the Marketplace** (HACS, built into Home Assistant): the easy way, and
Home Assistant tells you when there is an update.

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=kasperstorm77&repository=family_sharing_relay&category=integration)

1. Select the button above, or go to **Settings → Marketplace → Add from link**
   and enter `kasperstorm77/family_sharing_relay`. It doesn't come up in the
   Marketplace's own search yet, so use the link.
2. Install it and restart Home Assistant.

**By hand**, without the Marketplace:

1. Download *Source code (zip)* from the
   [latest release](https://github.com/kasperstorm77/family_sharing_relay/releases/latest)
   and unpack it.
2. Copy the folder `custom_components/family_sharing_relay` into the
   `custom_components` folder of your Home Assistant configuration. Make that
   folder if it isn't there.
3. Restart Home Assistant. To update later, do the same with the new release.

Needs Home Assistant 2026.11 or newer.
<!-- ha-marketplace:exclude-end -->

## Setup

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=family_sharing_relay)

1. Go to **Settings → Devices & services → Add integration** and choose
   *Family sharing relay*.
2. Under **User**, choose the user you sign in with in the app. That is all: the
   app finds the relay by itself.

**There is only one sign-in.** The app signs in to Home Assistant once, and uses
that for everything there: for this relay, and for Intelligent Shopping List if
you have it. The relay has no password of its own. If you sign in to the app with
another user later, choose that one here too, under the relay's cogwheel.

### Which user?

The family's phones share the sign-in. You can use your own account; that is the
quickest. The phones can then do everything in Home Assistant that you can.

A user just for the app needs no administrator rights, and you can remove it
without locking anyone out:

1. Go to **Settings → People**, open the **Users** tab and select **Add user**.
2. Give it a display name such as `Family Sharing`, a username and a password
   that you don't use anywhere else.
3. Leave **Administrator** off.
4. Leave **Local access only** off if the phones should also reach it away from
   home. That needs a Home Assistant you can reach from outside.
5. Select **Create**, sign in to the app with it, and choose it in the relay.

Home Assistant can't limit a user to the relay: whoever has the sign-in can also
see and control your devices, so only share it with people you trust with that.

If a phone is lost, sign the app out in Home Assistant: with a user of its own,
by deleting that user under **Users**; with your own account, by deleting the
app's sign-in on your profile page, under **Security**.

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
- Limits: 64 kB (65,536 bytes) in a packet before base64, 10 MB in a box, 16
  boxes, 120 packets at once and 60 a minute after that.
- Errors: `not_enabled`, `unauthorized`, `invalid_data`, `too_big`, `too_fast`,
  `too_many_boxes`, `storage_failed`, `invalid_format`. `unknown_command` means
  that the integration is not installed, or was not added yet.

Run the tests with `pip install -r requirements_test.txt` and `pytest`.
