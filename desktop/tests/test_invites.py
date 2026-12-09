"""Invites: a guest's proof, Let in / Deny at the computer, its rules, its end, and what it may never get."""
import json
import time

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from deskpilot_agent import admit, e2ee, invites, policy
from deskpilot_agent.config import Settings
from deskpilot_agent.connection.secure import SecureLink
from deskpilot_agent.guests import GUEST_ALLOWED, Guests

LAPTOP = X25519PrivateKey.generate()


@pytest.fixture
def world(monkeypatch):
    """A paired computer with a phone, an invite, and a guest key; the keychain in memory."""
    phones = {"phone1": e2ee.Phone(id="phone1", name="iPhone", pub="", key=e2ee.b64e(bytes(32)), added=0)}
    monkeypatch.setattr(e2ee, "load_identity", lambda create=True: LAPTOP)
    monkeypatch.setattr(e2ee, "load_phones", lambda: dict(phones))
    monkeypatch.setattr(e2ee, "save_phones", lambda p: (phones.clear(), phones.update(p)))
    monkeypatch.setattr(invites, "device_token", lambda: "device-token")
    sent, raw = [], []
    asked = {"answer": True, "times": 0}

    def fake_ask(name, apps):
        asked["times"] += 1
        return asked["answer"]

    monkeypatch.setattr(admit, "ask", fake_ask)
    settings = Settings(server_url="https://lapwing.test", device_id="dev-1")
    posted = []
    http = httpx.Client(transport=httpx.MockTransport(lambda r: (posted.append(r), httpx.Response(200, json={}))[1]))
    inv, link = invites.make(settings, 30, {"com.spotify.client": "Spotify"}, http=http)

    async def send(t, p=None, sid=None, to=None):
        sent.append((t, p, to))

    async def raw_send(t, p=None, sid=None):
        raw.append((t, p))

    reloaded = []
    g = Guests(settings, send, raw_send, lambda: phones, reload_keys=lambda: reloaded.append(1),
               on_screen_change=lambda: reloaded.append("screen"), notify=lambda *_: None)
    guest = X25519PrivateKey.generate()
    return dict(phones=phones, sent=sent, raw=raw, asked=asked, settings=settings, inv=inv, link=link, g=g,
                guest=guest, posted=posted, reloaded=reloaded)


def join_payload(w, mac=None, name="Ankit"):
    pub = e2ee.raw_pub(w["guest"])
    secret = e2ee.b64ud(w["inv"].secret)
    mac = mac if mac is not None else invites.join_mac(secret, w["inv"].id, e2ee.raw_pub(LAPTOP), pub)
    return {"invite": w["inv"].id, "pub": e2ee.b64e(pub), "name": name, "mac": e2ee.b64e(mac)}


def test_making_an_invite_keeps_the_secret_off_the_server(world):
    body = json.loads(world["posted"][0].content)
    assert set(body) == {"id", "token_hash", "expires_at"} and len(body["token_hash"]) == 64
    assert world["inv"].secret not in world["posted"][0].content.decode()
    link = world["link"]
    assert link.startswith(f"https://lapwing.test/app/join/{world['inv'].id}#")
    frag = link.split("#")[1]
    assert "s=" in frag and "s=" not in link.split("#")[0]
    assert "d=dev-1" in frag and "k=" in frag
    with pytest.raises(invites.InviteError):
        invites.make(world["settings"], 45)


async def test_a_guest_let_in_gets_the_invite_rules_and_is_told(world):
    await world["g"].on_join(join_payload(world))
    pid = e2ee.phone_id(e2ee.raw_pub(world["guest"]))
    ph = world["phones"][pid]
    assert ph.kind == "guest" and ph.invite == world["inv"].id and ph.expires == world["inv"].expires
    rules = policy.for_phone(pid)
    assert not rules.full_access and rules.folders == {} and rules.apps_default == "view"
    assert rules.app_level(["com.spotify.client"]) == "write"
    assert world["sent"][-1][0] == "guest.admitted" and world["sent"][-1][2] == [pid]
    assert world["reloaded"]
    # both sides derive the same key
    secret = e2ee.b64ud(world["inv"].secret)
    guest_side = e2ee.pair_key(e2ee.x25519_shared(world["guest"], e2ee.raw_pub(LAPTOP)), secret, world["inv"].id,
                               e2ee.raw_pub(LAPTOP), e2ee.raw_pub(world["guest"]))
    assert e2ee.b64d(ph.key) == guest_side


