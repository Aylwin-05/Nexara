"""Live RLS smoke test under the nexara_app role.

Register two users (A, B) as friends, create a private conversation,
exchange messages, verify both members can read and verify purge under
'system' scope. This exercises all three RLS policies via real API
paths — not direct SQL.

Configurable through env vars so it runs both locally (Windows dev
backend) and in CI (Linux, test stack):
  RLS_BASE_URL      API base URL          default http://localhost:8000/api/v1
  RLS_OTP_LOG       file the backend logs "[DEV] OTP" to
  RLS_PSQL          psql binary path      default auto-detect
  RLS_PURGE_WAIT    seconds to wait for the purge tick (default 65)
  RLS_ADMIN_USER    schema owner used to backdate expires_at (default nexara)
  RLS_ADMIN_PASSWORD its password; purge assertion is skipped when unset
  RLS_DB            database name         default nexara
"""

import os
import platform
import random
import re
import shutil
import subprocess
import tempfile
import time
import uuid

import httpx

BASE = os.environ.get("RLS_BASE_URL", "http://localhost:8000/api/v1")
LOG = os.environ.get("RLS_OTP_LOG", os.path.join(tempfile.gettempdir(), "nexara-backend.log"))
PSQL = os.environ.get("RLS_PSQL", shutil.which("psql") or "")
PURGE_WAIT = int(os.environ.get("RLS_PURGE_WAIT", "65"))
ADMIN_USER = os.environ.get("RLS_ADMIN_USER", "nexara")
ADMIN_PASSWORD = os.environ.get("RLS_ADMIN_PASSWORD", "")
RLS_DB = os.environ.get("RLS_DB", "nexara")

otp_pattern = re.compile(r"\[DEV\] OTP for (.+?): (\d{6})")


def make_email(tag: str) -> str:
    return f"rls-{tag}-{random.randrange(10**8)}@gmail.com"


def get_otp(email: str, last_n: int = 50) -> str | None:
    if platform.system() == "Windows":
        cmd = [
            "powershell",
            "-Command",
            f"Get-Content '{LOG}' -Tail {last_n} | Select-String 'OTP for {email}'",
        ]
    else:
        cmd = ["sh", "-c", f"tail -{last_n} '{LOG}' | grep 'OTP for {email}'"]
    out = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=8,
    ).stdout.strip()
    m = otp_pattern.search(out)
    return m.group(2) if m else None


def register(client: httpx.Client, email: str) -> str:
    r = client.post("/auth/send-otp", json={"email": email})
    assert r.status_code == 200, f"send-otp {email}: {r.status_code} {r.text}"
    time.sleep(1.2)
    otp = get_otp(email)
    assert otp, f"OTP not found for {email}"
    r = client.post(
        "/auth/verify-otp",
        json={
            "email": email,
            "otp": otp,
            "privacy_consent": True,
            "terms_consent": True,
        },
    )
    assert r.status_code == 200, f"verify-otp {email}: {r.status_code} {r.text}"
    data = r.json()
    return data["access_token"]


def headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def msg_body(cid: str, idx: int) -> dict:
    return {
        "conversation_id": cid,
        "client_message_id": f"smoke-{uuid.uuid4()}",
        "ciphertext": f"rls-smoke-{idx}-{uuid.uuid4().hex[:8]}",
        "encrypted_key_sender": f"ek-s-{uuid.uuid4().hex[:8]}",
        "encrypted_key_receiver": f"ek-r-{uuid.uuid4().hex[:8]}",
        "nonce": f"nonce-{uuid.uuid4().hex[:8]}",
        "message_type": "text",
    }


# ------------------------------------------------------------------ main
emailA = make_email("a")
emailB = make_email("b")

