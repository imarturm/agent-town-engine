"""A small client for tool servers that speak the Model Context Protocol over HTTPS. It lists tools and calls one; nothing else.
It speaks revision 2026-07-28 and falls back to the handshake of older ones. An address is looked up once and only a public one is
used, so a server that somebody names can never be this computer or its neighbors. MODEL_EXPERIMENTS_LOCAL_TOOLS=1 allows them, for one's own computer."""
import http.client, ipaddress, json, os, re, socket, ssl, time, urllib.parse

NEW, OLD = "2026-07-28", "2025-06-18"
MODERN = (-32022, -32021, -32020)                       # errors only a server of the new revision gives
MOST = 2_000_000                                        # bytes of one answer
WHO = {"name": "model-experiments", "version": "1"}


class Fault(Exception):
    """A plain sentence that holds neither the address nor what opens it."""


def local():
    return os.environ.get("MODEL_EXPERIMENTS_LOCAL_TOOLS") == "1"


def place(url):
    """(scheme, host, port, path) of an address that may be used, or Fault."""
    u = urllib.parse.urlsplit(url if isinstance(url, str) else "")
    try:
        port = u.port
    except ValueError:
        port = -1
    if u.scheme not in (("https", "http") if local() else ("https",)) or not u.hostname or u.username or u.password or port == -1 or len(url) > 2000 or re.search(r"[\s\x00-\x1f]", url):
        raise Fault("The address of a tool server begins with https:// and holds no name or password before the host")
    return u.scheme, u.hostname, port or (443 if u.scheme == "https" else 80), (u.path or "/") + (f"?{u.query}" if u.query else "")


def outside(address):
    """Whether a number is on the public internet, also the older one that some newer numbers carry inside."""
    a = ipaddress.ip_address(address.split("%")[0])
    if a.version == 6 and (a.ipv4_mapped or any(a in n for n in CARRY)):
        a = ipaddress.ip_address(int(a) & 0xffffffff)
    return a.is_global and not a.is_multicast and not getattr(a, "is_site_local", False)


CARRY = [ipaddress.ip_network(n) for n in ("::/96", "64:ff9b::/96")]


