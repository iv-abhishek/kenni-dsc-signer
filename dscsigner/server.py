"""Local app server.

Listens on 127.0.0.1 only, on a random port, and every API call must carry a
random per-launch token. Nothing is sent anywhere else: the app makes no
network connections at all.
"""

import hmac
import json
import mimetypes
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from dscsigner import APP_NAME, __version__, drivers, pdfops

MAX_BODY = 200 * 1024 * 1024  # dropped PDFs travel in the request body


def resource_dir():
    base = getattr(sys, "_MEIPASS", None)  # PyInstaller bundle
    if base:
        return os.path.join(base, "dscsigner", "ui")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")


def worker_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--worker"]
    return [sys.executable, "-m", "dscsigner", "--worker"]


def run_worker(job, timeout):
    """Run one job in the isolated worker process and return its result."""
    env = dict(os.environ)
    if not getattr(sys, "frozen", False):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    try:
        proc = subprocess.run(
            worker_command(),
            input=json.dumps(job).encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "code": "timeout",
            "error": "The token did not answer in time. Unplug it, plug it back in and try again.",
        }
    except OSError as exc:
        return {"ok": False, "code": "error", "error": "Could not start the token worker: %s" % exc}
    try:
        result = json.loads(proc.stdout.decode("utf-8"))
        if isinstance(result, dict):
            return result
    except ValueError:
        pass
    return {
        "ok": False,
        "code": "driver_crashed",
        "error": "The token driver stopped unexpectedly (exit code %s)." % proc.returncode,
    }


