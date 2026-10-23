"""WebAuthn (passkeys): what a server needs to register and check them, with the standard library only.

A passkey is a key pair kept on a phone or computer and unlocked by a fingerprint, face or PIN. The
server keeps the public half. To sign in it sends a random challenge; the device signs it (with
the page's address mixed in, so a look-alike site can't use it) and the server checks the signature.

Supported: ES256 (ECDSA P-256, what phones and security keys use) and RS256 (Windows Hello).
Attestation is not asked for ("none"): we only need the key, not who made the device.
"""
import base64
import hashlib
import json
import struct

ALG_ES256, ALG_RS256 = -7, -257
ALGS = (ALG_ES256, ALG_RS256)
FLAG_UP, FLAG_UV, FLAG_AT = 0x01, 0x04, 0x40


class WebAuthnError(ValueError):
    pass


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text):
    try:
        return base64.urlsafe_b64decode(str(text) + "=" * (-len(str(text)) % 4))
    except Exception:
        raise WebAuthnError("bad encoding")


# ---------------------------------------------------------------- CBOR (the parts WebAuthn uses)
def cbor(data, pos=0, depth=0):
    """Decode one CBOR item at `pos`: (value, position after it)."""
    if depth > 8 or pos >= len(data):
        raise WebAuthnError("bad CBOR")
    head = data[pos]
    major, info = head >> 5, head & 31
    pos += 1
    if info < 24:
        arg = info
    elif info in (24, 25, 26, 27):
        n = 1 << (info - 24)
        if pos + n > len(data):
            raise WebAuthnError("bad CBOR")
        arg = int.from_bytes(data[pos:pos + n], "big")
        pos += n
    else:
        raise WebAuthnError("unsupported CBOR")
    if major == 0:
        return arg, pos
    if major == 1:
        return -1 - arg, pos
    if major in (2, 3):
        if pos + arg > len(data):
            raise WebAuthnError("bad CBOR")
        raw = data[pos:pos + arg]
        return (raw if major == 2 else raw.decode("utf-8", "replace")), pos + arg
    if major == 4:
        if arg > 64:
            raise WebAuthnError("bad CBOR")
        out = []
        for _ in range(arg):
            v, pos = cbor(data, pos, depth + 1)
            out.append(v)
        return out, pos
    if major == 5:
        if arg > 64:
            raise WebAuthnError("bad CBOR")
        out = {}
        for _ in range(arg):
            k, pos = cbor(data, pos, depth + 1)
            v, pos = cbor(data, pos, depth + 1)
            out[k] = v
        return out, pos
    if major == 6:
        return cbor(data, pos, depth + 1)
    if major == 7 and info in (20, 21, 22):
        return {20: False, 21: True, 22: None}[info], pos
    raise WebAuthnError("unsupported CBOR")


# ---------------------------------------------------------------- P-256 ECDSA verify
_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_A = _P - 3
_G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
      0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)
_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B


def _add(p, q):
    if p is None:
        return q
    if q is None:
        return p
    (x1, y1), (x2, y2) = p, q
    if x1 == x2:
        if (y1 + y2) % _P == 0:
            return None
        m = (3 * x1 * x1 + _A) * pow(2 * y1, -1, _P) % _P
    else:
        m = (y2 - y1) * pow(x2 - x1, -1, _P) % _P
    x3 = (m * m - x1 - x2) % _P
    return x3, (m * (x1 - x3) - y1) % _P


def _mul(k, p):
    out = None
    while k:
        if k & 1:
            out = _add(out, p)
        p = _add(p, p)
        k >>= 1
    return out


def _der_ecdsa(sig):
    """DER SEQUENCE { INTEGER r, INTEGER s } -> (r, s)."""
    try:
        if sig[0] != 0x30:
            raise ValueError
        i = 2 if sig[1] < 0x80 else 2 + (sig[1] & 0x7F)
        out = []
        for _ in range(2):
            if sig[i] != 0x02:
                raise ValueError
            n = sig[i + 1]
            out.append(int.from_bytes(sig[i + 2:i + 2 + n], "big"))
            i += 2 + n
        return out
    except (IndexError, ValueError):
        raise WebAuthnError("bad signature")


def verify_es256(x, y, message, sig):
    if not (0 < x < _P and 0 < y < _P) or (y * y - (x * x * x + _A * x + _B)) % _P:
        raise WebAuthnError("bad public key")
    r, s = _der_ecdsa(sig)
    if not (0 < r < _N and 0 < s < _N):
        return False
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    w = pow(s, -1, _N)
    pt = _add(_mul(z * w % _N, _G), _mul(r * w % _N, (x, y)))
    return pt is not None and pt[0] % _N == r


