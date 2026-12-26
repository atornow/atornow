"""OpenTimestamps: free, public proof that a hash existed at a point in time.
The .ots files work with the standard `ots` client (ots upgrade / ots verify)."""
from . import net

HEADER = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94\x01\x08"   # v1, sha256
CALENDARS = {"alice": "https://a.pool.opentimestamps.org", "bob": "https://b.pool.opentimestamps.org", "finney": "https://finney.calendar.eternitywall.com"}


def stamp(digest_hex):
    """{calendar: .ots bytes}. Raises if no calendar answered."""
    d, out, err = bytes.fromhex(digest_hex), {}, None
    for name, url in CALENDARS.items():
        try:
            body = net.get(url + "/digest", data=d, tries=2, headers={"Accept": "application/vnd.opentimestamps.v1",
                                                                     "Content-Type": "application/x-www-form-urlencoded"})
            out[name] = HEADER + d + body
        except Exception as e:
            err = e
    if not out:
        raise RuntimeError(f"no timestamp server answered: {err}")
    return out