class ApiError(Exception):
    def __init__(self, message, status=400, code="error"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


class AppState:
    def __init__(self):
        self.token = secrets.token_urlsafe(32)
        # The window is opened with a one-time launch code, never the token
        # itself, so the token does not appear in a URL or process listing.
        self.launch_code = secrets.token_urlsafe(32)
        self.launch_deadline = time.monotonic() + 120
        self.docs = {}
        self.lock = threading.Lock()
        self.tmpdir = tempfile.mkdtemp(prefix="dscsigner-")
        self.window = None  # pywebview window, when running inside one
        self.on_quit = None
        self.port = None

    def redeem_launch_code(self, code):
        with self.lock:
            valid = (
                self.launch_code is not None
                and time.monotonic() <= self.launch_deadline
                and isinstance(code, str)
                and hmac.compare_digest(code.encode("utf-8"), self.launch_code.encode("utf-8"))
            )
            self.launch_code = None  # single use, whether or not it matched
        return self.token if valid else None

    def cleanup(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # ------------------------------------------------------------ documents

    def open_doc(self, path, display_name=None, temp=False):
        path = os.path.realpath(os.path.expanduser(path))
        if not os.path.isfile(path):
            raise ApiError("That file does not exist.")
        with open(path, "rb") as f:
            if f.read(1024).lstrip()[:5] != b"%PDF-":
                raise ApiError("That file is not a PDF.")
        try:
            info = pdfops.doc_info(path)
        except Exception as exc:
            raise ApiError("This PDF could not be opened (%s)." % type(exc).__name__)
        if info["page_count"] == 0:
            raise ApiError("This PDF has no pages.")
        doc_id = uuid.uuid4().hex
        name = display_name or os.path.basename(path)
        if temp:
            out_dir = os.path.expanduser("~/Downloads")
            if not os.path.isdir(out_dir):
                out_dir = os.path.expanduser("~")
        else:
            out_dir = os.path.dirname(path)
        doc = {
            "id": doc_id,
            "path": path,
            "name": name,
            "temp": temp,
            "info": info,
            "suggested_output": self.suggest_output(out_dir, name),
        }
        with self.lock:
            self.docs[doc_id] = doc
        return doc

    @staticmethod
    def suggest_output(out_dir, name):
        stem, ext = os.path.splitext(name)
        if stem.endswith("_signed"):
            stem = stem[: -len("_signed")]
        candidate = os.path.join(out_dir, "%s_signed.pdf" % stem)
        n = 2
        while os.path.exists(candidate):
            candidate = os.path.join(out_dir, "%s_signed_%d.pdf" % (stem, n))
            n += 1
        return candidate

    def get_doc(self, doc_id):
        with self.lock:
            doc = self.docs.get(doc_id)
        if doc is None:
            raise ApiError("That document is no longer open.", 404)
        return doc

    @staticmethod
    def public_doc(doc):
        return {
            "id": doc["id"],
            "name": doc["name"],
            "path": "" if doc["temp"] else doc["path"],
            "page_count": doc["info"]["page_count"],
            "pages": [
                {"width": p["width"], "height": p["height"]} for p in doc["info"]["pages"]
            ],
            "suggested_output": doc["suggested_output"],
        }

    # -------------------------------------------------------------- dialogs

    def _webview_dialog(self, kind, **kwargs):
        import webview

        dialog_enum = getattr(webview, "FileDialog", None)
        if dialog_enum is not None:
            dialog_type = getattr(dialog_enum, kind)
        else:
            dialog_type = getattr(webview, "%s_DIALOG" % kind)
        return self.window.create_file_dialog(dialog_type, **kwargs)

    def choose_file(self, kind):
        """kind: 'pdf' or 'driver'. Returns a path or None if cancelled."""
        if self.window is not None:
            try:
                if kind == "pdf":
                    types = ("PDF documents (*.pdf)",)
                else:
                    types = ("Token drivers (*.dylib;*.so)", "All files (*.*)")
                result = self._webview_dialog("OPEN", file_types=types)
                if not result:
                    return None
                return result[0] if isinstance(result, (list, tuple)) else result
            except Exception:
                pass
        if sys.platform == "darwin":
            if kind == "pdf":
                script = 'POSIX path of (choose file with prompt "Choose a PDF to sign" of type {"com.adobe.pdf"})'
            else:
                script = 'POSIX path of (choose file with prompt "Choose the token driver (.dylib) file" default location POSIX file "/usr/local/lib")'
            return self._osascript(script)
        raise ApiError("File dialogs are not available here. Drop the file onto the window instead.")

    def choose_save(self, suggested):
        directory = os.path.dirname(suggested)
        name = os.path.basename(suggested)
        if self.window is not None:
            try:
                result = self._webview_dialog(
                    "SAVE",
                    directory=directory,
                    save_filename=name,
                    file_types=("PDF documents (*.pdf)",),
                )
                if not result:
                    return None
                return result[0] if isinstance(result, (list, tuple)) else result
            except Exception:
                pass
        if sys.platform == "darwin":
            script = (
                "POSIX path of (choose file name with prompt \"Save signed PDF as\" "
                "default name %s default location POSIX file %s)"
                % (_as_quote(name), _as_quote(directory))
            )
            return self._osascript(script)
        raise ApiError("Save dialogs are not available here.")

    @staticmethod
    def _osascript(expression):
        try:
            proc = subprocess.run(
                ["/usr/bin/osascript", "-e", "tell me to activate", "-e", expression],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=600,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ApiError("Could not show the file dialog.")
        if proc.returncode != 0:
            return None  # cancelled
        path = proc.stdout.decode("utf-8").strip()
        return path or None


def _as_quote(text):
    return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"')


# ------------------------------------------------------------------ handlers


def api_status(state, body):
    return {"app": APP_NAME, "version": __version__, "platform": sys.platform}


def api_open_dialog(state, body):
    path = state.choose_file("pdf")
    if not path:
        return {"cancelled": True}
    return {"doc": state.public_doc(state.open_doc(path))}


def api_open_path(state, body):
    return {"doc": state.public_doc(state.open_doc(body.get("path", "")))}


def api_signatures(state, body):
    doc = state.get_doc(body.get("doc"))
    try:
        return {"signatures": pdfops.list_signatures(doc["path"])}
    except Exception as exc:
        return {"signatures": [], "error": "%s: %s" % (type(exc).__name__, exc)}


def _is_generic(drv):
    return "opensc" in os.path.basename(drv["path"]).lower()


def api_tokens(state, body):
    """Ask each installed driver what tokens it sees.

    Drivers are asked one at a time, vendor drivers first. Two drivers talking
    to the same USB token at the same moment can lock each other out, which
    makes the token look unplugged. A generic driver (OpenSC) is not asked at
    all once a vendor driver has found a token.
    """
    found = sorted(drivers.find_drivers(), key=_is_generic)
    results = []
    tokens_seen = 0
    for drv in found:
        if drv["unsafe"]:
            results.append(dict(drv, ok=False, code="unsafe_driver", error=drv["unsafe"]))
            continue
        if _is_generic(drv) and tokens_seen:
            continue
        res = run_worker({"cmd": "probe", "lib": drv["path"]}, timeout=25)
        if res.get("ok") and not res.get("tokens") and res.get("slots_total", 0) > 0 and not _is_generic(drv):
            time.sleep(0.7)  # a token that was busy for a moment gets a second look
            res = run_worker({"cmd": "probe", "lib": drv["path"]}, timeout=25)
        res["path"] = drv["path"]
        res["brand"] = drv["brand"]
        res["custom"] = drv["custom"]
        tokens_seen += len(res.get("tokens") or [])
        results.append(res)
    return {"drivers": results}


def api_unlock_certs(state, body):
    """Read certificates from a token that hides them until the PIN is given."""
    job = {
        "cmd": "probe",
        "lib": _known_driver(body.get("lib")),
        "pin": body.get("pin") or "",
        "serial": body.get("serial") or "",
    }
    if not job["pin"]:
        raise ApiError("Enter the token PIN.")
    return run_worker(job, timeout=40)


def api_add_driver(state, body):
    path = body.get("path")
    if not path:
        path = state.choose_file("driver")
        if not path:
            return {"cancelled": True}
    try:
        return {"path": drivers.add_custom_driver(path)}
    except ValueError as exc:
        raise ApiError(str(exc))


def api_accept_driver(state, body):
    path = os.path.realpath(body.get("path") or "")
    if path not in {d["path"] for d in drivers.find_drivers()}:
        raise ApiError("Unknown token driver.")
    drivers.accept_driver(path)
    return {"ok": True}


def _known_driver(path):
    path = os.path.realpath(path or "")
    if path not in {d["path"] for d in drivers.find_drivers() if not d["unsafe"]}:
        raise ApiError("Unknown token driver.")
    return path


def api_choose_output(state, body):
    doc = state.get_doc(body.get("doc"))
    path = state.choose_save(body.get("current") or doc["suggested_output"])
    if not path:
        return {"cancelled": True}
    if not path.lower().endswith(".pdf"):
        path += ".pdf"
    return {"path": path}


def api_sign(state, body):
    doc = state.get_doc(body.get("doc"))
    lib = _known_driver(body.get("lib"))
    output = os.path.realpath(os.path.expanduser(body.get("output") or doc["suggested_output"]))
    if not output.lower().endswith(".pdf"):
        output += ".pdf"
    if os.path.realpath(doc["path"]) == output:
        raise ApiError("Choose a different file name: the original PDF is never overwritten.")
    if not os.path.isdir(os.path.dirname(output)):
        raise ApiError("The folder for the signed PDF does not exist.")

    pages = doc["info"]["pages"]
    placements = []
    if body.get("visible", True):
        frac = body.get("box")
        if not (isinstance(frac, list) and len(frac) == 4):
            raise ApiError("Draw the signature box on the page first.")
        x0, y0, x1, y1 = [float(v) for v in frac]
        if abs(x1 - x0) < 0.02 or abs(y1 - y0) < 0.01:
            raise ApiError("The signature box is too small.")
        scope = body.get("scope", "current")
        current = int(body.get("page", 0))
        if scope == "all":
            targets = list(range(len(pages)))
        elif scope == "first":
            targets = [0]
        elif scope == "last":
            targets = [len(pages) - 1]
        else:
            targets = [current]
        for index in targets:
            if not 0 <= index < len(pages):
                raise ApiError("That page does not exist.")
            placements.append(
                {
                    "page": index,
                    "box": pdfops.screen_box_to_pdf(pages[index], (x0, y0, x1, y1)),
                    "rotation": pages[index]["rotation"],
                }
            )

    job = {
        "cmd": "sign",
        "lib": lib,
        "slot_id": body.get("slot_id"),
        "serial": body.get("serial") or "",
        "cert_id": body.get("cert_id") or "",
        "cert_fingerprint": body.get("cert_fingerprint") or "",
        "pin": body.get("pin"),
        "use_token_prompt": bool(body.get("use_token_prompt")),
        "input": doc["path"],
        "output": output,
        "placements": placements,
        "reason": (body.get("reason") or "")[:200],
        "location": (body.get("location") or "")[:200],
        "appearance": body.get("appearance") or {},
    }
    # One token operation per stamp; allow time for a PIN window on the token side.
    result = run_worker(job, timeout=120 + 20 * max(1, len(placements)))
    job["pin"] = None
    if result.get("ok"):
        signed = state.open_doc(output)
        result["doc"] = state.public_doc(signed)
    return result


def api_reveal(state, body):
    path = os.path.realpath(body.get("path") or "")
    with state.lock:
        known = {d["path"] for d in state.docs.values()}
    if path not in known or not os.path.isfile(path):
        raise ApiError("That file is not available.")
    if sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/open", "-R", path])
    return {"ok": True}


def api_quit(state, body):
    if state.on_quit:
        threading.Timer(0.2, state.on_quit).start()
    return {"ok": True}


ROUTES = {
    "/api/status": api_status,
    "/api/open-dialog": api_open_dialog,
    "/api/open-path": api_open_path,
    "/api/signatures": api_signatures,
    "/api/tokens": api_tokens,
    "/api/unlock-certs": api_unlock_certs,
    "/api/add-driver": api_add_driver,
    "/api/accept-driver": api_accept_driver,
    "/api/choose-output": api_choose_output,
    "/api/sign": api_sign,
    "/api/reveal": api_reveal,
    "/api/quit": api_quit,
}

STATIC = {
    "/": "index.html",
    "/index.html": "index.html",
    "/app.js": "app.js",
    "/style.css": "style.css",
}

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'"
)


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        server_version = "DSCSigner"
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # never log requests (they can carry a PIN)
            pass

        # ---- guards

        def _host_ok(self):
            host = self.headers.get("Host", "")
            allowed = {"127.0.0.1:%d" % state.port, "localhost:%d" % state.port}
            if host not in allowed:
                return False
            origin = self.headers.get("Origin")
            if origin and origin not in {"http://" + h for h in allowed}:
                return False
            return True

        def _token_ok(self, supplied):
            return bool(supplied) and hmac.compare_digest(
                supplied.encode("utf-8"), state.token.encode("utf-8")
            )

        # ---- responses

        def _send(self, status, body, ctype):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, payload):
            self._send(status, json.dumps(payload).encode("utf-8"), "application/json")

        # ---- methods

        def do_GET(self):
            if not self._host_ok():
                return self._json(403, {"ok": False, "error": "Forbidden"})
            url = urlparse(self.path)
            if url.path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if url.path in STATIC:
                path = os.path.join(resource_dir(), STATIC[url.path])
                try:
                    with open(path, "rb") as f:
                        body = f.read()
                except OSError:
                    return self._json(404, {"ok": False, "error": "Not found"})
                ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
                if ctype.startswith("text/") or ctype.endswith("javascript"):
                    ctype += "; charset=utf-8"
                return self._send(200, body, ctype)
            if url.path == "/api/page":
                q = parse_qs(url.query)
                if not self._token_ok((q.get("t") or [""])[0]):
                    return self._json(403, {"ok": False, "error": "Forbidden"})
                try:
                    doc = state.get_doc((q.get("doc") or [""])[0])
                    index = int((q.get("n") or ["0"])[0])
                    width = int((q.get("w") or ["900"])[0])
                    if not 0 <= index < doc["info"]["page_count"]:
                        raise ApiError("No such page", 404)
                    png = pdfops.render_page(doc["path"], index, width)
                except ApiError as exc:
                    return self._json(exc.status, {"ok": False, "error": exc.message})
                except Exception:
                    return self._json(500, {"ok": False, "error": "Could not draw this page."})
                return self._send(200, png, "image/png")
            return self._json(404, {"ok": False, "error": "Not found"})

        def do_POST(self):
            if not self._host_ok():
                return self._json(403, {"ok": False, "error": "Forbidden"})
            url = urlparse(self.path)
            if url.path == "/api/handshake":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    code = json.loads(self.rfile.read(n) if 0 < n <= 4096 else b"{}").get("code")
                except (ValueError, AttributeError):
                    code = None
                token = state.redeem_launch_code(code)
                if token is None:
                    return self._json(403, {"ok": False, "error": "Forbidden"})
                return self._json(200, {"ok": True, "token": token})
            if not self._token_ok(self.headers.get("X-DSC-Token", "")):
                return self._json(403, {"ok": False, "error": "Forbidden"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length < 0 or length > MAX_BODY:
                return self._json(413, {"ok": False, "error": "That file is too large."})
            raw = self.rfile.read(length) if length else b""
            try:
                if url.path == "/api/upload":
                    q = parse_qs(url.query)
                    name = os.path.basename((q.get("name") or ["document.pdf"])[0]) or "document.pdf"
                    if not name.lower().endswith(".pdf"):
                        raise ApiError("Only PDF files can be signed.")
                    folder = tempfile.mkdtemp(dir=state.tmpdir)
                    path = os.path.join(folder, name)
                    with open(path, "wb") as f:
                        f.write(raw)
                    doc = state.open_doc(path, display_name=name, temp=True)
                    return self._json(200, {"ok": True, "doc": state.public_doc(doc)})
                handler = ROUTES.get(url.path)
                if handler is None:
                    return self._json(404, {"ok": False, "error": "Not found"})
                body = json.loads(raw.decode("utf-8")) if raw else {}
                if not isinstance(body, dict):
                    raise ApiError("Bad request.")
                result = handler(state, body)
                if "ok" not in result:
                    result["ok"] = True
                return self._json(200, result)
            except ApiError as exc:
                return self._json(
                    exc.status, {"ok": False, "code": exc.code, "error": exc.message}
                )
            except ValueError:
                return self._json(400, {"ok": False, "error": "Bad request."})
            except Exception as exc:  # last resort; message only, no request data
                return self._json(
                    500, {"ok": False, "error": "Unexpected error: %s" % type(exc).__name__}
                )

    return Handler


def start_server(state):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    httpd.daemon_threads = True
    state.port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd
