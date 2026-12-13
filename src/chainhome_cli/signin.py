import base64
import contextlib
import http.client
import ipaddress
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

DISCOVERY_PATH = ".well-known/openid-configuration"
DEVICE_ENDPOINT = "device_authorization_endpoint"
TOKEN_ENDPOINT = "token_endpoint"
REVOKE_ENDPOINT = "revocation_endpoint"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
SCOPE = "openid email offline_access"

HTTP_TIMEOUT = 30.0
ANSWER_CAP = 1 << 16
DEFAULT_INTERVAL_S = 5
SLOW_DOWN_S = 5
MAX_POLL_S = 60
DEFAULT_CODE_LIFETIME_S = 300
EARLY_S = 60
DEFAULT_ACCESS_LIFETIME_S = 300
TRANSIENT = frozenset({408, 429, 500, 502, 503, 504})
RENEW_TRIES = 3
RENEW_BACKOFF_S = 1.0

KEYRING_SERVICE = "chainhome"
NO_KEYRING_MODULES = ("keyring.backends.fail", "keyring.backends.null")
FILE_KEYRING_PACKAGES = ("keyrings.alt",)
CHAINER_MODULE = "keyring.backends.chainer"

NOT_SIGNED_IN = "no session is kept in the keyring; run chainhome login to sign in"
CODE_EXPIRED = (
    "the code expired before the sign-in was confirmed, so no session was kept; "
    "run chainhome login again"
)


class SignInError(Exception):
    pass


class Unreachable(SignInError):
    pass


@dataclass(frozen=True)
class Provider:
    issuer: str
    client_id: str
    resource: str = ""

    def url(self, path: str) -> str:
        return self.issuer.rstrip("/") + "/" + path

    def same_issuer(self, issuer: object) -> bool:
        return isinstance(issuer, str) and issuer.rstrip("/") == self.issuer.rstrip("/")

    def fields(self, **values: str) -> dict[str, str]:
        found = {"client_id": self.client_id, **values}
        if self.resource:
            found["resource"] = self.resource
        return found


def loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def secure_url(url: str) -> bool:
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return False
    if not host:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and loopback(host))


def check_provider(provider: Provider) -> None:
    if not secure_url(provider.issuer):
        raise SignInError(
            f"the sign-in provider's address {provider.issuer!r} cannot be used: a session "
            "is signed in over https alone"
        )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(_NoRedirect)


def _answer(body: bytes) -> dict:
    try:
        found = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _send(request: urllib.request.Request) -> tuple[int, dict]:
    try:
        with OPENER.open(request, timeout=HTTP_TIMEOUT) as resp:
            return resp.status, _answer(resp.read(ANSWER_CAP))
    except urllib.error.HTTPError as err:
        try:
            body = err.read(ANSWER_CAP)
        except (http.client.HTTPException, OSError, ValueError):
            body = b""
        finally:
            err.close()
        return err.code, _answer(body)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as err:
        reason = getattr(err, "reason", None) or str(err) or type(err).__name__
        host = urllib.parse.urlsplit(request.full_url).netloc
        raise Unreachable(f"cannot reach the sign-in provider at {host} ({reason})") from None


