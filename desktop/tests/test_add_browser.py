"""A browser the phone adds (pair.add_browser): who may, the rules it gets, the proof the browser checks, and
what happens when the browser's mailbox can't be reached."""
import asyncio
import json

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from deskpilot_agent import e2ee, pair, policy
from deskpilot_agent.config import Settings
from deskpilot_agent.policy import Policy

# fixed keys and secret: the web app's tests (web/src/pair.test.ts) check the same proof and key
LAPTOP = X25519PrivateKey.from_private_bytes(bytes(range(1, 33)))
BROWSER = X25519PrivateKey.from_private_bytes(bytes(range(101, 133)))
SECRET = bytes(range(200, 216))
REQUEST = "req-abcdefgh"
EXPECTED_MAC = "TsEEGOccFy7vp7qVNJE803ZwmIkpRr9UiTZS8FoIhg8"
EXPECTED_KEY = "04d099e274364c34e06edeb5ef5d73d55c6a5c195364db1b5814caaf045994e4"

RULES = Policy(folders={"~": "none", "~/Work": "write"}, apps_default="view")


@pytest.fixture
def world(monkeypatch):
    phones = {"phone1": e2ee.Phone(id="phone1", name="iPhone", pub="", key=e2ee.b64e(bytes(32)), added=0)}
    monkeypatch.setattr(e2ee, "load_identity", lambda create=True: LAPTOP)
    monkeypatch.setattr(e2ee, "load_phones", lambda: dict(phones))
    monkeypatch.setattr(e2ee, "save_phones", lambda p: (phones.clear(), phones.update(p)))
    monkeypatch.setattr(pair, "device_token", lambda: "device-token")
    monkeypatch.setattr(pair, "laptop_name", lambda: "MacBook Pro")
    posted = []
    status = {"code": 200, "body": {"ok": True}}

    def handler(r: httpx.Request):
        posted.append(r)
        return httpx.Response(status["code"], json=status["body"])

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = Settings(server_url="https://lapwing.test", device_id="dev-1")
    return dict(phones=phones, posted=posted, status=status, http=http, settings=settings)


def payload(name="Chrome on Mac"):
    return {"request": REQUEST, "pub": e2ee.b64ue(e2ee.raw_pub(BROWSER)), "secret": e2ee.b64ue(SECRET), "name": name}


def add(w, sender="phone1", p=None):
    return asyncio.run(pair.add_browser(w["settings"], sender, p or payload(), w["http"]))


def test_adds_the_browser_with_the_phones_rules_and_answers_the_mailbox(world):
    policy.save_all({"phone1": RULES})
    res = add(world)
    assert res == {"name": "Chrome on Mac", "already": False}
    pid = e2ee.phone_id(e2ee.raw_pub(BROWSER))
    b = world["phones"][pid]
    assert (b.kind, b.added_by, b.added_by_name, b.name) == ("browser", "phone1", "iPhone", "Chrome on Mac")
    got = policy.for_phone(pid)
    assert got.folders == RULES.folders and got.apps_default == "view" and not got.full_access

    req = world["posted"][0]
    assert str(req.url) == f"https://lapwing.test/api/pairing/requests/{REQUEST}/answer"
    assert req.headers["Authorization"] == "Bearer device-token"
    body = json.loads(req.content)
    laptop_pub = e2ee.raw_pub(LAPTOP)
    assert e2ee.b64ud(body["laptop_pub"]) == laptop_pub and body["name"] == "MacBook Pro"
    assert "secret" not in req.content.decode() and e2ee.b64ue(SECRET) not in req.content.decode()
    # the proof and the key are what the browser computes on its side
    browser_pub = e2ee.raw_pub(BROWSER)
    assert e2ee.b64ud(body["mac"]) == e2ee.intro_mac(SECRET, REQUEST, laptop_pub, browser_pub)
    key = e2ee.pair_key(e2ee.x25519_shared(BROWSER, laptop_pub), SECRET, REQUEST, laptop_pub, browser_pub)
    assert e2ee.b64d(b.key) == key
    assert body["mac"] == EXPECTED_MAC and key.hex() == EXPECTED_KEY


def test_a_full_access_phone_gives_full_access(world):
    add(world)
    assert policy.for_phone(e2ee.phone_id(e2ee.raw_pub(BROWSER))).full_access


