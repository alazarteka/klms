"""Emulated KAIST SSO, as `klms auth login` drives it. Synthetic accounts only.

Every account takes the password "correct horse"; any other password or id is EAU001.

  student      password, then an email or SMS code: 123456 signs in, 000000 is
               expired (E002), 999999 answers HTTP 503, anything else is E001
  direct       signs in with the password alone (SS0001)
  device       must register the device (SS0099); direct once it sends the id
  locked       EAU005
  stale        password update required (SS0004)
  nocode       code cannot be delivered (email EMS_FAIL, SMS ES0003)
  unknown      result code XX0001
  form         like direct, but the link step answers with a form to send to KLMS
  foreign      the link step redirects to another origin
  easy         Easy Login, approved after one pending poll
  easy-cancel  Easy Login, cancelled in the app (ESY023)
  (every other account is not registered for Easy Login: ESY008)

The link step, and device registration, end in a redirect to /login/ssologin.php,
which sets MoodleSession. The form is used only when the two services have separate
origins: the client stops as soon as a response is on the KLMS origin, and on loopback
every response is.

GET /__sso/omit-key makes login/init leave out its key from then on (the request
carries no account id, so this cannot be chosen by account).
"""

import json
import secrets
import sys
from types import SimpleNamespace
from urllib.parse import parse_qsl

import wire

PASSWORD = "correct horse"
AGENT_ID = "kaist-prod-klms"
LINK_URL = "/user/login/link"
PASSWORD_RESULT = {
    "student": "SS0098",
    "direct": "SS0001",
    "form": "SS0001",
    "device": "SS0099",
    "locked": "EAU005",
    "stale": "SS0004",
    "nocode": "SS0098",
    "unknown": "XX0001",
    "foreign": "SS0001",
}
SEND_FAILURE = {"ajaxSendMail": "EMS_FAIL", "ajaxSendSms": "ES0003"}
EASY_ANSWERS = {"easy": ["ESY020", "SS0001"], "easy-cancel": ["ESY023"]}


# ---- SEED (RFC 4269) in CBC mode with ANSI X9.23 padding ----

S0 = bytes.fromhex(
    "a985d6d3541dac255d43181e51fcca632844209de0e2c817a58f037bbb13d2ee708c3fa832ddf674ec950b575c5bbd01"
    "241c739810ccf2d92ce772839bd186c96050a3eb0db69e4fb75ac678a612afd561c3b441527d8d081f9900190453f7e1"
    "fd762f27b08b0eaba26e934d697c090abfeff3c58714fe64de2e4b1a06216b6602f5928a0cb37ed07a4796e52680addf"
    "a13037ae36152238f4a7454c81e9849735cbce3c7111c78975fbdaf8945982c4ff493967c0cfd7b80f8e4223916cdba4"
    "34f148c26f3d2d40be3ebcc1aaba4e553bdc687f9cd84a5677a0ed46b52b65fae3b9b19f5ef9e6b231ea6d5fe4f0cd88"
    "163a58d462290733e81b0579906a2a9a"
)
S1 = bytes.fromhex(
    "38e82da6cfdeb3b8af6055c7446f6b5bc36233b529a0e2a7d39111061cbc364bef886ca817c416f4c245e1d63f3d8e98"
    "284ef63ea5f90ddfd82b667a272ff17242d441c07367ac8bf7ad801fca2caa34d20beee95d9418f857ae08c513cd86b9"
    "ff7dc131f58a6ab1d120d7022204687107db9d9961bee659dd5190dc9aa3abd0810f471ae3ec8dbf967b5ca2a163234d"
    "c89e9c3a0c2eba6e9f5af292f34978cc15fb70757f351003646dc674d5b4ea097619fe4012e0bd05fa01f02a5ea95643"
    "8514899bb0e5487997fc1e82218c1b5f7754b21d254f0046ed5852eb7edac9fd3095653cb6e4bb7c0e50392632846993"
    "37e724a4cb530a87d94c838fce3b4ab7"
)
MASKS = (0xFC, 0xF3, 0xCF, 0x3F)
SS = [
    [sum((box[x] & MASKS[(i + turn) % 4]) << (8 * i) for i in range(4)) for x in range(256)]
    for turn, box in enumerate((S0, S1, S0, S1))
]
MASK32 = 0xFFFFFFFF


