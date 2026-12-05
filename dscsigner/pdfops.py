"""PDF viewing helpers: page geometry, rendering, existing signatures."""

import io
import threading

_PDFIUM_LOCK = threading.Lock()  # pdfium is not thread-safe


def _open(path):
    import pypdfium2 as pdfium

    return pdfium.PdfDocument(path)


def doc_info(path):
    """Page count and, per page, the displayed size plus what is needed to
    convert a box drawn on screen into PDF coordinates."""
    with _PDFIUM_LOCK:
        pdf = _open(path)
        try:
            pages = []
            for i in range(len(pdf)):
                page = pdf[i]
                width, height = page.get_size()
                rotation = int(page.get_rotation()) % 360
                left, bottom, right, top = page.get_cropbox()
                pages.append(
                    {
                        "width": float(width),
                        "height": float(height),
                        "rotation": rotation,
                        "box": [float(left), float(bottom), float(right), float(top)],
                    }
                )
                page.close()
            return {"page_count": len(pages), "pages": pages}
        finally:
            pdf.close()


def render_page(path, index, pixel_width):
    pixel_width = max(100, min(int(pixel_width), 4000))
    with _PDFIUM_LOCK:
        pdf = _open(path)
        try:
            try:
                pdf.init_forms()  # needed for signature stamps to be drawn
            except Exception:
                pass
            page = pdf[index]
            width, _ = page.get_size()
            bitmap = page.render(scale=pixel_width / float(width))
            image = bitmap.to_pil()
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            page.close()
            return buf.getvalue()
        finally:
            pdf.close()


def screen_box_to_pdf(page, frac):
    """Convert a box drawn on the displayed page into PDF user space.

    `frac` is (x0, y0, x1, y1) as fractions of the displayed page, measured
    from its top-left corner. Returns (x1, y1, x2, y2) in PDF points.
    """
    left, bottom, right, top = page["box"]
    w = right - left
    h = top - bottom
    rot = page["rotation"]

    def point(u, v):
        if rot == 90:
            return left + v * w, bottom + u * h
        if rot == 180:
            return right - u * w, bottom + v * h
        if rot == 270:
            return right - v * w, top - u * h
        return left + u * w, top - v * h

    u0, v0, u1, v1 = [min(1.0, max(0.0, float(x))) for x in frac]
    ax, ay = point(u0, v0)
    bx, by = point(u1, v1)
    box = (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))
    return tuple(round(c, 2) for c in box)


def list_signatures(path):
    """Existing signatures in a PDF, with an integrity check.

    Trust in the issuing authority is not evaluated here (no network access,
    no built-in root list). `intact` answers one question only: has the
    signed content changed since it was signed.
    """
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext
    import logging

    for noisy in ("pyhanko", "pyhanko_certvalidator"):
        logging.getLogger(noisy).setLevel(logging.CRITICAL)

    results = []
    with open(path, "rb") as f:
        reader = PdfFileReader(f, strict=False)
        if reader.encrypted:
            return results
        for sig in reader.embedded_signatures:
            entry = {
                "field": sig.field_name,
                "signer": "",
                "issuer": "",
                "time": "",
                "intact": None,
                "covers_whole_file": None,
                "error": "",
            }
            try:
                cert = sig.signer_cert
                if cert is not None:
                    subj = cert.subject.native
                    entry["signer"] = str(
                        subj.get("common_name") or cert.subject.human_friendly
                    )
                    iss = cert.issuer.native
                    entry["issuer"] = str(
                        iss.get("common_name") or cert.issuer.human_friendly
                    )
                ts = sig.self_reported_timestamp
                if ts is not None:
                    entry["time"] = ts.isoformat()
            except Exception as exc:  # malformed signature objects
                entry["error"] = "%s: %s" % (type(exc).__name__, exc)
            try:
                vc = ValidationContext(allow_fetching=False, trust_roots=[])
                status = validate_pdf_signature(sig, vc)
                entry["intact"] = bool(status.intact and status.valid)
                level = getattr(status.coverage, "name", "")
                entry["covers_whole_file"] = level == "ENTIRE_FILE"
                entry["coverage"] = level
            except Exception as exc:
                entry["error"] = "%s: %s" % (type(exc).__name__, exc)
            results.append(entry)
    return results
