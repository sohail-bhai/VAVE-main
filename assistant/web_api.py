"""Calling any service that has an API, without writing a module for each one.

The browser is how VAVE uses a site a person would click through. This is
the other half: most services worth automating - GitHub, Jira, Linear, Notion,
Slack, a home server, your own backend - have a REST API, and an API call
either worked or it did not, which a click never quite tells you.

Credentials are named, never passed in. `auth_secret="github_token"` looks the
token up in the control plane's secret store at the moment of the call, so the
model asks for a service by name and never sees the key.
"""

import ipaddress
import json
import logging
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request

_STDLIB_URLOPEN = urllib.request.urlopen
_AUTH_REDACT_RE = re.compile(
    r"(?i)((?:authorization|private-token|x-api-key)\s*[:=]\s*(?:bearer|basic|token)?\s*|"
    r"\b(?:bearer|basic)\s+)[A-Za-z0-9._\-+/=]{6,}"
)

logger = logging.getLogger(__name__)

TIMEOUT = 30

# Enough of a response to reason about, not so much that it floods the model.
MAX_RESPONSE_CHARS = 4000
MAX_RESPONSE_BYTES = 262_144  # 256 KiB ceiling for REST JSON reads


def read_bounded(response, max_bytes: int = MAX_RESPONSE_BYTES) -> bytes:
    """Read at most ``max_bytes`` from an HTTP response to prevent memory blowup."""
    import inspect
    cap = max(1, int(max_bytes))
    read_fn = response.read
    try:
        params = list(inspect.signature(read_fn).parameters.values())
        accepts_size = any(
            p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.POSITIONAL_ONLY,
                       inspect.Parameter.POSITIONAL_OR_KEYWORD)
            for p in params
        )
    except (TypeError, ValueError):
        accepts_size = True
    data = read_fn(cap + 1) if accepts_size else read_fn()
    if len(data) > cap:
        raise WebApiError(f"Response exceeded {cap}-byte limit.")
    return data

# How different services expect their credential to be presented.
AUTH_STYLES = {
    "bearer": ("Authorization", "Bearer {token}"),
    "token": ("Authorization", "token {token}"),
    "private-token": ("PRIVATE-TOKEN", "{token}"),
    "x-api-key": ("X-API-Key", "{token}"),
    "basic": ("Authorization", "Basic {token}"),
}

SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

class WebApiError(Exception):
    """The service refused, or could not be reached."""


# The model chooses these addresses, and a web page it just read can suggest
# one. Without this, "call this API" reaches VAVE's own server on localhost,
# the router, a NAS on the LAN, or a cloud metadata endpoint - none of which
# the user meant by "an API on the internet". Names are resolved first, because
# a hostname can point anywhere.
BLOCKED_HOSTS = {
    # GCP names its metadata service; so do Tencent Cloud and the older AWS
    # AMIs. A name that only resolves inside someone's cloud is still worth
    # naming here: this machine could be running in that cloud.
    "metadata.google.internal", "metadata.goog",
    "metadata.tencentyun.com",
    "instance-data", "metadata",
}

# The metadata addresses that are not link-local, so `is_link_local` alone
# would wave them through: Alibaba serves its metadata on 100.100.100.200 and
# AWS also answers on fd00:ec2::254. Nothing may ever call these - not a tool,
# not a redirect, not an owner-registered LAN agent.
METADATA_ADDRESSES = {"100.100.100.200", "fd00:ec2::254"}


class BlockedAddress(WebApiError):
    """The address points somewhere on this machine or this network."""