def g(x):
    return SS[0][x & 255] ^ SS[1][x >> 8 & 255] ^ SS[2][x >> 16 & 255] ^ SS[3][x >> 24]


def words(block):
    return [int.from_bytes(block[i : i + 4], "big") for i in range(0, 16, 4)]


def round_keys(key):
    a, b, c, d = words(key)
    constant = 0x9E3779B9
    keys = []
    for i in range(16):
        keys.append((g((a + c - constant) & MASK32), g((b - d + constant) & MASK32)))
        if i % 2 == 0:
            a, b = (a >> 8 | b << 24) & MASK32, (b >> 8 | a << 24) & MASK32
        else:
            c, d = (c << 8 | d >> 24) & MASK32, (d << 8 | c >> 24) & MASK32
        constant = (constant << 1 | constant >> 31) & MASK32
    return keys


def decrypt_block(keys, block):
    l0, l1, r0, r1 = words(block)
    for k0, k1 in reversed(keys):
        t0, t1 = r0 ^ k0, r1 ^ k1
        t1 = g(t1 ^ t0)
        t0 = g((t0 + t1) & MASK32)
        t1 = g((t1 + t0) & MASK32)
        t0 = (t0 + t1) & MASK32
        l0, l1, r0, r1 = r0, r1, l0 ^ t0, l1 ^ t1
    return b"".join(w.to_bytes(4, "big") for w in (r0, r1, l0, l1))


def decrypt_cbc(key, iv, data):
    keys = round_keys(key)
    plain = bytearray()
    for at in range(0, len(data), 16):
        block = data[at : at + 16]
        plain += bytes(x ^ y for x, y in zip(decrypt_block(keys, block), iv))
        iv = block
    return bytes(plain)


def unpad(data):
    count = data[-1]
    require(1 <= count <= 16 and not any(data[-count:-1]), "bad ANSI X9.23 padding")
    return data[:-count]


# ---- request checks ----


