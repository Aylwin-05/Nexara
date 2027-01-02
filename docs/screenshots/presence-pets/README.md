# Nexara presence pets — visual reference

These are the animated in-chat presence characters ("presence pets"; Nexara's Bitmoji-like avatars).
Images were rendered with the real `PresencePet` SVGs and real app CSS/markup using sample data
(not a live server session), default `blue` theme.

## Screenshots

| File | What it shows |
| --- | --- |
| `01-presence-pets-gallery.png` | All five choices: Username (avatar, no pet), Cat, Doggie, Owl, Bunny — with their animation descriptions. |
| `02-settings-in-chat-presence.png` | Where you choose one: **Settings → In-chat presence** (`SettingsPage.jsx`). |
| `03-web-composer-pet-cat.png` | Web/desktop: a peer viewing the chat is shown as their pet peeking above the composer's right side (Cat shown). Not in the top bar. The chat row also shows 👀 (someone is in chat). |
| `04-native-composer-pet-dog.png` | Native mobile shell (`html.native`): the pet sits above the composer's left corner (Dog shown). |
| `05-contact-profile-pet-owl.png` | Tapping the chat header: the contact profile modal shows the peer's pet + species label (Owl shown). |
| `06-peek-list-eyes.png` | Peek a Peek: while someone holds a chat-row preview, the row shows 👀 and the unread badge sits at the row's right end (Daniel Park). |
| `07-peek-open-chat-eyes.png` | Peek a Peek inside that chat: 👀 appears above the composer's right side instead of a pet. |
| `pets/cat.png`, `pets/dog.png`, `pets/owl.png`, `pets/rabbit.png` | Transparent 1024×1024 close-ups of each pet SVG. |

## How they work

- **Selection:** Saved on the user as `presence_animal` (`default | cat | dog | owl | rabbit`).
  `default` means no pet — the normal username avatar/initials are used and nothing stands in the chat.
- **In-chat presence ("someone is here"):** Opening a private chat sends the WebSocket `chat_open`
  event. Peers who have that conversation open receive `chat_open` with the animal and see the pet.
  Peers in the conversation list see 👀 on that chat's row while someone has it open.
  Closing the chat sends `chat_close`; a socket disconnect also clears it. A one-shot
  `chat_open_snapshot` catches peers who opened the chat later. The pet is live-only, not history.
- **Where it appears:**
  - Web/desktop — above the composer on the right, the same spot as Peek a Peek (`.chat-peek`).
  - Native mobile shell — above the composer on the left (`.chat-peek` under `html.native`).
  - If both the peer's in-chat pet and a peeker's 👀 show at once on web, they sit side by side
    (presence pet shifts left).
  - Contact profile modal — small pet badge with the species name (`.contact-profile-pet`).
  - Conversation list — 👀 on a row while someone is in that chat or holding a peek preview.
  - Peek a Peek — press and hold a conversation row (~400 ms) to send `chat_peek` without opening it.
    Peeking marks that conversation's unread messages as read and broadcasts `messages_read`
    for read receipts. Other members see 👀 on that row; anyone already inside the chat sees 👀
    above the composer (`.chat-peek-live`) instead of a pet, for `default` users too. Releasing
    sends `chat_peek_end`; no snapshot/history. **Settings → Peek a Peek** turns the gesture
    and peek indicators on/off for this device.
- **Unread count:** the unread pill sits at the far right end of each conversation row.
- **Online dot is separate:** the green/gray dot on avatars is `presence` (online status), not the pet.
- **Assets:** `frontend/src/components/PresencePet.jsx` (inline SVG) with animations in
  `frontend/src/components/chat/Chat.css` (`pp-*` keyframes: blink, ear twitch, breathing, tongue,
  owl bob, bunny ear wiggle).