_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def verify_rs256(n, e, message, sig):
    k = (n.bit_length() + 7) // 8
    if len(sig) != k or n.bit_length() < 2000:
        return False
    em = pow(int.from_bytes(sig, "big"), e, n).to_bytes(k, "big")
    want = b"\x00\x01" + b"\xff" * (k - len(_SHA256_PREFIX) - 32 - 3) + b"\x00" + _SHA256_PREFIX + hashlib.sha256(message).digest()
    return em == want


def verify_signature(cose_key, message, sig):
    """Does `sig` sign `message` with this COSE public key?"""
    alg = cose_key.get(3)
    if alg == ALG_ES256 and cose_key.get(1) == 2 and cose_key.get(-1) == 1:
        x, y = cose_key.get(-2), cose_key.get(-3)
        if not (isinstance(x, bytes) and isinstance(y, bytes) and len(x) == len(y) == 32):
            raise WebAuthnError("bad public key")
        return verify_es256(int.from_bytes(x, "big"), int.from_bytes(y, "big"), message, sig)
    if alg == ALG_RS256 and cose_key.get(1) == 3:
        n, e = cose_key.get(-1), cose_key.get(-2)
        if not (isinstance(n, bytes) and isinstance(e, bytes)):
            raise WebAuthnError("bad public key")
        return verify_rs256(int.from_bytes(n, "big"), int.from_bytes(e, "big"), message, sig)
    raise WebAuthnError("this kind of key isn't supported")


# ---------------------------------------------------------------- the checks
def client_data(raw, kind, challenge, origins):
    """clientDataJSON: it must be for this step, this challenge and one of our addresses."""
    try:
        cd = json.loads(raw.decode("utf-8"))
    except Exception:
        raise WebAuthnError("bad client data")
    if not isinstance(cd, dict) or cd.get("type") != kind:
        raise WebAuthnError("wrong kind of request")
    if cd.get("challenge") != challenge:
        raise WebAuthnError("wrong challenge")
    if cd.get("origin") not in origins:
        raise WebAuthnError("this passkey is for another address")
    return cd


def auth_data(data, rp_id, need_uv=True, attested=False):
    """authenticatorData -> {flags, count, cred_id, key (COSE dict), key_raw}."""
    if len(data) < 37:
        raise WebAuthnError("bad authenticator data")
    if data[:32] != hashlib.sha256(rp_id.encode()).digest():
        raise WebAuthnError("this passkey is for another site")
    flags = data[32]
    count = struct.unpack(">I", data[33:37])[0]
    if not flags & FLAG_UP:
        raise WebAuthnError("the device didn't confirm you were there")
    if need_uv and not flags & FLAG_UV:
        raise WebAuthnError("the device didn't check it was you (fingerprint, face or PIN)")
    out = {"flags": flags, "count": count}
    if attested:
        if not flags & FLAG_AT or len(data) < 55:
            raise WebAuthnError("no key in the answer")
        n = struct.unpack(">H", data[53:55])[0]
        if n < 16 or n > 1023 or 55 + n > len(data):
            raise WebAuthnError("bad credential id")
        out["cred_id"] = data[55:55 + n]
        key, end = cbor(data, 55 + n)
        if not isinstance(key, dict):
            raise WebAuthnError("bad public key")
        out["key"], out["key_raw"] = key, data[55 + n:end]
    return out


def check_registration(resp, challenge, origins, rp_id):
    """The browser's registration answer -> (credential id, COSE key bytes, alg, sign count)."""
    client_data(unb64u(resp.get("clientDataJSON")), "webauthn.create", challenge, origins)
    att, _ = cbor(unb64u(resp.get("attestationObject")))
    if not isinstance(att, dict) or not isinstance(att.get("authData"), bytes):
        raise WebAuthnError("bad answer")
    ad = auth_data(att["authData"], rp_id, need_uv=True, attested=True)
    if ad["key"].get(3) not in ALGS:
        raise WebAuthnError("this kind of key isn't supported")
    return ad["cred_id"], ad["key_raw"], ad["key"][3], ad["count"]


def check_assertion(resp, challenge, origins, rp_id, key_raw):
    """A sign-in answer against the stored key -> the new sign count."""
    raw_cd = unb64u(resp.get("clientDataJSON"))
    client_data(raw_cd, "webauthn.get", challenge, origins)
    ad_raw = unb64u(resp.get("authenticatorData"))
    ad = auth_data(ad_raw, rp_id, need_uv=True)
    key, _ = cbor(key_raw)
    if not isinstance(key, dict):
        raise WebAuthnError("bad stored key")
    if not verify_signature(key, ad_raw + hashlib.sha256(raw_cd).digest(), unb64u(resp.get("signature"))):
        raise WebAuthnError("the signature doesn't match")
    return ad["count"]
