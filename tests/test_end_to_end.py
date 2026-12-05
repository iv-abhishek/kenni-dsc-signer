"""End-to-end test against a software token (see setup_test_token.sh).

Starts the real app service, talks to it the way the window does, signs PDFs
and checks the results. Uses PIN 123456 on the throwaway SoftHSM token only.
"""

import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dscsigner import pdfops  # noqa: E402

PIN = "123456"
BOX = [0.55, 0.80, 0.92, 0.92]
failures = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        failures.append(name)


def make_pdf(path, pages=1, rotation=0):
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        page = pdf.new_page(595, 842)
        if rotation:
            page.set_rotation(rotation)
    pdf.save(path)
    pdf.close()


def ink_in_box(path, index, frac):
    """Share of non-white pixels inside vs outside the box on the drawn page."""
    from PIL import Image

    im = Image.open(io.BytesIO(pdfops.render_page(path, index, 500))).convert("L")
    w, h = im.size
    x0, y0, x1, y1 = int(frac[0] * w), int(frac[1] * h), int(frac[2] * w), int(frac[3] * h)
    dark = lambda region: sum(region.histogram()[:128])  # noqa: E731
    inside = dark(im.crop((x0 - 2, y0 - 2, x1 + 2, y1 + 2)))
    return inside, dark(im) - inside


def driver_acceptance_checks(work):
    """A driver file other accounts could modify is held back until accepted,
    and held back again if the file changes."""
    from dscsigner import drivers

    cfg_dir = os.path.join(work, "cfg")
    os.mkdir(cfg_dir)
    drivers.config_dir = lambda: cfg_dir
    loose = os.path.join(work, "libloose_pkcs11.so")
    with open(loose, "wb") as f:
        f.write(b"driver v1")
    os.chmod(loose, 0o666)
    os.environ["DSCSIGNER_EXTRA_DRIVERS"] = loose

    def entry():
        return [d for d in drivers.find_drivers() if d["path"] == os.path.realpath(loose)][0]

    check("world-writable driver is held back", bool(entry()["unsafe"]))
    drivers.accept_driver(loose)
    check("accepted driver is allowed", entry()["unsafe"] == "")
    with open(loose, "wb") as f:
        f.write(b"driver v2 (replaced)")
    check("replaced driver is held back again", bool(entry()["unsafe"]))
    os.chmod(loose, 0o644)
    check("driver with normal permissions needs no acceptance", entry()["unsafe"] == "")
    del os.environ["DSCSIGNER_EXTRA_DRIVERS"]