def post_form(url: str, fields: dict[str, str]) -> tuple[int, dict]:
    request = urllib.request.Request(
        url,
        urllib.parse.urlencode(fields).encode(),
        {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    return _send(request)


def _origin(url: str) -> tuple[str, str]:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme, parts.netloc.lower()


def discover(provider: Provider) -> dict[str, str]:
    url = provider.url(DISCOVERY_PATH)
    status, answer = _send(
        urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    )
    if status != 200 or not answer:
        raise SignInError(
            f"the sign-in provider at {provider.issuer} published no discovery document "
            f"at {url} ({refusal(answer, status)})"
        )
    if not provider.same_issuer(answer.get("issuer")):
        raise SignInError(
            f"the sign-in provider's discovery document names the issuer "
            f"{answer.get('issuer')!r}, and the sign-in settings name {provider.issuer}; "
            "the gate admits tokens from the issuer it is set with alone"
        )
    home = _origin(provider.issuer)
    found = {}
    for name in (DEVICE_ENDPOINT, TOKEN_ENDPOINT, REVOKE_ENDPOINT):
        value = answer.get(name)
        if isinstance(value, str) and secure_url(value) and _origin(value) == home:
            found[name] = value
    return found


def refusal(answer: dict, status: int) -> str:
    error = answer.get("error")
    words = [str(error)] if error else [f"HTTP {status}"]
    if answer.get("error_description"):
        words.append(str(answer["error_description"]))
    return ": ".join(words)


def unverified_claims(token: str) -> dict:
    try:
        payload = token.split(".")[1]
        found = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str
    expires_at: float
    id_token: str = ""


def tokens_from(answer: dict, now: float, previous_refresh: str | None = None) -> Tokens:
    access = answer.get("access_token")
    if not isinstance(access, str) or not access:
        raise SignInError("the sign-in provider answered without an access token")
    kind = answer.get("token_type")
    if kind is not None and str(kind).lower() != "bearer":
        raise SignInError(
            f"the sign-in provider issued a {kind} token, which the gate does not take"
        )
    refresh = answer.get("refresh_token") or previous_refresh
    if not isinstance(refresh, str) or not refresh:
        raise SignInError(
            "the sign-in provider issued no refresh token, so the session cannot be kept; its "
            "application for the command line must allow refresh tokens (offline_access)"
        )
    lifetime = answer.get("expires_in")
    if isinstance(lifetime, bool) or not isinstance(lifetime, (int, float)) or lifetime <= 0:
        expiry = unverified_claims(access).get("exp")
        if isinstance(expiry, (int, float)) and not isinstance(expiry, bool):
            lifetime = expiry - now
        else:
            lifetime = DEFAULT_ACCESS_LIFETIME_S
    id_token = answer.get("id_token")
    return Tokens(access, refresh, now + lifetime, id_token if isinstance(id_token, str) else "")


def keyring_backend():
    try:
        import keyring
    except ImportError:
        raise SignInError(
            "signing in needs the keyring package, which this Python does not have; install "
            "it with python3 -m pip install keyring"
        ) from None
    try:
        backend = keyring.get_keyring()
    except Exception as err:
        raise SignInError(f"the keyring could not be opened: {err}") from None
    refuse_unsafe(backend)
    return backend


def _named(backend) -> str:
    kind = type(backend)
    return f"{kind.__module__}.{kind.__qualname__}"


def refuse_unsafe(backend) -> None:
    members = [backend]
    if type(backend).__module__ == CHAINER_MODULE:
        members = list(getattr(backend, "backends", None) or [])
    if not members:
        members = [None]
    for member in members:
        name = _named(member) if member is not None else "an empty chain of backends"
        if member is None or name.startswith(NO_KEYRING_MODULES):
            raise SignInError(
                f"no keyring is available to keep the session ({name}): on Linux, start the "
                "Secret Service (GNOME Keyring or KWallet); the session is never kept in a "
                "plain file instead"
            )
        if name.startswith(FILE_KEYRING_PACKAGES) or "plaintext" in name.lower():
            raise SignInError(
                f"the keyring backend {name} keeps secrets in a file, and the session is kept "
                "in the operating system's keyring alone; remove keyrings.alt, or set "
                "PYTHON_KEYRING_BACKEND to the system's own backend"
            )


class Vault:
    def __init__(self, provider: Provider, backend=None):
        self.backend = backend if backend is not None else keyring_backend()
        place = urllib.parse.urlsplit(provider.issuer).netloc
        self.refresh_name = f"refresh_token {provider.client_id} {place}"
        self.access_name = f"access_token {provider.client_id} {place}"

    def _call(self, what: str, method, *args):
        try:
            return method(KEYRING_SERVICE, *args)
        except Exception as err:
            raise SignInError(f"the keyring refused to {what} the session: {err}") from None

    def refresh_token(self) -> str | None:
        return self._call("read", self.backend.get_password, self.refresh_name) or None

    def access(self) -> tuple[str, float] | None:
        raw = self._call("read", self.backend.get_password, self.access_name)
        try:
            held = json.loads(raw) if raw else None
            return str(held["token"]), float(held["expires_at"])
        except (TypeError, ValueError, KeyError):
            return None

    def keep(self, tokens: Tokens) -> None:
        self._call("keep", self.backend.set_password, self.refresh_name, tokens.refresh_token)
        held = json.dumps({"token": tokens.access_token, "expires_at": tokens.expires_at})
        self._call("keep", self.backend.set_password, self.access_name, held)

    def forget(self) -> None:
        for name in (self.access_name, self.refresh_name):
            if self._call("read", self.backend.get_password, name) is not None:
                self._call("remove", self.backend.delete_password, name)


def lock_path() -> str:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "chainhome", "signin.lock")


@contextlib.contextmanager
def exchange_lock(path: str):
    try:
        import fcntl
    except ImportError:
        yield
        return
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as err:
        raise SignInError(f"cannot open the lock file {path}: {err.strerror or err}") from None
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)