def number(host, port):
    try:
        found = {x[4][0] for x in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise Fault("There is no server at that address") from None
    if not local() and not all(outside(x) for x in found):
        raise Fault("That address is not on the public internet")
    return sorted(found, key=lambda x: ":" in x)[0]


class Server:
    def __init__(self, url, token="", seconds=20):
        self.scheme, self.host, self.port, self.path = place(url)
        self.token, self.seconds, self.era, self.session, self.n = token, seconds, None, None, 0

    def send(self, body, headers, end):
        """(status, session, the answer to this request or None)"""
        ip, left = number(self.host, self.port), end - time.monotonic()
        if left <= 0:
            raise Fault("The tool server took too long")
        c = http.client.HTTPConnection(self.host, self.port, timeout=min(10, left))
        try:
            s = socket.create_connection((ip, self.port), timeout=min(10, left))
            c.sock = ssl.create_default_context().wrap_socket(s, server_hostname=self.host) if self.scheme == "https" else s
            c.sock.settimeout(max(1, end - time.monotonic()))
            c.request("POST", self.path, json.dumps(body).encode(), {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "model-experiments", "Connection": "close",
                                                                     **({"Authorization": f"Bearer {self.token}"} if self.token else {}), **headers})
            r = c.getresponse(); kind = (r.headers.get("Content-Type") or "").lower(); got = b""; read = 0
            while len(got) <= MOST:
                if time.monotonic() > end:
                    raise Fault("The tool server took too long")
                part = r.read1(65536)
                got += part
                if not part:
                    break
                if "event-stream" in kind:              # only what has come since the last whole event
                    upto = max(got.rfind(b"\n\n") + 2, got.rfind(b"\r\n\r\n") + 4)
                    if upto > max(read, 3):
                        x, read = self.pick(got[read:upto], body.get("id"), True), upto
                        if x:
                            return r.status, r.headers.get("Mcp-Session-Id"), x
            if len(got) > MOST:
                raise Fault("The answer of the tool server is too long")
            return r.status, r.headers.get("Mcp-Session-Id"), self.pick(got[read:], body.get("id"), "event-stream" in kind)
        except (OSError, ssl.SSLError, http.client.HTTPException, ValueError) as e:
            raise Fault("The tool server took too long" if isinstance(e, TimeoutError) else "The tool server could not be reached") from None
        finally:
            c.close()

    @staticmethod
    def pick(raw, n, stream):
        text = raw.decode(errors="replace").replace("\r\n", "\n")
        texts = ["\n".join(l[5:].lstrip(" ") for l in e.split("\n") if l.startswith("data:")) for e in text.split("\n\n")[:-1 if not text.endswith("\n\n") else None]] if stream else [text]
        for t in texts:
            try:
                x = json.loads(t)
            except (ValueError, RecursionError):
                continue
            if isinstance(x, dict) and ("result" in x or "error" in x) and x.get("id") in (n, None):
                return x
        return None

    def ask(self, method, params, name=None, end=None):
        end = end or time.monotonic() + self.seconds
        for _ in range(3):
            self.n += 1
            if self.era != "old":
                status, _, x = self.send(dict(jsonrpc="2.0", id=self.n, method=method, params={**params, "_meta": {"io.modelcontextprotocol/protocolVersion": NEW, "io.modelcontextprotocol/clientInfo": WHO, "io.modelcontextprotocol/clientCapabilities": {}}}),
                                         {"MCP-Protocol-Version": NEW, "Mcp-Method": method, **({"Mcp-Name": name} if name else {})}, end)
                code = ((x or {}).get("error") or {}).get("code") if isinstance((x or {}).get("error"), dict) else None
                if self.era is None and (status in (400, 404, 405, 406) or code) and code not in MODERN and not (x and "result" in x):
                    self.era = "old"; self.hello(end)       # nothing was done yet: the server did not take the request
                    continue
                self.era = "new"
            else:
                status, _, x = self.send(dict(jsonrpc="2.0", id=self.n, method=method, params=params), self.old(), end)
                if status == 404 and self.session:          # the session has ended
                    self.hello(end); continue
            if status in (401, 403):
                raise Fault("The tool server did not accept the key")
            if x is None:
                raise Fault(f"The tool server gave no answer that can be read ({status})")
            if "error" in x:
                raise Fault("The tool server refused: " + str(x["error"].get("message") if isinstance(x["error"], dict) else "")[:300])
            if not isinstance(x["result"], dict):
                raise Fault("The tool server gave no answer that can be read")
            return x["result"]
        raise Fault("The tool server gave no answer that can be read")

    def old(self):
        return {"MCP-Protocol-Version": self.version, **({"Mcp-Session-Id": self.session} if self.session else {})}

    def hello(self, end):
        self.n += 1
        status, self.session, x = self.send(dict(jsonrpc="2.0", id=self.n, method="initialize", params=dict(protocolVersion=OLD, capabilities={}, clientInfo=WHO)), {}, end)
        if status in (401, 403):
            raise Fault("The tool server did not accept the key")
        if not x or not isinstance(x.get("result"), dict):
            raise Fault("There is no tool server at that address")
        v = x["result"].get("protocolVersion")
        self.version = v if isinstance(v, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", v) else OLD
        self.send(dict(jsonrpc="2.0", method="notifications/initialized"), self.old(), end)

    def tools(self):
        """[{name, note, schema}]"""
        out, more, end = [], {}, time.monotonic() + self.seconds       # for all pages of the list together
        for _ in range(10):
            r = self.ask("tools/list", more, end=end)
            for t in r.get("tools") if isinstance(r.get("tools"), list) else []:
                if isinstance(t, dict) and isinstance(t.get("name"), str) and 0 < len(t["name"]) <= 128:
                    out.append(dict(name=t["name"], note=str(t.get("description") or t.get("title") or "")[:4000], schema=t["inputSchema"] if isinstance(t.get("inputSchema"), dict) else {}))
            if not isinstance(r.get("nextCursor"), str) or len(out) >= 200:
                break
            more = {"cursor": r["nextCursor"]}
        return out[:200]

    def call(self, name, given):
        """(whether it worked, its words). Pictures, sounds and links are named, not passed on."""
        r = self.ask("tools/call", {"name": name, "arguments": given}, name)
        if r.get("resultType", "complete") != "complete":
            raise Fault("The tool asked for something that only a person can give")
        said = []
        for x in r.get("content") if isinstance(r.get("content"), list) else []:
            if isinstance(x, dict):
                inner = x.get("resource") if isinstance(x.get("resource"), dict) else {}
                said.append(str(x["text"]) if x.get("type") == "text" and "text" in x else str(inner["text"]) if "text" in inner else f"({str(x.get('type'))[:20]})")
        if not said and "structuredContent" in r:
            said = [json.dumps(r["structuredContent"], ensure_ascii=False)]
        return not r.get("isError"), "\n".join(said)
