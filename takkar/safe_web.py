"""Send a request to an address we do not trust.

Only HTTPS, only public internet addresses, no redirects, and limits on time and size. The name is
looked up once and we connect to exactly the address we checked, so it cannot change in between.
"""
import http.client
import ipaddress
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit


class BlockedAddress(ValueError):
    """We refuse to call this address."""


class WebError(Exception):
    """The other server failed. The message never includes what it sent, which could hold a secret."""


def is_public(ip):
    ip = ipaddress.ip_address(ip)
    if ip.version == 6:      # an IPv6 address can hide an IPv4 one
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo and ip.teredo[1])
        if not inner and ip in ipaddress.ip_network("64:ff9b::/96"):
            inner = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if inner and not is_public(inner):
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def _look_up(host, port, seconds):
    found = []

    def look():
        try:
            found.extend(info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except (OSError, UnicodeError):
            pass
    worker = threading.Thread(target=look, daemon=True)
    worker.start()
    worker.join(seconds)
    if not found:
        raise WebError("the address name could not be found")
    return list(found)


def check_address(url, allow_local=False, seconds=10):
    """Return (parts of the address, ip to use), or raise BlockedAddress. Local is for our own tests only."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError as error:
        raise BlockedAddress(f"not a valid address: {error}") from error
    if parts.scheme not in ("https", "http") or not host:
        raise BlockedAddress("the address must start with https://")
    if parts.username or parts.password:
        raise BlockedAddress("the address must not contain a user name or password")
    if parts.scheme == "http" and not allow_local:
        raise BlockedAddress("only https addresses are allowed")
    ips = _look_up(host, port or parts.scheme, seconds)
    if allow_local and all(ipaddress.ip_address(ip.split("%")[0]).is_loopback for ip in ips):
        return parts, ips[0]
    if parts.scheme != "https":
        raise BlockedAddress("only https addresses are allowed")
    if port not in (None, 443):
        raise BlockedAddress("only the normal https port, 443, is allowed")
    if not all(is_public(ip.split("%")[0]) for ip in ips):
        raise BlockedAddress("the address leads to a private or local network")
    return parts, ips[0]


def post(url, body, headers, seconds=60, max_bytes=200_000, allow_local=False):
    """Send bytes and return the reply as bytes. `seconds` limits the whole exchange."""
    return _exchange("POST", url, body, headers, seconds, max_bytes, allow_local)


def get(url, seconds=15, max_bytes=2_000, allow_local=False):
    """Read a small file, with the same limits."""
    return _exchange("GET", url, None, {}, seconds, max_bytes, allow_local)


def get_header(url, name, seconds=15, allow_local=False):
    """Read one header of the reply to a GET, whatever its status. The reply itself is not read."""
    return _exchange("GET", url, None, {}, seconds, 0, allow_local, header=name)


def _exchange(method, url, body, headers, seconds, max_bytes, allow_local, header=None):
    ends = time.monotonic() + seconds
    parts, ip = check_address(url, allow_local, min(10, seconds))
    port = parts.port or (443 if parts.scheme == "https" else 80)
    timer = None
    connection = http.client.HTTPConnection(parts.hostname, port)
    try:
        sock = socket.create_connection((ip, port), timeout=max(0.1, ends - time.monotonic()))
        connection.sock = sock
        # A slow server could send one byte at a time forever, so a clock closes the line.
        timer = threading.Timer(max(0.1, ends - time.monotonic()), _hang_up, [sock])
        timer.daemon = True
        timer.start()
        if parts.scheme == "https":
            connection.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=parts.hostname)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        connection.request(method, path, body, {**headers, "Accept-Encoding": "identity"})
        response = connection.getresponse()
        if header:
            return response.getheader(header)
        if 300 <= response.status < 400:
            raise WebError(f"HTTP {response.status}: redirects are not followed. Use the final address")
        if response.status != 200:
            raise WebError(f"HTTP {response.status}")
        data = response.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise WebError(f"the reply is larger than {max_bytes} bytes")
        if time.monotonic() >= ends:
            raise WebError(f"no full reply in {seconds} seconds")
        return data
    except ssl.SSLCertVerificationError as error:      # this reason is written by our own computer
        raise WebError(f"we could not accept its certificate: {error.verify_message}") from error
    except ssl.SSLError as error:
        raise WebError("no secure connection" if time.monotonic() < ends else f"no full reply in {seconds} seconds") from error
    except (OSError, http.client.HTTPException) as error:
        late = time.monotonic() >= ends or isinstance(error, TimeoutError)
        raise WebError(f"no full reply in {seconds} seconds" if late else f"connection failed ({type(error).__name__})") from error
    finally:
        if timer:
            timer.cancel()
        connection.close()


def _hang_up(sock):
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except OSError:
        pass