class Clock:
    @staticmethod
    def time() -> float:
        return time.time()

    @staticmethod
    def monotonic() -> float:
        return time.monotonic()

    @staticmethod
    def sleep(seconds: float) -> None:
        time.sleep(seconds)


def span_words(seconds: float) -> str:
    total = max(int(seconds), 0)
    minutes, secs = divmod(total, 60)
    if minutes and secs:
        return f"{minutes} min {secs} s"
    return f"{minutes} min" if minutes else f"{secs} s"


def utc_words(epoch: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(epoch))


@dataclass(frozen=True)
class SignedIn:
    subject: str
    email: str
    expires_at: float
    keyring: str
    warnings: tuple[str, ...]


class Session:
    def __init__(self, provider: Provider, vault=None, clock=None, lock: str | None = None):
        check_provider(provider)
        self.provider = provider
        self._vault = vault
        self._endpoints: dict[str, str] | None = None
        self.clock = clock or Clock()
        self.lock = lock or lock_path()

    @property
    def vault(self) -> Vault:
        if self._vault is None:
            self._vault = Vault(self.provider)
        return self._vault

    def endpoint(self, name: str) -> str:
        if self._endpoints is None:
            self._endpoints = discover(self.provider)
        found = self._endpoints.get(name)
        if not found:
            raise SignInError(
                f"the sign-in provider's discovery document names no {name} on "
                f"{_origin(self.provider.issuer)[1]}, so this step cannot run"
            )
        return found

    def login(self, show, open_browser=None) -> SignedIn:
        vault = self.vault
        status, answer = post_form(
            self.endpoint(DEVICE_ENDPOINT), self.provider.fields(scope=SCOPE)
        )
        parts = ("device_code", "user_code", "verification_uri")
        if status != 200 or not all(isinstance(answer.get(k), str) and answer[k] for k in parts):
            raise SignInError(
                f"the sign-in provider refused to start a sign-in: {refusal(answer, status)}"
            )
        device_code = answer["device_code"]
        interval = _positive(answer.get("interval"), DEFAULT_INTERVAL_S)
        lifetime = _positive(answer.get("expires_in"), DEFAULT_CODE_LIFETIME_S)
        deadline = self.clock.monotonic() + lifetime

        show(
            f"To sign in, open {answer['verification_uri']} in a browser and enter the code "
            f"{answer['user_code']}."
        )
        complete = answer.get("verification_uri_complete")
        if isinstance(complete, str) and secure_url(complete):
            show(f"The address {complete} carries the code already.")
            if open_browser is not None and open_browser(complete):
                show("A browser was asked to open it.")
        show(
            f"Waiting for the sign-in to be confirmed; the code expires in {span_words(lifetime)}."
        )

        answer = self._poll(device_code, interval, deadline)
        tokens = tokens_from(answer, self.clock.time())
        previous = vault.refresh_token()
        vault.keep(tokens)
        if previous and previous != tokens.refresh_token:
            self.revoke(previous)
        return self._signed_in(tokens)

    def _poll(self, device_code: str, interval: int, deadline: float) -> dict:
        fields = self.provider.fields(grant_type=DEVICE_GRANT, device_code=device_code)
        token_url = self.endpoint(TOKEN_ENDPOINT)
        wait = interval
        while True:
            if self.clock.monotonic() + wait > deadline:
                raise SignInError(CODE_EXPIRED)
            self.clock.sleep(wait)
            try:
                status, answer = post_form(token_url, fields)
            except Unreachable:
                wait = min(wait * 2, MAX_POLL_S)
                continue
            if status == 200:
                return answer
            error = answer.get("error")
            if error == "authorization_pending":
                wait = interval
            elif error == "slow_down":
                interval += SLOW_DOWN_S
                wait = interval
            elif error == "access_denied":
                raise SignInError(
                    "the sign-in was refused at the provider (access_denied), so no session "
                    "was kept"
                )
            elif error == "expired_token":
                raise SignInError(CODE_EXPIRED)
            elif status in TRANSIENT:
                wait = min(wait * 2, MAX_POLL_S)
            else:
                raise SignInError(
                    f"the sign-in provider refused the sign-in: {refusal(answer, status)}"
                )

    def _signed_in(self, tokens: Tokens) -> SignedIn:
        claims = unverified_claims(tokens.access_token)
        named = unverified_claims(tokens.id_token) if tokens.id_token else {}
        warnings = []
        issuer = claims.get("iss")
        if isinstance(issuer, str) and not self.provider.same_issuer(issuer):
            warnings.append(
                f"the access token names the issuer {issuer}, and the sign-in settings name "
                f"{self.provider.issuer}; the gate admits tokens from the issuer it is set "
                "with alone"
            )
        audience = claims.get("aud")
        audiences = audience if isinstance(audience, list) else [audience]
        if self.provider.resource and self.provider.resource not in audiences:
            warnings.append(
                f"the access token's audience is {audience}, and the sign-in settings ask for "
                f"{self.provider.resource}"
            )
        return SignedIn(
            subject=str(claims.get("sub") or named.get("sub") or "unknown"),
            email=str(named.get("email") or claims.get("email") or ""),
            expires_at=tokens.expires_at,
            keyring=_named(self.vault.backend),
            warnings=tuple(warnings),
        )

    def access_token(self, refused: str | None = None) -> str:
        held = self._fresh(refused)
        if held:
            return held
        with exchange_lock(self.lock):
            held = self._fresh(refused)
            if held:
                return held
            return self.exchange().access_token

    def _fresh(self, refused: str | None) -> str | None:
        held = self.vault.access()
        if held and held[0] != refused and held[1] - EARLY_S > self.clock.time():
            return held[0]
        return None

    def exchange(self) -> Tokens:
        refresh = self.vault.refresh_token()
        if not refresh:
            raise SignInError(NOT_SIGNED_IN)
        fields = self.provider.fields(grant_type="refresh_token", refresh_token=refresh)
        token_url = self.endpoint(TOKEN_ENDPOINT)
        for attempt in range(RENEW_TRIES):
            last = attempt + 1 == RENEW_TRIES
            try:
                status, answer = post_form(token_url, fields)
            except Unreachable:
                if last:
                    raise
                self.clock.sleep(RENEW_BACKOFF_S * 2**attempt)
                continue
            if status == 200:
                tokens = tokens_from(answer, self.clock.time(), previous_refresh=refresh)
                self.vault.keep(tokens)
                return tokens
            if status in TRANSIENT and not last:
                self.clock.sleep(RENEW_BACKOFF_S * 2**attempt)
                continue
            if answer.get("error") == "invalid_grant":
                self.vault.forget()
                raise SignInError(
                    "the session has ended: the sign-in provider refused its refresh token "
                    "(invalid_grant), so the session was removed from the keyring; run "
                    "chainhome login to sign in again"
                )
            raise SignInError(
                f"the sign-in provider refused to renew the session: {refusal(answer, status)}"
            )
        raise SignInError(NOT_SIGNED_IN)

    def revoke(self, token: str) -> str | None:
        fields = self.provider.fields(token=token, token_type_hint="refresh_token")
        try:
            status, answer = post_form(self.endpoint(REVOKE_ENDPOINT), fields)
        except SignInError as err:
            return str(err)
        return None if status == 200 else refusal(answer, status)

    def logout(self) -> tuple[bool, list[str]]:
        vault = self.vault
        refresh = vault.refresh_token()
        held = vault.access()
        if refresh is None and held is None:
            return True, ["no session is kept in the keyring, so there is nothing to sign out"]
        lines = []
        revoked = True
        if refresh is not None:
            reason = self.revoke(refresh)
            if reason is None:
                lines.append("the sign-in provider revoked the session's refresh token")
            else:
                revoked = False
                lines.append(
                    f"the sign-in provider did not revoke the refresh token ({reason}), so it "
                    "stays valid there until it expires"
                )
        vault.forget()
        line = "the session is removed from the keyring"
        if held is not None and held[1] > self.clock.time():
            line += (
                f"; the access token already issued stays valid at the gate until it expires "
                f"at {utc_words(held[1])}"
            )
        lines.append(line)
        return revoked, lines


def _positive(value, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return default
    return int(value)