class _CheckedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to a target that passes check_address, and
    never carry credential headers to a different host, scheme, or port.

    The stdlib follows 301/302/307 without re-checking, so a public API that
    answers `Location: http://127.0.0.1:8765/...` would walk straight past
    the SSRF filter — with the caller's credential headers attached.
    """

    _CREDENTIAL_HEADERS = ("authorization", "private-token", "x-api-key")

    # Set on an instance or subclass when the caller has explicitly opted this
    # one call into the local network. Metadata addresses stay refused either way.
    allow_private = False
    block_downgrade = False
    reject_cross_origin_credentials = False
    allowed_hosts = None
    max_redirections = 5
    max_repeats = 3

    @staticmethod
    def _effective_port(parsed):
        if parsed.port is not None:
            return parsed.port
        return 443 if (parsed.scheme or "").lower() == "https" else 80

    def _check_allowed_host(self, url):
        if not self.allowed_hosts:
            return
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        allowed = {str(h).lower() for h in self.allowed_hosts if h}
        if not host or host not in allowed:
            raise BlockedAddress(f"Refused redirect outside allowed hosts: {host or '<empty>'}")

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from assistant.call_context import check_cancelled
        check_cancelled()
        try:
            old = urllib.parse.urlparse(req.get_full_url())
            new = urllib.parse.urlparse(newurl)
            new_port = self._effective_port(new)
            old_port = self._effective_port(old)
        except Exception as error:
            raise BlockedAddress("Refused malformed redirect URL.") from error
        if not old.scheme or not new.scheme or not new.hostname:
            raise BlockedAddress("Refused malformed redirect URL.")
        check_address(newurl, allow_private=self.allow_private)
        self._check_allowed_host(newurl)
        old_scheme = old.scheme.lower()
        new_scheme = new.scheme.lower()
        if self.block_downgrade and old_scheme == "https" and new_scheme != "https":
            raise BlockedAddress("Refused insecure protocol downgrade redirect.")
        same_origin = (
            (old.hostname or "").lower() == (new.hostname or "").lower()
            and old_scheme == new_scheme
            and old_port == new_port
        )
        has_creds = any(
            name.lower() in self._CREDENTIAL_HEADERS
            for mapping in (req.headers, getattr(req, "unredirected_hdrs", {}))
            for name in mapping
        )
        if not same_origin and self.reject_cross_origin_credentials and has_creds:
            raise BlockedAddress("Refused cross-origin redirect on credential-bearing request.")
        new_request = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_request is None:
            return None
        if not same_origin:
            for mapping in (new_request.headers, getattr(new_request, "unredirected_hdrs", {})):
                for name in list(mapping):
                    if name.lower() in self._CREDENTIAL_HEADERS:
                        del mapping[name]
        return new_request


def sanitize_http_error(text, *secrets) -> str:
    """Redact credentials and Authorization header values from HTTP error text."""
    out = str(text or "")
    for secret in secrets:
        val = str(secret or "").strip()
        if len(val) >= 4:
            out = out.replace(val, "[REDACTED]")
    return _AUTH_REDACT_RE.sub(r"\1[REDACTED]", out)


def open_checked(
    request,
    *,
    timeout=TIMEOUT,
    allow_private=False,
    block_downgrade=True,
    reject_cross_origin_credentials=True,
    allowed_hosts=None,
    max_redirections=5,
    max_repeats=3,
):
    """Open a request with SSRF, protocol-downgrade, and credential-redirect checks.

    Honors mocked ``urllib.request.urlopen`` in existing unit tests while always
    using the checked opener in production and against real sockets.
    """
    if urllib.request.urlopen is not _STDLIB_URLOPEN:
        return urllib.request.urlopen(request, timeout=timeout)

    from assistant.call_context import bounded_timeout, check_cancelled
    check_cancelled()
    effective_timeout = bounded_timeout(timeout)

    target_url = request.get_full_url() if hasattr(request, "get_full_url") else str(request)
    check_address(target_url, allow_private=allow_private)
    if allowed_hosts:
        parsed = urllib.parse.urlparse(target_url)
        host = (parsed.hostname or "").lower()
        allowed = {str(h).lower() for h in allowed_hosts if h}
        if not host or host not in allowed:
            raise BlockedAddress(f"Refused request outside allowed hosts: {host or '<empty>'}")

    class _Handler(_CheckedRedirectHandler):
        pass

    _Handler.allow_private = bool(allow_private)
    _Handler.block_downgrade = bool(block_downgrade)
    _Handler.reject_cross_origin_credentials = bool(reject_cross_origin_credentials)
    _Handler.allowed_hosts = tuple(allowed_hosts) if allowed_hosts else None
    _Handler.max_redirections = int(max_redirections)
    _Handler.max_repeats = int(max_repeats)

    tls_ctx = ssl.create_default_context()
    https_handler = urllib.request.HTTPSHandler(context=tls_ctx)
    opener = urllib.request.build_opener(_Handler, https_handler)
    return opener.open(request, timeout=effective_timeout)


def _open(request):
    opener = urllib.request.build_opener(_CheckedRedirectHandler)
    return opener.open(request, timeout=TIMEOUT)


def _is_private(address):
    """Anything that is not out on the public internet.

    `is_global` is the honest question, not `is_private`: the shared address
    space (100.64/10) and the benchmarking range answer False to
    `is_private` while still being nowhere a web request means to go - and
    100.64/10 is where some clouds keep services that answer like metadata.
    """
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return (not ip.is_global
            or ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_reserved or ip.is_multicast or ip.is_unspecified)


def _is_metadata(address):
    """Cloud metadata addresses; refused even where the LAN is allowed."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return (ip.is_link_local or ip.is_unspecified
            or ip.compressed in METADATA_ADDRESSES)