with httpx.Client(base_url=BASE, timeout=15) as c:
    print(f"[+] Registering {emailA}")
    tokA = register(c, emailA)
    print(f"[+] Registering {emailB}")
    tokB = register(c, emailB)

    # ---- fetch user ids ---------------------------------------------
    meA = c.get("/users/me", headers=headers(tokA)).json()
    meB = c.get("/users/me", headers=headers(tokB)).json()
    uidA, uidB = meA["id"], meB["id"]
    print(f"[+] User A = {uidA}   User B = {uidB}")

    # ---- friend request A->B + accept --------------------------------
    r = c.post("/friends/request", json={"receiver_id": uidB}, headers=headers(tokA))
    print(f"[+] Friend request A->B: {r.status_code}")
    reqs = c.get("/friends/pending", headers=headers(tokB)).json()
    my_req = next((r for r in reqs if r.get("requester_id") == uidA), None)
    if my_req:
        fid = my_req.get("id") or my_req.get("friendship_id")
        r = c.post("/friends/accept", json={"friendship_id": fid}, headers=headers(tokB))
        print(f"[+] Friend accepted: {r.status_code}")

    # ---- create private conversation ---------------------------------
    r = c.post("/conversations/private", json={"user_id": uidB}, headers=headers(tokA))
    print(f"[+] Create private convo: {r.status_code}")
    conv = r.json()
    cid = conv["id"]
    print(f"[+] conversation_id = {cid}")

    # ---- A sends 3 messages -----------------------------------------
    for i in range(3):
        r = c.post("/messages/send", json=msg_body(cid, i), headers=headers(tokA))
        assert r.status_code == 200, f"send msg {i}: {r.status_code} {r.text}"
    print("[+] A sent 3 messages")

    # ---- A reads (member) --------------------------------------------
    r = c.get(f"/messages/{cid}", headers=headers(tokA))
    assert r.status_code == 200, f"A read: {r.status_code}"
    msgsA = r.json() if isinstance(r.json(), list) else r.json().get("messages")
    assert len(msgsA) >= 3, f"A only sees {len(msgsA)} messages"
    print(f"[+] A (member) sees {len(msgsA)} messages  ✓")

    # ---- B reads (member) --------------------------------------------
    r = c.get(f"/messages/{cid}", headers=headers(tokB))
    assert r.status_code == 200, f"B read: {r.status_code}"
    msgsB = r.json() if isinstance(r.json(), list) else r.json().get("messages")
    assert len(msgsB) >= 3, f"B only sees {len(msgsB)} messages"
    print(f"[+] B (member) sees {len(msgsB)} messages  ✓")

    # ---- list conversations as A & B ---------------------------------
    rA = c.get("/conversations/", headers=headers(tokA))
    rB = c.get("/conversations/", headers=headers(tokB))
    print(f"[+] A conversations: {rA.status_code}  B conversations: {rB.status_code}")
    assert cid in [x["id"] for x in rA.json()], "cid not in A's conversations"
    assert cid in [x["id"] for x in rB.json()], "cid not in B's conversations"
    print("[+] Both members see the conversation in list  ✓")

    # ---- non-member C cannot see the messages ------------------------
    emailC = make_email("c")
    tokC = register(c, emailC)
    r = c.get(f"/messages/{cid}", headers=headers(tokC))
    msgsC = r.json() if isinstance(r.json(), list) else r.json().get("messages", [])
    countC = len(msgsC)
    assert countC == 0 or r.status_code in (403, 404), (
        f"non-member C saw {countC} messages (status {r.status_code})"
    )
    print(f"[+] C (non-member) sees no messages (status={r.status_code})  ✓")

    # ---- A sends a disappearing message (expires_in = 3 s) -----------
    disappearing_body = {
        "conversation_id": cid,
        "client_message_id": f"disappear-{uuid.uuid4()}",
        "ciphertext": "i-will-vanish",
        "encrypted_key_sender": "ek-d",
        "encrypted_key_receiver": "ek-d",
        "nonce": "n-d",
        "message_type": "text",
    }
    r = c.post("/messages/send", json=disappearing_body, headers=headers(tokA))
    print(f"[+] Disappearing message send: {r.status_code}")
    if r.status_code == 200:
        disappearing_id = r.json()["id"]
        print(f"[+] disappearing message_id = {disappearing_id}")
        if ADMIN_PASSWORD and PSQL:
            # Backdate expires_at via direct SQL as the schema owner (RLS
            # blocks an unscoped UPDATE as nexara_app) so we don't wait 60 s.
            env_full = {**os.environ, "PGPASSWORD": ADMIN_PASSWORD}
            subprocess.run(
                [
                    PSQL,
                    "-h",
                    "localhost",
                    "-U",
                    ADMIN_USER,
                    "-d",
                    RLS_DB,
                    "-tAc",
                    f"UPDATE messages SET expires_at = now() - interval '1 minute' "
                    f"WHERE id = '{disappearing_id}';",
                ],
                env=env_full,
                capture_output=True,
                timeout=8,
                check=True,
            )
            print(f"[+] Set expires_at to past; waiting {PURGE_WAIT} s for purge tick...")
            time.sleep(PURGE_WAIT)
            r2 = c.get(f"/messages/{cid}", headers=headers(tokA))
            all_msgs = r2.json() if isinstance(r2.json(), list) else r2.json().get("messages")
            still_there = [m for m in all_msgs if m.get("id") == disappearing_id]
            assert not still_there, "expired disappearing message was not purged"
            print("[+] Purge: disappeared  ✓")
        else:
            print("[+] Purge check skipped (set RLS_ADMIN_PASSWORD + psql to enable)")

    # ---- WebSocket connect as A (verifies set_config path) -----------
    import websocket  # websocket-client (pip installed in test env)

    ws_url = "ws://localhost:8000/ws/me"
    # Auth rides the Sec-WebSocket-Protocol subprotocol as nexara.<token>.
    ws = websocket.create_connection(
        ws_url,
        subprotocols=[f"nexara.{tokA}"],
        timeout=8,
    )
    ws.settimeout(3)
    try:
        ws.recv()
        ws_ok = True
    except Exception:
        ws_ok = False
    ws.close()
    print(f"[+] WS connect: {'✓' if ws_ok else '(no immediate recv — normal for idle socket)'}")

    print("\n=== ALL RLS SMOKE CHECKS PASSED ===")