def test_only_a_phone_may_add_and_not_while_paused(world):
    world["phones"]["b1"] = e2ee.Phone(id="b1", name="Chrome", pub="", key=e2ee.b64e(bytes(32)), added=0,
                                       kind="browser")
    world["phones"]["g1"] = e2ee.Phone(id="g1", name="Ankit", pub="", key=e2ee.b64e(bytes(32)), added=0,
                                       kind="guest")
    for who in ("b1", "g1", "stranger"):
        with pytest.raises(pair.PairingError, match="only the Lapwing phone app"):
            add(world, sender=who)
    policy.save_all({"phone1": RULES.model_copy(update={"paused": True})})
    with pytest.raises(pair.PairingError, match="paused"):
        add(world)
    assert not world["posted"] and len(world["phones"]) == 3


@pytest.mark.parametrize("bad", [{"pub": "short"}, {"secret": e2ee.b64ue(bytes(8))}, {"request": "x"},
                                 {"request": "../../etc/passwd"}, {"pub": "!!!"}])
def test_bad_fields_are_refused(world, bad):
    with pytest.raises(pair.PairingError, match="isn't valid"):
        add(world, p={**payload(), **bad})
    assert not world["posted"]


def test_the_same_browser_again_gets_a_new_key_and_keeps_its_rules(world):
    add(world)
    pid = e2ee.phone_id(e2ee.raw_pub(BROWSER))
    looser = Policy(full_access=True)  # someone at the computer gave it full access since
    policy.change(pid, looser, lambda _w: True)
    res = asyncio.run(pair.add_browser(world["settings"], "phone1", {**payload(), "request": "another-request"},
                                       world["http"]))
    assert res["already"] is True
    assert policy.for_phone(pid).full_access
    laptop_pub, browser_pub = e2ee.raw_pub(LAPTOP), e2ee.raw_pub(BROWSER)
    want = e2ee.pair_key(e2ee.x25519_shared(LAPTOP, browser_pub), SECRET, "another-request", laptop_pub, browser_pub)
    assert e2ee.b64d(world["phones"][pid].key) == want


def test_an_expired_mailbox_takes_the_browser_back(world):
    policy.save_all({"phone1": RULES})
    world["status"].update(code=404, body={"error": "that code has expired; make a new one"})
    with pytest.raises(pair.PairingError, match="expired"):
        add(world)
    pid = e2ee.phone_id(e2ee.raw_pub(BROWSER))
    assert pid not in world["phones"] and pid not in (policy.load_all() or {})


# ---- through the runtime, as the phone's message arrives ----
async def test_the_runtime_answers_only_the_phone_that_asked(world, monkeypatch):
    from deskpilot_agent import runtime as rt_mod
    from deskpilot_agent.runtime import Runtime

    sent, notes, reloads = [], [], []

    class Link:
        phones = world["phones"]

        async def receive(self, env):
            return env

        async def send(self, type_, payload=None, sid=None, to=None):
            sent.append((type_, payload, to))

        def reload(self):
            reloads.append(1)

    real_add = pair.add_browser

    async def fake_add(settings, phone, p, http=None):
        return await real_add(settings, phone, p, world["http"])

    monkeypatch.setattr(pair, "add_browser", fake_add)
    monkeypatch.setattr(rt_mod, "notify_computer", lambda title, text: notes.append(title))
    rt = Runtime.__new__(Runtime)
    rt.link, rt._policy_sent, rt._bg, rt._loop, rt.settings = Link(), {}, set(), None, world["settings"]

    await rt.on_message({"type": "browser.add", "payload": payload(), "phone": "phone1"})
    for _ in range(50):
        if sent and notes:
            break
        await asyncio.sleep(0.01)
    assert sent[0][0] == "browser.added" and sent[0][2] == ["phone1"]
    assert sent[0][1]["request"] == REQUEST and sent[0][1]["name"] == "Chrome on Mac"
    assert reloads and notes == ["iPhone added a browser: Chrome on Mac"]

    sent.clear()
    await rt.on_message({"type": "browser.add", "payload": {**payload(), "pub": "bad"}, "phone": "phone1"})
    for _ in range(50):
        if sent:
            break
        await asyncio.sleep(0.01)
    assert sent[0][0] == "browser.refused" and "isn't valid" in sent[0][1]["error"]
