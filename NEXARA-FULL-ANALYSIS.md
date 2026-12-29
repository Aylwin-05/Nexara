# Nexara Full Analysis

## Overview

Nexara is an end-to-end encrypted messaging platform built with the Signal Protocol. It provides user authentication, real-time messaging via WebSockets, encrypted media attachments, stories, voice/video calls ICE configuration, and disappearing messages — all backed by PostgreSQL, Redis, and a React + Vite frontend.

---

## 1. ARCHITECTURE

### Backend (FastAPI + Python)
- **FastAPI application** (`backend/app/main.py`) with lifespan startup/shutdown
- **API routes** under `/api/v1` organized by feature:
  - `auth.py` — OTP, 2FA, token refresh, logout, account deletion
  - `users.py` — user profile and settings
  - `conversations.py` — private/group conversations, avatars, deletion
  - `messages.py` — send, edit, delete, react, star, search, pin messages
  - `call.py` — WebRTC config, call logging
  - `friends.py` — friend requests, friend list management
  - `blocks.py` — block/unblock, privacy settings
  - `keys.py` — public key upload/get
- **WebSocket layer** (`backend/app/websocket/`):
  - `ws.py` — Main user-scoped WS endpoint (`/ws/me`)
  - `connection_manager.py` — Connection management, broadcast, presence, chat-open tracking, pending calls
  - `redis_bus.py` — Cross-worker fan-out via Redis Pub/Sub
  - `websocket_service.py` — Event handlers for messages, typing, calls, reactions, etc.
- **Services** — `push_service.py` (Web Push VAPID), auth, conversation, message, key, friend, block services
- **Database layer** — SQLAlchemy async with PostgreSQL, Row-Level Security (RLS)
- **Rate limiting** — In-memory (Limiter) + Redis-backed when available
- **Middleware** — Security headers, CORS, request ID, body size limits, metrics

### Frontend (React + Vite)
- **Entry point** (`frontend/src/main.jsx`) with `AuthContext` and `ChatSocketProvider`
- **ChatSocketContext** — User-scoped WebSocket connection, global presence, conversation state, event emission
- **useMessages hook** — Real-time message fetching, decryption, reaction/editing/delete handling, read/delivered receipts, self-heal
- **WebSocket service** (`frontend/src/services/websocketService.js`) — Connection management with heartbeat, reconnect with exponential backoff, offline message queue, typing/call/chat events
- **API layer** (`frontend/src/api/api.js`) — Axios instance with server resolution, token refresh, 401 interceptor, retry logic
- **Components** — chat, call, auth, friends, stories, layout

### Mobile (Capacitor + React)
- Similar real-time architecture via WebSocket
- Server resolution probing at build time (`dev-build.ps1`, `prod-build.ps1`)
- Offline cache support (IndexedDB)

---

## 2. REAL-TIME WORKING WITHOUT REFRESHING

### WebSocket Architecture

1. **Single user-scoped socket** (`/ws/me`) — One socket per user receives events for ALL conversations. The sidebar (presence dots, unread pills, conversation ordering) updates in real time.

2. **Connection flow** (`ChatSocketContext.jsx` → `websocketService.connect()`):
   - Gets access token from memory (`api.js`)
   - Connects to `ws://<server>/ws/me` with subprotocol `nexara.<token>`
   - On `connected` event: loads conversations, refreshes stories, sets presence
   - On every incoming event: filters to current conversation, updates state (messages, unread counts, typing, presence)
   - On `onForeground`/`onOnline`: reconnects WS and flushes offline queue

3. **Event flow** — Backend broadcasts events via:
   - `manager.broadcast()` → delivers to all conversation members' sockets
   - `manager.send_to_user()` → publishes to Redis bus, delivered locally by each worker
   - `manager.broadcast_presence()` → presence events to all conversation peers

4. **Redis bus** (`redis_bus.py`) — Cross-worker fan-out:
   - Every fan-out event is PUBLISHed to `nexara:ws:fanout` channel
   - Each worker subscribes and delivers to its local sockets
   - Presence lives in short-TTL Redis keys (`nexara:ws:online:<user_id>`, TTL 90s, refreshed every 30s)
   - Pending calls stored in Redis (TTL 45s)

5. **Offline message queue** (`websocketService.js`):
   - Messages attempted while socket is closed are queued (`_pendingQueue`, max 100)
   - Persisted to IndexedDB via `enqueueMessage()` so they survive page refresh while offline
   - Flushed on reconnect (`_flushPendingQueue()`)

6. **Reconnect logic** — Exponential backoff (1s, 2s, 4s ... capped at 30s). Heartbeat every 20s; declares dead if silent for 60s.

7. **App lifecycle** (`useAppLifecycle`):
   - On foreground: if WS not connected, reconnect
   - On online: dequeue offline messages and replay them via WS

### How UI Updates Without Page Refresh

- WebSocket events flow through `ChatSocketContext` → `useChatSocket()` → individual hooks (`useMessages`, use presence, stories, etc.)
- State updates are localized: new message → `setMessages()`, bump conversation unread counter, update sidebar
- No full-page reloads needed; only conversation list re-fetches on certain events (`conversations_changed`, `conversation_deleted`, etc.)

---

## 3. CHATTING FLOW (End-to-End)

### Sending a Message

1. **Client** (`useMessages.js` → `messageService.sendMessage()`):
   - Encrypts message client-side using Signal Protocol
   - POSTs to `POST /api/v1/messages/send`
   - Includes: ciphertext, encrypted_key_sender, encrypted_key_receiver, nonce, message_type, etc.

2. **Backend** (`api/v1/messages.py` → `send_message()`):
   - Validates participant access, block status
   - Saves message to PostgreSQL (encrypted fields only)
   - Commits transaction
   - **Broadcasts via WebSocket**: `manager.broadcast(conversation_id, {event: "message", ...})`
   - Triggers push notification (`_push_new_message`) for offline members

3. **Backend WebSocket handler** (`websocket_service.py` → `handle_message()`):
   - Verifies access, checks blocked recipients
   - Calls `manager.broadcast()` to deliver to all members' sockets
   - Calls `_push_new_message()` to send Web Push to offline browsers

4. **Receiver side** (`useMessages.js` WebSocket event listener):
   - Receives `"message"` event
   - Decrypts using Signal Protocol (`decryptIncoming()`)
   - Caches plaintext in `signalKeyStore` (account sync copy)
   - Updates local state: `setMessages()`, increments unread count if not active conversation
   - Sends automatic read/delivered receipts (`websocketService.sendRead()`, `sendDelivered()`)

### Real-time Updates (no refresh needed)

| Event | What updates |
|---|---|
| `message` | New message bubble, unread count bump, scroll to bottom if in active convo |
| `typing` | Typing indicator shows user name |
| `stop_typing` | Typing indicator removed |
| `chat_open` / `chat_close` | "In chat" presence pet/animal next to conversation |
| `presence` | Online dot turns gray/red when user goes offline |
| `edit` | Message content updates, `edited: true` flag, timestamp |
| `delete` | Message shows "Message deleted" placeholder, `deleted_for_everyone: true` |
| `reaction` | Emoji appears/removed from message |
| `read` / `delivered` | Receipt timestamps show |
| `location_update` | Location pin on map (transient, never stored) |
| `call_offer` / `call_answer` / `call_ice` / `call_end` | Call UI shows ringing, connects, ends |
| `message_purged` | Disappearing messages hard-deleted, sidebar refreshes |
| `view_once_opened` | View-once media marker updates |

---

## 4. VOICE/VIDEO CALL FLOW

### Signaling (WebSocket + WebRTC)

1. **ICE Configuration** (`api/v1/call.py` → `call_config()`):
   - Returns STUN server (`stun:stun.l.google.com:19302`)
   - Optionally TURN servers from `settings.TURN_URLS` with per-user credentials (HMAC-short-lived usernames)
   - Warns if TURN config uses loopback or placeholder secret

2. **Call Offer/Answer** (WebSocket events):
   - `call_offer` → carries SDP, call_type, call_id, from, optional `to` target, candidate, key hashes
   - `call_answer` → similar payload
   - `call_ice` → ICE candidate relay
   - `call_end` → terminates call

3. **Server role** — Pure relay. Media never touches server (P2P DTLS-SRTP). Server only validates conversation membership then stamps sender ID and broadcasts.

4. **Call logging** (`api/v1/call.py` → `create_call_log()`):
   - POST `/call/log` creates a `CallLog` entry
   - Broadcasts `call_log_updated` event so call history sidebar updates live

5. **Pending calls offline fallback**:
   - `store_pending_call()` saves offer in Redis (TTL 45s) or local dict
   - On reconnect, `deliver_pending_calls()` replays missed offers
   - `notify_call()` sends Web Push to offline members (metadata only, no SDP)

### Call Signaling Flow

```
Caller              Server              Callee
  │                   │                     │
  │ 1. create_call_log│                     │
  │ ────────────────▶│                     │
  │                   │ 2. broadcast call_offer │
  │                   │ ────────────────▶│
  │                   │ 3. store_pending_call (offline) │
  │                   │                     │
  │ 4. WebRTC offer   │                     │
  │ ────────────────▶│ (relay via WS)       │
  │                   │ 5. WebRTC answer   │
  │                   │ ◀──────────────────│
  │ 6. answer         │                     │
  │ ────────────────▶│                     │
  │                   │ 7. ICE candidates  │
  │                   │ ◀──────────────────│
  │ 8. connected      │                     │
```

---

## 5. SECURITY ANALYSIS

### Authentication & Authorization

| Feature | Mechanism | Notes |
|---|---|---|
| **OTP-based login** | `POST /auth/send-otp` + `POST /auth/verify-otp` | Turnstile CAPTCHA anti-brute force (5 attempts per 600s per IP). OTP verified via `AuthService`. |
| **Two-factor PIN** | 6-digit PIN + short-lived 2FA token | Max 5 attempts per 10 mins per email. Bumps `session_version` on logout to invalidate all outstanding tokens. |
| **JWT access tokens** | Signed, stored in memory only. Expire ~15 mins. Refresh via HttpOnly cookie. | `session_version` field ties tokens to account deactivation/logout. |
| **Refresh token rotation** | HttpOnly cookie, single-flight refresh, revocation on logout | Rotation on reuse/expiry revokes entire family; caller must re-auth. |
| **Row-Level Security (RLS)** | PostgreSQL `app.current_user_id` GUC set per-connection | Ensures every query scopes to the authenticated user. WS endpoint sets it once; it survives commits via `after_begin` listener. |
| **Participant verification** | Every message/call WS event calls `verify_access()` → checks `ConversationParticipant` rows | Prevents outsiders from receiving events. |
| **Block enforcement** | `_blocked_recipients()` queries `Block` table; suppresses events for blocked users | Block takes effect immediately via cache invalidation (`invalidate_blocks`). |
| **CSRF protection** | `verify_cookie_origin` dependency on refresh/logout endpoints | Origin/Referer gate rejects cross-site POST with cookie. |
| **Session hardening** | `TrustedHostMiddleware`, `SecurityHeadersMiddleware` (CSP in prod), `RequestBodySizeLimitMiddleware` | Prevents Host header attacks, XSS, oversized payloads. |

### Encryption

- **End-to-end**: Signal Protocol (Double Ratchet) for message content. Server never sees plaintext.
- **Server-stored fields**: ciphertext, encrypted_key_sender, encrypted_key_receiver, nonce — all client-encrypted.
- **Attachment encryption**: Client-side AES-GCM; RSA-OAEP wrapped keys sent to server; server never sees plaintext.
- **Web Push**: VAPID + aes128gcm + ECDH; payload carries only metadata (sender, conversation ID), never ciphertext.

### Security Hardening Checklist

- [x] CORS restricted to configured origins
- [x] Trusted host validation
- [x] Security headers (CSP, etc. in prod)
- [x] Rate limiting per-endpoint (OTP: 5/600s, refresh: 60/600s in DEBUG else 60, messages: 30/60s, etc.)
- [x] Request body size limits
- [x] No debug mode in production (`redirect_slashes=False`, `debug` implicitly off)
- [x] Sentry integration for error tracking
- [x] Refresh token rotation + session version bump on logout
- [x] GDPR account deletion with file cleanup
- [x] Turnstile CAPTCHA on OTP send/verify
- [x] Placeholder TURN_SECRET warning (`CHANGE_ME` detection)

### Potential Security Concerns

1. **Redis dependency**: When Redis is down, the app degrades to in-process stores — rate limiting becomes per-worker, recovery tokens not shared. This is a known trade-off ( documented in `redis.py` latch logic ).
2. **WebSocket authentication** relies on subprotocol string `nexara.<token>`; if token is leaked, attacker could open WS socket. Mitigated by short JWT expiry and memory-only storage.
3. **Push service**: If VAPID keys are missing, service generates them on first push — ensure these are persisted in production.
4. **Account deletion**: Socket broadcast of presence after delete is "best-effort local-only kick"; distributed kick via Redis bus not implemented (note in code: `ponytail: local-only socket kick`).
5. **Offline cache**: IndexedDB persistence of pending messages could store ciphertext metadata; not a plaintext leak since Signal encrypts.

---

## 6. TIME COMPLEXITY ANALYSIS

### Key Operations & Complexity

| Operation | Complexity | Notes |
|---|---|---|
| **Send message** (`POST /messages/send`) | O(1) DB writes + O(N) WS broadcast where N = conversation participants | DB: insert message, commit. WS: fan-out to all members. |
| **Broadcast message** (`manager.broadcast()`) | O(M) where M = members in conversation | Calls `_member_ids()` → DB query per conversation. Then `send_to_user()` → Redis publish or local delivery. |
| **Get conversation participants** (`cache_user_members`) | O(P + ΣC) where P = participants for user, C = conversations | One DB query for participant rows, then one per conversation to get peers. Cached after connect. |
| **Block check** (`_blocked_recipients`) | O(B) where B = blocked rows in conversation | DB query for Block table rows matching sender + members. Cached per-WebSocket connection. |
| **Presence check** (`is_online`) | O(1) Redis `EXISTS` or O(1) local dict lookup | TTL-refreshed every 30s heartbeat. |
| **Pending calls lookup** (`pending_calls`) | O(K) where K = number of pending call keys (SCAN iteration) | Typically very small (active calls only). |
| **Message search** (`search_messages`) | O(D) where D = number of messages in conversation (LIMITed to 50) | Uses `ilike` on ciphertext/message_type — not fully indexed for full-text, but limited. |
| **Typing indicator** | O(1) broadcast to conversation members | Rate limited: 120/min per user. |
| **Reconnect/heartbeat** | O(1) per check; exponential backoff O(2^attempts) capped at 30s | Heartbeat every 20s, stale threshold 60s. |
| **Group member resolution** (`_peers_for`) | O(C × P) where C = conversations, P = peers per conversation | Cached at connect; invalidated on membership change. |
| **Avatar upload** | O(1) file write + DB update | Image validation (magic sniff) + size check. |

### Worst-Case Scenarios