def main():
    work = tempfile.mkdtemp(prefix="dscsigner-test-")
    env = dict(os.environ, PYTHONPATH=ROOT)
    proc = subprocess.Popen(
        [sys.executable, "-m", "dscsigner", "--no-window"], stdout=subprocess.PIPE, text=True, env=env, cwd=ROOT
    )
    try:
        url = proc.stdout.readline().strip()
        base, code = url.split("/#t=")

        def post(path, body=None, token=None, headers=None):
            h = {"Content-Type": "application/json"}
            if token:
                h["X-DSC-Token"] = token
            h.update(headers or {})
            req = urllib.request.Request(base + path, data=json.dumps(body or {}).encode(), headers=h, method="POST")
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")

        # --- access control
        check("wrong launch code is refused", post("/api/handshake", {"code": "nope"})[0] == 403)
        check("launch code is dead after a wrong guess", post("/api/handshake", {"code": code})[0] == 403)
    finally:
        proc.terminate()
        proc.wait(10)

    proc = subprocess.Popen(
        [sys.executable, "-m", "dscsigner", "--no-window"], stdout=subprocess.PIPE, text=True, env=env, cwd=ROOT
    )
    try:
        url = proc.stdout.readline().strip()
        base, code = url.split("/#t=")
        status, res = post("/api/handshake", {"code": code})
        check("launch code gives a session token", status == 200 and res.get("token"))
        token = res.get("token")
        check("launch code cannot be reused", post("/api/handshake", {"code": code})[0] == 403)
        check("no token is refused", post("/api/status")[0] == 403)
        check("wrong token is refused", post("/api/status", token="x")[0] == 403)
        check("foreign Host header is refused", post("/api/status", token=token, headers={"Host": "evil.example"})[0] == 403)
        check("foreign Origin is refused", post("/api/status", token=token, headers={"Origin": "http://evil.example"})[0] == 403)
        check("valid token is accepted", post("/api/status", token=token)[0] == 200)

        # --- token discovery
        _, res = post("/api/tokens", token=token)
        found = [(d, t) for d in res["drivers"] if d.get("ok") for t in d["tokens"] if t["label"] == "TESTTOKEN"]
        check("test token is found", len(found) == 1)
        if not found:
            return
        driver, tok = found[0]
        certs = [c for c in tok["certs"] if c["can_sign"]]
        check("exactly one signing certificate is offered", len(certs) == 1 and certs[0]["cn"] == "TEST SIGNER ONE")
        cert = certs[0]

        def sign(doc, pin=PIN, **extra):
            body = {
                "doc": doc["id"], "lib": driver["path"], "slot_id": tok["slot_id"], "serial": tok["serial"],
                "cert_id": cert["id"], "cert_fingerprint": cert["fingerprint"], "pin": pin,
                "visible": True, "box": BOX, "page": 0, "scope": "current", "reason": "Test 100% & more",
            }
            body.update(extra)
            return post("/api/sign", body, token=token)[1]

        # --- signing
        src = os.path.join(work, "three.pdf")
        make_pdf(src, pages=3)
        _, res = post("/api/open-path", {"path": src}, token=token)
        doc = res["doc"]

        res = sign(doc, pin="000000")
        check("wrong PIN is rejected", res.get("code") == "pin_incorrect")
        check("wrong PIN writes no file", not os.path.exists(doc["suggested_output"]))

        res = sign(doc, output=src)
        check("original file cannot be overwritten", not res.get("ok"))

        res = sign(doc, scope="all")
        check("every-page signing succeeds", res.get("ok") and res.get("signatures") == 3, res)
        out = res.get("output", "")
        sigs = pdfops.list_signatures(out) if out else []
        check("three signatures, all intact", len(sigs) == 3 and all(s["intact"] for s in sigs))
        check("last signature covers the whole file", bool(sigs) and sigs[-1]["covers_whole_file"])
        with open(src, "rb") as f:
            original = f.read()
        with open(out, "rb") as f:
            check("signed file only appends to the original", f.read().startswith(original))

        res = sign(doc, visible=False)
        check("invisible signature succeeds", res.get("ok") and res.get("signatures") == 1, res)

        for rot in (0, 90, 180, 270):
            p = os.path.join(work, "rot%d.pdf" % rot)
            make_pdf(p, rotation=rot)
            d = post("/api/open-path", {"path": p}, token=token)[1]["doc"]
            res = sign(d)
            ok = bool(res.get("ok"))
            inside, outside = ink_in_box(res["output"], 0, BOX) if ok else (0, 1)
            check("rotation %d: stamp lands inside the drawn box" % rot, ok and inside > 200 and outside == 0, (inside, outside))

        # --- tampering is detected
        with open(out, "rb") as f:
            data = bytearray(f.read())
        data[len(original) // 2] ^= 0x01
        bad = os.path.join(work, "tampered.pdf")
        with open(bad, "wb") as f:
            f.write(data)
        try:
            tampered = pdfops.list_signatures(bad)
            check("tampering is detected", any(s["intact"] is not True for s in tampered) or not tampered)
        except Exception:
            check("tampering is detected", True)
    finally:
        proc.terminate()
        proc.wait(10)

    driver_acceptance_checks(work)

    print()
    print("%d failed" % len(failures) if failures else "All checks passed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
