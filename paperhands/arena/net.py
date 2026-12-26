"""Small HTTP helpers. fetch_public() is the only one that takes URLs chosen by
a model, so it refuses anything that is not on the public internet."""
import gzip, http.client, ipaddress, json, os, socket, ssl, threading, time
import urllib.error, urllib.parse, urllib.request

import certifi

UA = "Mozilla/5.0 (compatible; paperhands/1.0)"
CTX = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or certifi.where())
_locks, _last = {}, {}
_guard = threading.Lock()


def _throttle(host, gap):
    with _guard:
        lock = _locks.setdefault(host, threading.Lock())
    with lock:
        wait = _last.get(host, 0) + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.monotonic()


def get(url, params=None, headers=None, data=None, gap=0.2, tries=4, timeout=20):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    host = urllib.parse.urlsplit(url).hostname
    for i in range(tries):
        _throttle(host, gap)
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                body = r.read()
                return gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or i == tries - 1:
                raise
            time.sleep(min(60, 5 * 3 ** i))
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException):
            if i == tries - 1:
                raise
            time.sleep(2 ** i)


def get_json(url, **kw):
    return json.loads(get(url, **kw))


def public_ip(host):
    ips = {i[4][0] for i in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    for ip in ips:
        a = ipaddress.ip_address(ip)
        a = getattr(a, "ipv4_mapped", None) or a
        if not a.is_global or a.is_multicast:
            raise ValueError("that address is not on the public internet")
    return sorted(ips, key=lambda x: ":" in x)[0]


def fetch_public(url, limit=1_500_000, hops=4):
    """GET a model-chosen URL. Resolves once, checks the address, then connects
    to that exact address, so DNS cannot change its answer in between."""
    for _ in range(hops):
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.port not in (None, 80, 443):
            raise ValueError("only ordinary http(s) pages are supported")
        ip = public_ip(u.hostname)
        port = u.port or (443 if u.scheme == "https" else 80)
        path = urllib.parse.quote(u.path or "/", safe="/%:@!$&'()*+,;=~-._") + (f"?{u.query}" if u.query else "")
        sock = socket.create_connection((ip, port), timeout=15)
        try:
            if u.scheme == "https":
                sock = CTX.wrap_socket(sock, server_hostname=u.hostname)
            c = http.client.HTTPConnection(u.hostname, port, timeout=15)
            c.sock = sock
            c.request("GET", path, headers={"User-Agent": UA, "Accept": "text/html,text/plain,application/json",
                                            "Accept-Encoding": "identity", "Connection": "close"})
            r = c.getresponse()
            if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                url = urllib.parse.urljoin(url, r.getheader("Location"))
                continue
            if r.status != 200:
                raise ValueError(f"the site answered HTTP {r.status}")
            kind = r.getheader("Content-Type", "")
            if not any(t in kind for t in ("text/", "json", "xml")):
                raise ValueError(f"unsupported content type {kind or 'unknown'}")
            return r.read(limit).decode("utf-8", "replace"), kind
        finally:
            sock.close()
    raise ValueError("too many redirects")