class Refused(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Refused(reason)


def form(request, *names):
    require(request.headers.get("content-type") == "application/x-www-form-urlencoded", "not a form")
    pairs = request.form()
    require([name for name, _ in pairs] == list(names), f"form fields {pairs}, expected {names}")
    return [value for _, value in pairs]


def empty_form(request):
    require(request.body == b"", "expected an empty body")


def at_stage(flow, *stages):
    require(flow.stage in stages, f"step out of order: at {flow.stage!r}, need one of {stages}")


def page(body):
    return wire.html(f"<!doctype html><html><body>{body}</body></html>")


def result(code, key="result_code", **more):
    return wire.as_json({key: code, **more})


def cookie(name, value):
    # Path=/auth keeps SSO cookies out of the saved KLMS session (on loopback
    # both services share one origin).
    return ("Set-Cookie", f"{name}={value}; Path=/auth; HttpOnly")


def store(state):
    if not hasattr(state, "sso"):
        state.sso = SimpleNamespace(flows={}, tickets={}, count=0, omit_key=False)
    return state.sso


def serial(state, prefix):
    sso = store(state)
    sso.count += 1
    return f"{prefix}-{sso.count}"


# ---- the login page and the password step ----


def login_view(request, state):
    expected = [("agt_id", AGENT_ID), ("agt_url", state.origin + "/"), ("add_param_url", state.origin + "/")]
    require(request.query == expected, f"login view query {request.query}")
    sid = serial(state, "sso")
    store(state).flows[sid] = SimpleNamespace(stage="start", key=None, user=None, answers=[])
    response = page('<form id="login"><input name="login_id"><input type="password" name="login_pwd"></form>')
    response.headers.append(cookie("sso_session", sid))
    return response


def login_init(flow, request, state):
    empty_form(request)
    at_stage(flow, "start")
    if store(state).omit_key:
        return wire.as_json({"result": True})
    flow.key = secrets.token_hex(48)
    return wire.as_json({"result_data": flow.key})


def user_data(flow, request):
    """The decrypted JSON object; each key from login/init works once."""
    require(flow.key is not None, "no unused login key")
    raw, flow.key = bytes.fromhex(flow.key), None
    (text,) = form(request, "user_data")
    data = bytes.fromhex(text)
    require(data and len(data) % 16 == 0, "user_data is not whole blocks")
    value = json.loads(unpad(decrypt_cbc(raw[:16], raw[32:48], data)))
    require(isinstance(value, dict), "user_data is not an object")
    return value


def strings(value, names):
    require(all(isinstance(value[name], str) for name in names), "user_data field is not a string")


def login_auth(flow, request, state):
    at_stage(flow, "start")
    value = user_data(flow, request)
    require(set(value) == {"agt_id", "device_cd", "linkUrl", "login_id", "login_pwd"}, f"fields {sorted(value)}")
    strings(value, ("agt_id", "linkUrl", "login_id", "login_pwd"))
    devices = value["device_cd"]
    require(isinstance(devices, list) and all(isinstance(d, str) for d in devices), "device_cd")
    require(value["agt_id"] == AGENT_ID and value["linkUrl"] == LINK_URL, "agent or link")
    user = value["login_id"]
    if value["login_pwd"] != PASSWORD or user not in PASSWORD_RESULT:
        return result("EAU001")
    flow.user = user
    code = PASSWORD_RESULT[user]
    if user == "device" and "trusted-device" in devices:
        code = "SS0001"
    flow.stage = {"SS0001": "authenticated", "SS0098": "second", "SS0099": "device"}.get(code, "refused")
    return result(code)


# ---- second factor ----


def second_view(flow, request, state):
    at_stage(flow, "second")
    require(form(request, "user_gubun", "linkUrl") == ["user", LINK_URL], "second view form")
    flow.stage = "choose"
    return page('<div class="second"><button>Send mail</button><button>Send SMS</button></div>')


def send_code(flow, request, state):
    at_stage(flow, "choose")
    empty_form(request)
    if flow.user == "nocode":
        return result(SEND_FAILURE[request.path.rsplit("/", 1)[1]], "errorCode")
    flow.stage = "code-sent"
    return result("SS0001", "errorCode")


def valid_code(flow, request, state):
    at_stage(flow, "code-sent")
    (code,) = form(request, "crtfc_no")
    require(len(code) == 6 and code.isdigit(), "code format")
    if code == "999999":
        return wire.html("unavailable", 503)
    if code != "123456":
        return result("E002" if code == "000000" else "E001")
    flow.stage = "authenticated"
    return result("SS0001")


# ---- device registration ----


def device_view(flow, request, state):
    at_stage(flow, "device")
    flow.stage = "device-page"
    return page(
        "<button onclick=\"post('/auth/kaist/user/device/ajaxRegist')\">Register</button>"
        "<script>function done() { location.href = '/auth/kaist/user/device/login'; }</script>"
    )


def device_register(flow, request, state):
    at_stage(flow, "device-page")
    empty_form(request)
    flow.stage = "registered"
    return result("SS0001", device_cd="trusted-device")


def device_login(flow, request, state):
    at_stage(flow, "registered")
    flow.stage = "linked"
    return to_klms(flow, state)


# ---- Easy Login ----


def easy_init(flow, request, state):
    at_stage(flow, "start")
    value = user_data(flow, request)
    require(set(value) == {"login_id", "agt_id"}, f"fields {sorted(value)}")
    strings(value, ("login_id", "agt_id"))
    require(value["agt_id"] == AGENT_ID, "agent")
    flow.user = value["login_id"]
    if flow.user not in EASY_ANSWERS:
        return result("ESY008")
    flow.answers = list(EASY_ANSWERS[flow.user])
    flow.stage = "easy"
    return result("SS0001")


def easy_challenge(flow, request, state):
    at_stage(flow, "easy")
    require(form(request, "linkUrl") == [LINK_URL], "challenge form")
    flow.stage = "polling"
    return page('<div class="auth_number"><div class="nember_wrap"><span>4</span><span>2</span></div><span class="sr-only">42</span></div>')


def easy_poll(flow, request, state):
    at_stage(flow, "polling")
    empty_form(request)
    code = flow.answers.pop(0)
    response = result(code)
    if code == "SS0001":
        flow.stage = "approved"
        response.headers.append(cookie("sso.cookie.device.1", "easy-device"))
    return response


def easy_policy(flow, request, state):
    at_stage(flow, "approved")
    devices = parse_qsl(request.body.decode(), keep_blank_values=True)
    require(all(name == "device" for name, _ in devices), "policy form")
    require(("device", "easy-device") in devices, "the device from the approval was not sent")
    flow.stage = "authenticated"
    return result("SS0001")


# ---- link and handoff ----


def link(flow, request, state):
    at_stage(flow, "authenticated")
    expected = [AGENT_ID, state.origin, state.origin + "/", LINK_URL]
    require(form(request, "agt_id", "agt_url", "add_param_url", "linkUrl") == expected, "link form")
    flow.stage = "linked"
    if flow.user == "foreign":
        return wire.redirect("http://foreign.invalid/login/ssologin.php?ticket=stolen")
    if flow.user == "form" and state.origin != state.sso_origin:
        ticket = serial(state, "ticket")
        store(state).tickets[ticket] = flow.user
        return page(f'<form method="post" action="{state.origin}/login/ssologin.php"><input type="hidden" name="ticket" value="{ticket}"></form>')
    return to_klms(flow, state)


def to_klms(flow, state):
    ticket = serial(state, "ticket")
    store(state).tickets[ticket] = flow.user
    return wire.redirect(f"{state.origin}/login/ssologin.php?ticket={ticket}")


def handoff(request, state):
    """Where the link step lands: the only response that sets MoodleSession."""
    user = store(state).tickets.pop(request.arg("ticket") or dict(request.form()).get("ticket"), None)
    require(user is not None, "bad or reused ticket")
    value = serial(state, "moodle")
    state.sessions[value] = {"sesskey": serial(state, "sesskey"), "user": user}
    response = page("Signed in")
    response.headers.append(("Set-Cookie", f"MoodleSession={value}; Path=/; HttpOnly"))
    return response


# ---- dispatch ----

# (method, path) -> (step, sent with X-Requested-With)
STEPS = {
    ("POST", "/auth/user/login/init"): (login_init, True),
    ("POST", "/auth/user/login/auth"): (login_auth, True),
    ("POST", "/auth/kaist/user/login/second/view"): (second_view, False),
    ("POST", "/auth/kaist/user/login/second/ajaxSendMail"): (send_code, True),
    ("POST", "/auth/kaist/user/login/second/ajaxSendSms"): (send_code, True),
    ("POST", "/auth/kaist/user/login/second/ajaxValidCrtfcNo"): (valid_code, True),
    ("GET", "/auth/kaist/user/device/view"): (device_view, False),
    ("POST", "/auth/kaist/user/device/ajaxRegist"): (device_register, True),
    ("GET", "/auth/kaist/user/device/login"): (device_login, False),
    ("POST", "/auth/twofactor/mfa/init"): (easy_init, True),
    ("POST", "/auth/twofactor/mfa/login2Factor"): (easy_challenge, False),
    ("POST", "/auth/twofactor/mfa/auth"): (easy_poll, True),
    ("POST", "/auth/kaist/user/login/check/policy"): (easy_policy, True),
    ("POST", "/auth/user/login/link"): (link, False),
}


def route(request, state):
    at = (request.method, request.path)
    if at == ("GET", "/__sso/omit-key"):
        store(state).omit_key = True
        return wire.as_json(True)
    if at == ("GET", "/auth/kaist/user/login/view"):
        return login_view(request, state)
    if request.path != "/login/ssologin.php" and at not in STEPS:
        return None
    require((request.headers.get("referer") or "").startswith(state.sso_origin + "/auth/"), "referer")
    if request.method == "POST":
        require(request.headers.get("origin") == state.sso_origin, "origin")
    if at not in STEPS:
        return handoff(request, state)
    step, ajax = STEPS[at]
    require(request.headers.get("x-requested-with") == ("XMLHttpRequest" if ajax else None), "X-Requested-With")
    flow = store(state).flows.get(request.cookies().get("sso_session"))
    require(flow is not None, "no SSO session cookie")
    return step(flow, request, state)


def handle(request, state):
    try:
        return route(request, state)
    except (Refused, ValueError) as error:
        print(f"sso refused {request.method} {request.path}: {error}", file=sys.stderr, flush=True)
        return wire.html("refused", 400)
