"""Shared public URL validation and domain helpers for company tools."""

import ipaddress
import socket
from urllib.parse import urlsplit

import tldextract


# Use the bundled public suffix list: no extra network requests or disk cache.
EXTRACT = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)
REDIRECT_CODES = {301, 302, 303, 307, 308}


def domain_for(url):
    """Return the registrable domain, including multi-label public suffixes."""
    host = urlsplit(url).hostname
    if not host:
        raise ValueError("URL has no hostname")
    host = host.rstrip(".").encode("idna").decode("ascii").lower()
    parts = EXTRACT(host)
    if not parts.suffix or not parts.domain:
        raise ValueError("URL must have a publicly registrable domain")
    return parts.top_domain_under_public_suffix


def validate_public_url(url):
    """Reject credentials, unsupported protocols and non-public destinations."""
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only absolute HTTP/HTTPS URLs are supported")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing credentials are not supported")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    addresses = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("Destination must resolve only to public IP addresses")