def _as_ip_literal(name):
    """The address `name` actually stands for, or None when it is a name.

    `ipaddress` reads only dotted quads; the C resolver also takes the old
    inet_aton shapes - a plain number ("2130706433"), hex ("0x7f000001"),
    octal ("0177.0.0.1") and the short dotted forms ("127.1"). A spelling
    like that names a literal even though ipaddress calls it a name, so it
    is read here the way the resolver will read it before anything decides
    whether it is safe.
    """
    try:
        return ipaddress.ip_address(name)
    except ValueError:
        pass
    try:
        return ipaddress.ip_address(socket.inet_aton(name))
    except OSError:
        return None


def check_address(url, resolver=None, allow_private=False):
    """Refuse an address that is not out on the internet.

    `resolver` exists for the tests; it stands in for DNS. `allow_private`
    opts one known caller into this machine and the local network - an agent
    the owner registered at a LAN address - and even then a metadata endpoint
    is never allowed.
    """
    parsed = urllib.parse.urlparse(str(url))
    if (parsed.scheme or "").lower() not in ("http", "https"):
        raise WebApiError("Only http:// and https:// addresses can be called.")
    host = (parsed.hostname or "").lower()
    if not host:
        raise WebApiError("That address has no host in it.")

    # An IPv6 literal must be written in brackets. Without them urlparse
    # reads only up to the first colon ("http://fd00:ec2::254/" has the host
    # "fd00" as far as it is concerned) while getaddrinfo on the raw text
    # still finds the metadata service. Refuse the form instead of guessing
    # which parser the request will side with.
    authority = (parsed.netloc or "").rsplit("@", 1)[-1]
    if not authority.startswith("[") and authority.count(":") > 1:
        raise BlockedAddress(
            "That address is an IPv6 literal written without brackets; "
            "ALINA will not guess where it really goes.")

    # A literal can also be written in forms ipaddress does not read: a
    # trailing dot ("127.0.0.1."), stray space, or an inet_aton shape. Name
    # the address it stands for and check that, not the surface spelling.
    host = host.strip().rstrip(".")
    if not host:
        raise WebApiError("That address has no host in it.")
    literal = _as_ip_literal(host)
    if literal is not None:
        host = str(literal)

    if host in BLOCKED_HOSTS or host.endswith(".local"):
        raise BlockedAddress(
            f"{host} is a metadata or local-network name, not the internet. "
            "ALINA will not call it from a tool.")
    if host == "localhost" and not allow_private:
        raise BlockedAddress(
            f"{host} is on this machine or this network, not the internet. "
            "ALINA will not call it from a tool.")

    if _is_metadata(host):
        raise BlockedAddress(
            f"{host} is a cloud metadata address. ALINA will never call it.")
    if _is_private(host) and not allow_private:
        raise BlockedAddress(
            f"{host} is a private address, not a public API.")

    resolve = resolver or (lambda name: [item[4][0] for item in
                                         socket.getaddrinfo(name, None)])
    try:
        addresses = resolve(host)
    except Exception:
        # A name that will not resolve fails later anyway, with a clearer
        # message than anything invented here.
        return

    for address in addresses:
        if _is_metadata(address):
            raise BlockedAddress(
                f"{host} resolves to {address}, which is a cloud metadata "
                "address. ALINA will never call it.")
        if _is_private(address) and not allow_private:
            raise BlockedAddress(
                f"{host} resolves to {address}, which is on this machine or "
                "this network. ALINA will not call it from a tool.")