- **Large group conversation with many participants**: Broadcast becomes O(N) where N can be dozens. Each participant's socket receives the event.
- **Many conversations per user**: `cache_user_members` loads all participants at connect — O(total participants across all user's conversations). Cached afterward.
- **Redis unavailability**: Falls back to in-process state; cross-worker fan-out breaks, per-worker rate limiting applies. Degraded but functional.

---

## 7. COMPREHENSIVE LIST OF EVERYTHING FOUND

### BACKEND ROUTES (All `POST`/`GET`/`PUT`/`DELETE` under `/api/v1`)

**Auth** (`/auth/*`):
- `send-otp` — Send OTP with Turnstile CAPTCHA
- `verify-otp` — Verify OTP, create session (or 2FA required)
- `two-fa/status` — Check 2FA enabled
- `two-fa/enable` — Set 6-digit PIN
- `two-fa/disable` — Disable 2FA with current PIN
- `two-fa/verify` — Verify PIN, issue access + refresh token
- `two-fa/reset` — Reset 2FA via email OTP
- `refresh` — Rotate refresh token (single-flight, cookie origin check)
- `logout` — Revoke refresh token family, bump session_version
- `delete-account` — GDPR erasure (pass `confirm=YES_DELETE`)

**Users** (`/users/*`):
- Profile/settings endpoints

**Conversations** (`/conversations/*`):
- `private` — Get/create private conversation
- `/{conversation_id}` — Detail (group info)
- `group` — Create group
- `/{conversation_id}/group/add` — Add members (admin)
- `/{conversation_id}/group/leave` — Leave group
- `/{conversation_id}/group` — Update group info (name/desc)
- `/{conversation_id}/group/remove` — Remove member (admin)
- `/{conversation_id}/group/admin` — Promote/demote admin
- `/{conversation_id}/group/invite-link` — Generate/revoke/consume invite link
- `/{conversation_id}/avatar` — Upload group avatar
- `/{conversation_id}/group/invite-link` (GET) — Get invite link
- `/{conversation_id}/delete-request` — Request conversation deletion
- `/{conversation_id}/delete-confirm` — Confirm deletion
- `/{conversation_id}/delete-cancel` — Cancel deletion

**Messages** (`/messages/*`):
- `send` — Send encrypted message (rate limited 60/60s)
- `/{message_id}/edit` — Edit message (rate limited 30/60s)
- `/{message_id}/reaction` — Toggle emoji reaction (rate limited 120/60s)
- `/{message_id}/star` — Star/unstar (rate limited 120/60s)
- ` starred` — Get starred messages
- `/{message_id}/view-once-opened` — Report view-once opened
- `/{conversation_id}` — Get message history (rate limited 120/60s)
- `/{message_id}/sync-envelope` — Upsert sync envelope (rate limited 300/60s)
- `/{message_id}` — Delete for everyone (rate limited 30/60s)
- `/{message_id}/me` — Delete for me (any participant)
- `search/{conversation_id}` — Search messages
- `/{message_id}/pin` — Pin/unpin message
- `pinned/{conversation_id}` — Get pinned messages
- `read-all/{conversation_id}` — Mark all read (rate limited 60/60s)

**Calls** (`/call/*`):
- `config` — ICE/STUN/TURN configuration (rate limited 30/60s)
- `log` — Create call log entry (rate limited 30/60s)
- `/{log_id}/end` — End call log (rate limited 30/60s)
- `logs` — Get call history for user

**Friends** (`/friends/*`):
- `search?email=` — Search users
- `request` — Send friend request (rate limited 20/60s)
- `pending` — Get pending requests
- `` — Get friends list
- `accept` — Accept friend request (rate limited 20/60s)
- `reject` — Reject friend request (rate limited 20/60s)
- `/{friendship_id}` — Remove friend

**Blocks** (`/blocks/*`):
- `/` — Block a user (rate limited 30/60s)
- `/{user_id}` — Unblock user (rate limited 30/60s)
- `/` — List blocked users (rate limited 30/60s)
- `privacy` — Get privacy settings
- `privacy` (PATCH) — Update privacy (last_seen, profile_photo, story) (rate limited 60/60s)

**Keys** (`/keys/*`):
- `public` — Upload public key (rate limited 10/60s)
- `/{user_id}` — Get public key (rate limited 60/60s)

### WEBSocket EVENTS (via `/ws/me`)

- `connected` — Client connected, presence broadcast
- `presence` — User online/offline status
- `message` — New encrypted message
- `edit` — Message edited
- `delete` — Message deleted (for everyone or me)
- `reaction` — Emoji reaction added/removed
- `typing` / `stop_typing` — User typing indicator
- `chat_open` / `chat_close` / `chat_open_snapshot` — In-conversation presence
- `location_update` — Live location (transient)
- `call_offer` / `call_answer` / `call_ice` / `call_end` — WebRTC signaling
- `delivered` — Delivery receipt
- `read` — Read receipt
- `view_once_opened` — View-once media opened
- `message_purged` — Disappearing message expired and hard-deleted
- `conversations_changed` — Sidebar refresh
- `conversation_delete_request` / `conversation_delete_cancelled` / `conversation_deleted` — Two-party chat deletion
- `story.new` / `story.deleted` / `story.viewed` — Story updates
- `group_avatar_changed` — Group avatar update
- `message_pinned` / `message_unpinned` — Pin state change
- `messages_read` — Mark all messages read
- `sync_needed` — Sync envelope request from new device
- `error` — WS error payload

### FRONTEND HOOKS & CONTEXTS

- `ChatSocketProvider` / `useChatSocket` — WebSocket management, global event emission
- `useMessages` — Message fetching, decryption, real-time event handling, reactions, edit/delete/star, view-once, search, self-heal
- `useSocketEvents` — Subscribe to specific WS events without re-subscription loops
- `useAuth` — Auth state (user, loading, error)
- `useUser` — Current user state
- `useAppLifecycle` — Foreground/online reconnect, offline queue flush
- `useFriends` — Friend list, requests
- `useModalAnimation` — Modal transition effects
- `useScreenSecurity` — Prevent screen capture (iOS)

### FRONTEND COMPONENTS

- `Chat` — Main conversation view with message list, input, sender/receiver bubbles
- `Call` — WebRTC call UI, local/remote video streams
- `MessageInput` — Text + attachment sending, emoji picker
- `ConversationList` — Sidebar with conversations, presence dots, unread counts
- `PresencePet` — "In chat" pet indicator
- `FriendRequest` — Send/accept/reject friend requests
- `StoryCard` — 24h status updates
- `ServerConfig` — Override server URL at runtime

### SECURITY MIDDLEWARES (FastAPI)

- `SecurityHeadersMiddleware` — CSP in prod, other headers always
- `TrustedHostMiddleware` — Whitelist allowed hosts
- `RequestIdMiddleware` — Add unique request ID to every response
- `MetricsMiddleware` — Prometheus-style metrics gauges
- `RequestBodySizeLimitMiddleware` — Max bytes configurable via `MAX_REQUEST_BODY_SIZE` (env)

### RATE LIMITING (per-endpoint)

| Endpoint | Limit / Window |
|---|---|
| `otp.send` | 3 / 600s per email+IP |
| `otp.verify` | 50 / 600s per IP+Turnstile |
| `auth.refresh` | 600 / 600s DEBUG, 60 / 600s prod |
| `messages.send` | 30 / 60s |
| `messages.edit` | 30 / 60s |
| `messages.delete` | 30 / 60s |
| `messages.reaction` | 120 / 60s |
| `messages.star` | 120 / 60s |
| `messages.starred` | 60 / 60s |
| `messages.search` | 20 / 60s |
| `messages.read-all` | 60 / 60s |
| `conversations.create` | 30 / 60s |
| `conversations.group` | 20 / 60s |
| `conversations.join_link` | 10 / 60s |
| `blocks.block` | 30 / 60s |
| `blocks.unblock` | 30 / 60s |
| `blocks.list` | 30 / 60s |
| `friends.search` | 30 / 60s |
| `friends.request` | 20 / 60s |
| `friends.accept` | 20 / 60s |
| `friends.reject` | 20 / 60s |
| `friends.remove` | 20 / 60s |
| `call.config` | 30 / 60s |
| `call.log` | 30 / 60s |
| `call.end` | 30 / 60s |
| `blocks.privacy.get` | 60 / 60s |
| `blocks.privacy.update` | 60 / 60s |

### DATABASE MODELS (Key SQLAlchemy models)

- `user` — id, email, password_hash, two_fa_enabled, session_version, etc.
- `conversation` — id, name/type, disappear_after_seconds, delete_requested_by/at
- `message` — id, conversation_id, sender_id, ciphertext, encrypted_key_sender, encrypted_key_receiver, nonce, message_type, edited, deleted_for_everyone, etc.
- `conversation_participant` — many-to-many link user↔conversation
- `block` — blocker_id, blocked_id (unique constraint)
- `friendship` — user_id, friend_id, status (pending/accepted)
- `call_log` — caller_id, receiver_id, call_type, status, duration, timestamps
- `attachment` — stored_path, thumbnail_path, encrypted, view_once, etc.
- `push_subscription` — endpoint, p256dh, auth, user_id
- `story` — user_id, caption, media_url, etc.
- `otp_code` — email, code, created_at, privacy_consent, terms_consent

### CRITICAL CONFIGURATION FILES

- `.env` / `.env.example` — All env vars: `REDIS_URL`, `SENTRY_DSN`, `TURN_URLS`, `TURN_SECRET`, `COOKIE_SECURE`, `COOKIE_SAMESITE`, `VAPID_PRIVATE_KEY`, `VAPID_PUBLIC_KEY`, etc.
- `config.py` — Pydantic settings model
- `rate_limit.py` — Limiter configuration (in-memory + Redis backend)
- `middleware.py` — All middleware composition
- `websocket/` — Connection manager, bus, service
- `docker-compose.yml` / `docker-compose.prod.yml` — Services (api, redis, coturn, frontend via nginx)

### DEPLOYMENT

- **Docker** — multi-service (api, web, redis, coturn)
- **Production** — nginx reverse proxy, static serving, HTTPS termination
- **Development** — uvicorn direct, Vite HMR, proxy to localhost
- **Mobile** — Capacitor build scripts (`dev-build.ps1`, `prod-build.ps1`) probe server IPs at build time

### Known Debt / TODOs (from code comments)

- `ponytail` comments throughout: some block/member cache invalidation is local-only (not distributed via Redis bus for single-worker setups)
- TURN_SECRET placeholder warning (`CHANGE_ME`) — must be rotated before production
- Redis latch: once marked down, requires restart to recover
- Account deletion socket kick is best-effort local only
- VAPID key persistence needed for push in production

---
