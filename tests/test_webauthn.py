"""server/webauthn.py against an independent implementation (the `cryptography` package signs, we verify)."""
import hashlib
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import webauthn as w  # noqa: E402

crypto = pytest.importorskip("cryptography")
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa  # noqa: E402

RP = "encore.example.ts.net"
ORIGIN = "https://" + RP


def cbor_enc(v):
    def head(major, n):
        if n < 24:
            return bytes([major << 5 | n])
        for info, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
            if n < 1 << (8 * size):
                return bytes([major << 5 | info]) + n.to_bytes(size, "big")
    if isinstance(v, bool):
        return b"\xf5" if v else b"\xf4"
    if isinstance(v, int):
        return head(0, v) if v >= 0 else head(1, -1 - v)
    if isinstance(v, bytes):
        return head(2, len(v)) + v
    if isinstance(v, str):
        return head(3, len(v.encode())) + v.encode()
    if isinstance(v, list):
        return head(4, len(v)) + b"".join(cbor_enc(x) for x in v)
    if isinstance(v, dict):
        return head(5, len(v)) + b"".join(cbor_enc(k) + cbor_enc(x) for k, x in v.items())
    raise TypeError(v)


def cose_es256(pub):
    n = pub.public_numbers()
    return {1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")}


def reg_response(key_cose, cred_id=b"c" * 32, challenge="chal", flags=0x45, rp=RP, origin=ORIGIN):
    cd = ('{"type":"webauthn.create","challenge":"%s","origin":"%s"}' % (challenge, origin)).encode()
    ad = hashlib.sha256(rp.encode()).digest() + bytes([flags]) + struct.pack(">I", 0) + b"\0" * 16 \
        + struct.pack(">H", len(cred_id)) + cred_id + cbor_enc(key_cose)
    return {"clientDataJSON": w.b64u(cd), "attestationObject": w.b64u(cbor_enc({"fmt": "none", "attStmt": {}, "authData": ad}))}


def assertion(priv, hash_alg, challenge="chal", count=5, flags=0x05, rp=RP, origin=ORIGIN, sign=None):
    cd = ('{"type":"webauthn.get","challenge":"%s","origin":"%s"}' % (challenge, origin)).encode()
    ad = hashlib.sha256(rp.encode()).digest() + bytes([flags]) + struct.pack(">I", count)
    msg = ad + hashlib.sha256(cd).digest()
    sig = sign(msg) if sign else priv.sign(msg, hash_alg)
    return {"clientDataJSON": w.b64u(cd), "authenticatorData": w.b64u(ad), "signature": w.b64u(sig)}


def test_cbor_roundtrip():
    v = {1: 2, 3: -7, -1: b"\x01\x02", "a": [1, -1000, "x", True, None] if False else [1, -1000, "x", True]}
    assert w.cbor(cbor_enc(v))[0] == v


def test_es256_register_and_sign_in():
    priv = ec.generate_private_key(ec.SECP256R1())
    cose = cose_es256(priv.public_key())
    cred_id, key_raw, alg, count = w.check_registration(reg_response(cose), "chal", {ORIGIN}, RP)
    assert cred_id == b"c" * 32 and alg == -7 and count == 0
    assert w.check_assertion(assertion(priv, ec.ECDSA(hashes.SHA256())), "chal", {ORIGIN}, RP, key_raw) == 5


def test_es256_many_keys():
    for _ in range(5):
        priv = ec.generate_private_key(ec.SECP256R1())
        raw = cbor_enc(cose_es256(priv.public_key()))
        assert w.check_assertion(assertion(priv, ec.ECDSA(hashes.SHA256())), "chal", {ORIGIN}, RP, raw) == 5


def test_rs256():
    priv = rsa.generate_private_key(65537, 2048)
    n = priv.public_key().public_numbers()
    cose = {1: 3, 3: -257, -1: n.n.to_bytes(256, "big"), -2: n.e.to_bytes(3, "big")}
    _, raw, alg, _ = w.check_registration(reg_response(cose), "chal", {ORIGIN}, RP)
    assert alg == -257
    sign = lambda m: priv.sign(m, padding.PKCS1v15(), hashes.SHA256())  # noqa: E731
    assert w.check_assertion(assertion(priv, None, sign=sign), "chal", {ORIGIN}, RP, raw) == 5


@pytest.mark.parametrize("what", ["challenge", "origin", "rp", "uv", "up", "sig", "type"])
def test_rejects(what):
    priv = ec.generate_private_key(ec.SECP256R1())
    raw = cbor_enc(cose_es256(priv.public_key()))
    h = ec.ECDSA(hashes.SHA256())
    kw = {"challenge": dict(challenge="other"), "origin": dict(origin="https://evil.example"), "rp": dict(rp="evil.example"),
          "uv": dict(flags=0x01), "up": dict(flags=0x04), "sig": {}, "type": {}}[what]
    resp = assertion(priv, h, **kw)
    if what == "sig":   # another key signed it
        resp = assertion(ec.generate_private_key(ec.SECP256R1()), h)
    if what == "type":
        cd = w.unb64u(resp["clientDataJSON"]).replace(b"webauthn.get", b"webauthn.create")
        resp["clientDataJSON"] = w.b64u(cd)
    with pytest.raises(w.WebAuthnError):
        w.check_assertion(resp, "chal", {ORIGIN}, RP, raw)


def test_registration_needs_user_verification_and_a_key():
    priv = ec.generate_private_key(ec.SECP256R1())
    cose = cose_es256(priv.public_key())
    with pytest.raises(w.WebAuthnError):
        w.check_registration(reg_response(cose, flags=0x41), "chal", {ORIGIN}, RP)   # no UV
    with pytest.raises(w.WebAuthnError):
        w.check_registration(reg_response({**cose, 3: -8}), "chal", {ORIGIN}, RP)   # EdDSA: not offered
    with pytest.raises(w.WebAuthnError):
        w.cbor(b"\x5f")   # indefinite lengths
    with pytest.raises(w.WebAuthnError):
        w.cbor(b"\x9b" + b"\xff" * 8)   # huge array


def test_android_origin():
    """An Android app's answer names the app by its certificate: accepted when the server knows that certificate."""
    app = "android:apk-key-hash:" + w.b64u(hashlib.sha256(b"cert").digest())
    priv = ec.generate_private_key(ec.SECP256R1())
    raw = cbor_enc(cose_es256(priv.public_key()))
    resp = assertion(priv, ec.ECDSA(hashes.SHA256()), origin=app)
    assert w.check_assertion(resp, "chal", {ORIGIN, app}, RP, raw) == 5
    with pytest.raises(w.WebAuthnError):
        w.check_assertion(resp, "chal", {ORIGIN}, RP, raw)   # a certificate nobody listed