async def test_a_wrong_proof_is_refused_without_asking(world):
    await world["g"].on_join(join_payload(world, mac=b"\x00" * 32))
    assert world["asked"]["times"] == 0
    assert world["raw"][0][0] == "e2ee.reject" and world["raw"][1] == ("guest.close", {"invite": world["inv"].id})
    assert all(ph.kind != "guest" for ph in world["phones"].values())


async def test_denied_at_the_computer(world):
    world["asked"]["answer"] = False
    await world["g"].on_join(join_payload(world))
    assert world["asked"]["times"] == 1
    assert world["raw"][0][0] == "e2ee.reject"
    assert all(ph.kind != "guest" for ph in world["phones"].values())


async def test_one_guest_per_invite(world):
    await world["g"].on_join(join_payload(world))
    world["guest"] = X25519PrivateKey.generate()  # someone else with the same link
    await world["g"].on_join(join_payload(world, name="Mallory"))
    assert world["asked"]["times"] == 1
    assert "Someone else" in world["raw"][-2][1]["reason"]


async def test_ending_locks_the_guest_out_for_good(world, monkeypatch):
    monkeypatch.setattr(invites, "stop", lambda settings, inv_id, http=None: None)
    await world["g"].on_join(join_payload(world))
    pid = e2ee.phone_id(e2ee.raw_pub(world["guest"]))
    await world["g"].end(world["inv"].id, "stopped")
    assert pid not in world["phones"]
    assert policy.for_phone(pid).apps_default == "none" and not policy.for_phone(pid).full_access  # lockdown
    assert ("guest.close", {"invite": world["inv"].id}) in world["raw"]
    assert "screen" in world["reloaded"]  # a new video key, so it can't keep watching


async def test_time_up_and_the_stop_button_end_it(world, monkeypatch):
    ended = []

    async def fake_end(inv_id, why):
        ended.append(why)

    monkeypatch.setattr(world["g"], "end", fake_end)
    invites.STOP_FILE.touch()
    await world["g"]._tick()
    assert ended == ["stopped at the computer"] and not invites.STOP_FILE.exists()
    inv = world["inv"]
    inv.expires = int(time.time()) - 1
    invites.update(inv)
    ended.clear()
    await world["g"]._tick()
    assert ended == ["time is up"]


async def test_guests_never_get_what_goes_to_everyone(world):
    await world["g"].on_join(join_payload(world))
    pid = e2ee.phone_id(e2ee.raw_pub(world["guest"]))
    out = []

    async def raw(t, p=None, sid=None):
        out.append((t, p))

    link = SecureLink(world["settings"], raw, phones_loader=lambda: dict(world["phones"]))
    await link.send("chat.agent.delta", {"text": "secret plans"})
    assert [p["to"] for _, p in out] == ["phone1"]
    out.clear()
    await link.send("stream.key", {"key": "k"}, to=[pid])
    assert out[0][1]["to"] == pid and out[0][1]["invite"] == world["inv"].id

    # a guest's key works only through its own invite, and a phone's never through an invite
    gk = link.keys_for(pid)
    box = e2ee.PairKeys(e2ee.b64d(world["phones"][pid].key), "dev-1", pid).seal_json({"type": "stream.start"}, "p2d")
    assert gk is not None
    assert await link.receive({"type": "e2ee.msg", "payload": {"from": pid, "c": box}}) is None  # no invite stamp
    box2 = e2ee.PairKeys(e2ee.b64d(world["phones"][pid].key), "dev-1", pid).seal_json({"type": "stream.start"}, "p2d")
    got = await link.receive({"type": "e2ee.msg", "payload": {"from": pid, "c": box2, "invite": world["inv"].id}})
    assert got and got["type"] == "stream.start"
    assert "stream.start" in GUEST_ALLOWED and "chat.user" not in GUEST_ALLOWED


def test_an_expired_guest_key_is_dead(world):
    pid = "g1"
    world["phones"][pid] = e2ee.Phone(id=pid, name="x", pub="", key=e2ee.b64e(bytes(32)), added=0, kind="guest",
                                      invite="i", expires=int(time.time()) - 1)
    link = SecureLink(world["settings"], lambda *_: None, phones_loader=lambda: dict(world["phones"]))
    assert link.keys_for(pid) is None


def test_the_admit_question_is_safe_with_any_name():
    assert admit._clean('Ankit"; do shell script "rm -rf ~"') == "Ankit; do shell script rm -rf ~"
    assert "Spotify" in admit.message("Ankit", ["Spotify"])
    assert admit._clean("") == "Someone"