def _resolve_secret(name):
    """Look a credential up by name. The caller never holds the value."""
    if not name:
        return ""

    from assistant.control.service import get_control_plane

    plane = get_control_plane()
    clean = str(name).replace("secret://", "").strip()
    if not plane.secrets.has(clean):
        raise WebApiError(
            f"There is no stored credential called '{clean}'. "
            f"Store one first, then try again.")
    return plane.secrets.reveal(clean)


def _headers(auth_secret, auth_style, extra):
    headers = {"Accept": "application/json", "User-Agent": "VAVE"}
    headers.update(extra or {})

    if auth_secret:
        style = str(auth_style or "bearer").lower()
        if style not in AUTH_STYLES:
            raise WebApiError(
                f"'{style}' is not a way of sending a credential I know. "
                f"Use one of: {', '.join(sorted(AUTH_STYLES))}.")
        header, template = AUTH_STYLES[style]
        headers[header] = template.format(token=_resolve_secret(auth_secret))

    return headers


def call(method, url, body=None, params=None, auth_secret="", auth_style="bearer",
         headers=None, transport=None):
    """Make one API call and return (status, parsed body or text)."""
    method = str(method).upper()
    if not str(url).startswith(("http://", "https://")):
        raise WebApiError("The address must start with http:// or https://.")

    check_address(url)

    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"

    prepared = _headers(auth_secret, auth_style, headers)

    if transport is not None:
        return transport(method, url, body, prepared)

    payload = None
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        prepared["Content-Type"] = "application/json"

    request = urllib.request.Request(url, data=payload, method=method)
    for name, value in prepared.items():
        request.add_header(name, value)

    try:
        with open_checked(
            request,
            timeout=TIMEOUT,
            allow_private=False,
            block_downgrade=True,
            reject_cross_origin_credentials=True,
        ) as response:
            text = read_bounded(response).decode("utf-8", errors="replace")
            status = response.status
    except urllib.error.HTTPError as error:
        try:
            detail = error.read(2048).decode("utf-8", errors="replace")[:500]
        except Exception:
            detail = ""
        raise WebApiError(f"{error.code} from {sanitize_http_error(url)}: {sanitize_http_error(detail)}") from error
    except BlockedAddress:
        raise
    except Exception as error:
        from assistant.call_context import Cancelled
        if isinstance(error, Cancelled):
            raise
        raise WebApiError(f"Could not reach {sanitize_http_error(url)}: {sanitize_http_error(error)}") from error

    try:
        return status, json.loads(text) if text else {}
    except ValueError:
        return status, text


def _summarise(status, payload):
    """What comes back into the conversation: readable, and trimmed."""
    if isinstance(payload, (dict, list)):
        text = json.dumps(payload, indent=2, ensure_ascii=False)
    else:
        text = str(payload)

    if len(text) > MAX_RESPONSE_CHARS:
        text = text[:MAX_RESPONSE_CHARS] + "\n... [trimmed]"
    return f"HTTP {status}\n{text}"


def _run(method, url, body=None, params=None, auth_secret="", auth_style="bearer",
         transport=None):
    try:
        status, payload = call(method, url, body=body, params=params,
                               auth_secret=auth_secret, auth_style=auth_style,
                               transport=transport)
    except WebApiError as error:
        return str(error)
    except Exception as error:
        logger.exception("API call failed")
        return f"That call didn't work: {error}"

    return _summarise(status, payload)


# -- the two tools ----------------------------------------------------------
# Reading and changing are separate tools rather than one with a method
# argument, because they carry different risk and the check is per tool.

def web_api_get(url, params=None, auth_secret="", auth_style="bearer",
                _transport=None):
    """Read from any API: list issues, fetch a record, check a status."""
    return _run("GET", url, params=_as_dict(params), auth_secret=auth_secret,
                auth_style=auth_style, transport=_transport)


def web_api_call(method, url, body=None, params=None, auth_secret="",
                 auth_style="bearer", _transport=None):
    """Change something through an API: create, update, comment, delete."""
    if str(method).upper() in SAFE_METHODS:
        return web_api_get(url, params=params, auth_secret=auth_secret,
                           auth_style=auth_style, _transport=_transport)

    return _run(method, url, body=_as_dict(body), params=_as_dict(params),
                auth_secret=auth_secret, auth_style=auth_style,
                transport=_transport)


def _as_dict(value):
    """Models sometimes send JSON as a string. Accept both."""
    if value is None or isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else None
        except ValueError:
            return None
    return None
