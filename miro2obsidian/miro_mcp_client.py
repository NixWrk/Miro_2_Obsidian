"""Board-scoped client for Miro's remote Streamable HTTP MCP service.

No configurable host, write tools, agent prompts or general-purpose MCP proxy.
OAuth credentials are separate from REST and live in memory only.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
import webbrowser
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode, urlsplit

import requests

from scripts.miro_oauth_token import CallbackResult, _make_callback_handler


ENDPOINT = "https://mcp.miro.com/"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26")
READ_TOOLS = frozenset({
    "canvas_search", "canvas_read_as_svg", "comment_list_comments",
    "board_get_space", "content_item_list_roles", "image_get_data",
})
MAX_RESPONSE = 32 * 1024 * 1024


class MiroMcpError(RuntimeError):
    """Only locally defined messages may cross the UI/log boundary."""


class ToolFailure(MiroMcpError):
    """A single tool rejected the query. The session can still be usable."""


def _miro_url(value: object) -> str:
    if isinstance(value, str) and re.fullmatch(
        r"https://(?:[a-zA-Z0-9-]+\.)*miro\.com(?::443)?(?:/[^\\\s?#]*)?", value
    ):
        return value
    raise MiroMcpError("Miro MCP returned an unsupported OAuth address.")


def _json(raw):
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise MiroMcpError("Invalid JSON from Miro MCP.") from None
    if not isinstance(value, dict):
        raise MiroMcpError("Invalid Miro MCP response.")
    return value


def _chunks(response, limit=MAX_RESPONSE):
    size = 0
    due = time.monotonic() + 120
    for block in response.iter_content(chunk_size=8192):
        size += len(block)
        if size > limit or time.monotonic() > due:
            raise MiroMcpError("Miro MCP exceeded the response size or time limit.")
        yield block


def _messages(response):
    mime = response.headers.get("Content-Type", "").partition(";")[0].lower().strip()
    if mime == "application/json":
        yield _json(b"".join(_chunks(response)))
        return
    if mime != "text/event-stream":
        raise MiroMcpError("Expected an MCP JSON response or event stream.")
    data, tail = [], b""
    for chunk in _chunks(response):
        lines = (tail + chunk).split(b"\n")
        tail = lines.pop()
        for line in lines:
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                data.append(line[5:].lstrip(b" "))
            elif not line and data:
                yield _json(b"\n".join(data))
                data = []


def _http_error(status: int):
    if status == 403:
        return MiroMcpError("Miro MCP denied access (HTTP 403). Check service availability and team permissions.")
    if status == 401:
        return MiroMcpError("Miro MCP needs a new, separate sign-in. Check the selected Miro team.")
    if status == 429:
        return MiroMcpError("Miro MCP request limit reached (HTTP 429). Try again later.")
    return MiroMcpError(f"Miro MCP returned HTTP {status}.")


class MiroMcpClient:
    def __init__(self, *, interactive=True, logger=None):
        self._session = requests.Session()
        # Do not let requests inject credentials from .netrc.
        self._session.auth = lambda request: request
        self._bearer = os.environ.get("MIRO_MCP_ACCESS_TOKEN", "").strip()
        self._interactive = interactive
        self._log = logger or (lambda _: None)
        self._session_id = None
        self._counter = 0
        self.protocol = None
        self.tools = {}

    def __enter__(self):
        try:
            self.connect()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self._session_id and self.protocol:
            try:
                with self._request("DELETE", ENDPOINT, headers=self._headers()):
                    pass  # Terminate only this MCP session. Some servers return 405.
            except MiroMcpError:
                pass
        self._session_id = self._bearer = self.protocol = None
        self._session.close()

    def _request(self, method, url, **kwargs):
        try:
            return self._session.request(method, _miro_url(url), stream=True,
                                         timeout=(10, 50), allow_redirects=False, **kwargs)
        except (requests.RequestException, UnicodeError, ValueError):
            raise MiroMcpError("Cannot connect to Miro MCP. Check the network and try again.") from None

    def _metadata(self, url, *, optional=False, **kwargs):
        try:
            with self._request("POST" if kwargs else "GET", url, **kwargs) as response:
                if optional and response.status_code in {404, 405}:
                    return None
                if response.status_code not in (200, 201):
                    raise _http_error(response.status_code)
                return _json(b"".join(_chunks(response, 1024 * 1024)))
        except requests.RequestException:
            raise MiroMcpError("Could not read Miro OAuth metadata.") from None

    def _authorize(self, challenge):
        resource_url = re.search(r'\bresource_metadata="([^"]+)"', challenge, re.I)
        resource = self._metadata(resource_url[1] if resource_url else ENDPOINT + ".well-known/oauth-protected-resource")
        if not isinstance(resource.get("resource"), str) or resource["resource"].rstrip("/") != ENDPOINT.rstrip("/"):
            raise MiroMcpError("Miro MCP OAuth resource does not match the requested service.")
        issuers = resource.get("authorization_servers")
        if not isinstance(issuers, list) or not issuers:
            raise MiroMcpError("Miro MCP did not provide an OAuth issuer.")
        issuer = _miro_url(issuers[0]).rstrip("/")
        parsed = urlsplit(issuer)
        origin = "https://" + parsed.netloc
        auth = None
        for address in dict.fromkeys((
            origin + "/.well-known/oauth-authorization-server" + parsed.path,
            origin + "/.well-known/openid-configuration" + parsed.path,
            issuer + "/.well-known/openid-configuration",
        )):
            auth = self._metadata(address, optional=True)
            if auth:
                break
        if not auth or str(auth.get("issuer", "")).rstrip("/") != issuer:
            raise MiroMcpError("Could not verify the Miro MCP authorization server.")
        if "S256" not in (auth.get("code_challenge_methods_supported") or []):
            raise MiroMcpError("Miro MCP authorization server did not advertise PKCE S256.")
        register = _miro_url(auth.get("registration_endpoint"))
        authorize = _miro_url(auth.get("authorization_endpoint"))
        token_url = _miro_url(auth.get("token_endpoint"))
        url_state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        event, result = threading.Event(), CallbackResult()
        handler = _make_callback_handler(
            callback_path="/callback", expected_state=url_state, result=result, event=event,
        )
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            redirect = f"http://127.0.0.1:{server.server_port}/callback"
            client = self._metadata(register, json={
                "client_name": "Miro Full Exporter", "redirect_uris": [redirect],
                "grant_types": ["authorization_code"], "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            })
            if not client.get("client_id") or client.get("token_endpoint_auth_method", "none") != "none":
                raise MiroMcpError("Miro MCP did not register a public desktop client.")
            common = {"client_id": client["client_id"], "redirect_uri": redirect, "resource": resource["resource"]}
            query = {**common, "response_type": "code", "state": url_state,
                     "code_challenge_method": "S256", "code_challenge": code_challenge}
            requested = re.search(r'\bscope="([^"]+)"', challenge, re.I)
            if requested:
                query["scope"] = requested[1]
            elif isinstance(resource.get("scopes_supported"), list):
                reads = [scope for scope in resource["scopes_supported"]
                         if isinstance(scope, str) and (scope == "read" or scope.endswith(":read"))]
                if reads:
                    query["scope"] = " ".join(reads)
            self._log("Sign in to Miro MCP in the browser. Choose the team that owns the board.")
            worker = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
            worker.start()
            try:
                if not webbrowser.open(authorize + "?" + urlencode(query)) or not event.wait(180) or not result.code:
                    raise MiroMcpError("Miro MCP sign-in was not completed. Retry in a browser.")
            finally:
                server.shutdown()
                worker.join()
        issued = self._metadata(token_url, data={
            **common, "grant_type": "authorization_code", "code": result.code, "code_verifier": verifier,
        })
        if not isinstance(issued.get("access_token"), str) or not issued["access_token"] or str(issued.get("token_type", "")).lower() != "bearer":
            raise MiroMcpError("Miro MCP did not grant access.")
        self._bearer = issued["access_token"]

    def _headers(self):
        headers = {"Accept": "application/json, text/event-stream"}
        if self._bearer:
            headers["Authorization"] = "Bearer " + self._bearer
        if self.protocol:
            headers["MCP-Protocol-Version"] = self.protocol
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _rpc(self, method, params, *, notify=False):
        self._counter += 1
        request = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            request["id"] = self._counter
        for attempt in range(2):
            try:
                with self._request("POST", ENDPOINT, headers=self._headers(), json=request) as response:
                    if (response.status_code == 401 and method == "initialize" and not attempt
                            and self._interactive and not self._bearer):
                        self._authorize(response.headers.get("WWW-Authenticate", ""))
                        continue
                    if response.status_code not in ((200, 202, 204) if notify else (200,)):
                        raise _http_error(response.status_code)
                    if notify:
                        return None
                    if method == "initialize":
                        self._session_id = response.headers.get("Mcp-Session-Id")
                    for message in _messages(response):
                        if message.get("jsonrpc") != "2.0" or message.get("id") != request["id"]:
                            continue
                        if "error" in message or not isinstance(message.get("result"), dict):
                            if method == "tools/call":
                                raise ToolFailure("Miro MCP tool rejected this request.")
                            raise MiroMcpError("Miro MCP could not initialize or list tools.")
                        return message["result"]
            except requests.RequestException:
                raise MiroMcpError("Interrupted Miro MCP response.") from None
            break
        raise MiroMcpError("Miro MCP did not answer the requested operation.")

    def connect(self):
        self._log("Connecting to Miro MCP…")
        result = self._rpc("initialize", {
            "protocolVersion": PROTOCOLS[0], "capabilities": {},
            "clientInfo": {"name": "Miro Full Exporter", "version": "0.1.1"},
        })
        if result.get("protocolVersion") not in PROTOCOLS:
            raise MiroMcpError("Unsupported Miro MCP protocol version.")
        self.protocol = result["protocolVersion"]
        self._rpc("notifications/initialized", {}, notify=True)
        params, seen = {}, set()
        for _ in range(32):
            result = self._rpc("tools/list", params)
            if not isinstance(result.get("tools"), list):
                raise MiroMcpError("Invalid Miro MCP tool catalog.")
            for tool in result["tools"]:
                if isinstance(tool, dict) and isinstance(tool.get("name"), str) and tool["name"] in READ_TOOLS:
                    schema = tool.get("inputSchema")
                    annotations = tool.get("annotations") or {}
                    if (not isinstance(annotations, dict) or annotations.get("destructiveHint") is True
                            or annotations.get("readOnlyHint") is False):
                        continue
                    if (isinstance(schema, dict) and isinstance(schema.get("properties"), dict)
                            and isinstance(schema.get("required", []), list)
                            and all(isinstance(k, str) for k in schema.get("required", []))):
                        self.tools[tool["name"]] = tool["inputSchema"]
            cursor = result.get("nextCursor")
            if not cursor:
                return
            if not isinstance(cursor, str) or cursor in seen:
                break
            seen.add(cursor)
            params = {"cursor": cursor}
        raise MiroMcpError("Miro MCP tool pagination did not finish.")

    def call(self, name, arguments):
        if name not in READ_TOOLS or name not in self.tools:
            raise MiroMcpError("Unapproved or missing Miro MCP read tool.")
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise ToolFailure("Miro MCP could not read this part of the board.")
        return result
