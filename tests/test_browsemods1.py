"""BROWSEMODS1: Browse Mods turns raw network/HTTP/JSON exceptions into plain reasons."""
import io, json, socket, ssl, urllib.error

from d5lib.modindex import friendly_error


def _http(code):
    return urllib.error.HTTPError("https://raw.githubusercontent.com/x/index.json", code, "x", {}, io.BytesIO(b""))


def test_each_failure_gets_a_plain_reason_not_the_raw_text():
    cases = {
        "connection": urllib.error.URLError(socket.gaierror(8, "nodename nor servname provided")),
        "certificate": urllib.error.URLError(ssl.SSLCertVerificationError(1, "CERTIFICATE_VERIFY_FAILED")),
        "timeout": socket.timeout("timed out"),
        "limit": _http(403),
        "not found": _http(404),
        "damaged": json.JSONDecodeError("Expecting value", "", 0),
    }
    seen = {}
    for kind, exc in cases.items():
        msg = friendly_error(exc)
        assert isinstance(msg, str) and msg.strip(), kind
        lead = msg.split("(")[0]          # the plain reason; raw detail may follow in brackets for bug reports
        assert lead.strip() and "Errno" not in lead and "VERIFY_FAILED" not in lead and "Expecting" not in lead, (kind, msg)
        seen[kind] = msg
    assert len(set(seen.values())) == len(seen), seen   # every failure reads differently
