"""Refuse every outbound network connection from Python in this container.

Loaded into every Python process through egress_guard.pth in site-packages
when BLOCK_EGRESS=true (the image default). The servers only ever answer
incoming requests and every model is baked into the image, so nothing here
has a reason to connect out. Whatever library tries anyway (telemetry,
update checks, analytics, a forgotten download) gets an error instead of a
connection, and the attempted host name is logged once - the host, never
any payload.

Allowed: loopback (127.0.0.0/8, ::1, localhost) and Unix sockets, plus
listening sockets (bind/accept are not touched). Name lookups of anything
else are refused too, so not even a DNS query leaves the container.

This covers Python code only. GigaAM itself would download its checkpoints
from Sber's CDN on a cache miss; here every file is in the image, so such an
attempt is a bug and fails loudly. start.sh adds a kernel firewall on top
where the platform allows it.
"""
import ipaddress
import os
import socket
import sys

_LOCAL_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback", ""}
_reported = set()


def _is_local(host):
    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", "ignore")
    h = str(host).strip("[]").split("%")[0].lower()
    if h in _LOCAL_NAMES:
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_unspecified


def _deny(host):
    if host not in _reported:
        _reported.add(host)
        print("[egress] blocked outbound connection to %s" % (host,), file=sys.stderr, flush=True)
    raise OSError(101, "outbound network is disabled in this container (BLOCK_EGRESS)")


def _install():
    orig_getaddrinfo = socket.getaddrinfo

    def getaddrinfo(host, *args, **kwargs):
        if not _is_local(host):
            _deny(host)
        return orig_getaddrinfo(host, *args, **kwargs)

    socket.getaddrinfo = getaddrinfo

    for name in ("connect", "connect_ex"):
        orig = getattr(socket.socket, name)

        def guarded(self, address, _orig=orig):
            if self.family in (socket.AF_INET, socket.AF_INET6) and not _is_local(address[0]):
                _deny(address[0])
            return _orig(self, address)

        setattr(socket.socket, name, guarded)


if os.environ.get("BLOCK_EGRESS", "false").lower() == "true":
    _install()


if __name__ == "__main__":
    # Build-time self-test: python -m egress_guard with BLOCK_EGRESS=true.
    # The .pth file has already installed the guard by the time this runs.
    try:
        socket.getaddrinfo("example.com", 443)
    except OSError as e:
        if "BLOCK_EGRESS" in str(e):
            print("[egress] guard active")
            sys.exit(0)
        raise
    sys.exit("[egress] guard NOT active: example.com resolved")
