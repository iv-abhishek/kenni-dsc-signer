"""Isolated token worker.

Runs as a short-lived child process. It is the only place a vendor PKCS#11
driver is ever loaded, so a crashing driver cannot take the app down, and the
PIN only lives in this process for the length of one job.

Protocol: one JSON job on stdin, one JSON result on the original stdout.
Vendor drivers often print to stdout, so stdout is redirected to stderr while
the job runs.
"""

import datetime
import io
import json
import os
import sys
import uuid


class JobError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


PKCS11_ERRORS = {
    "PinIncorrect": (
        "pin_incorrect",
        "Wrong PIN. Check it carefully before trying again: tokens lock after a few wrong attempts.",
    ),
    "PinInvalid": ("pin_incorrect", "The token rejected that PIN."),
    "PinLenRange": ("pin_incorrect", "That PIN is too short or too long for this token."),
    "PinLocked": (
        "pin_locked",
        "This token's PIN is locked after too many wrong attempts. It has to be unlocked with the vendor's tool or by your DSC provider.",
    ),
    "PinExpired": ("pin_expired", "This token's PIN has expired. Change it with the vendor's token tool."),
    "TokenNotPresent": ("no_token", "The token is not plugged in."),
    "TokenNotRecognised": ("no_token", "The driver does not recognise this token."),
    "DeviceRemoved": ("no_token", "The token was removed while it was being used."),
    "DeviceError": ("device_error", "The token reported a hardware error. Unplug it, plug it back in and try again."),
    "FunctionCancelled": ("cancelled", "PIN entry was cancelled."),
    "FunctionRejected": ("cancelled", "The request was rejected on the token."),
    "UserNotLoggedIn": ("login_required", "The token needs its PIN for this."),
    "KeyFunctionNotPermitted": (
        "key_not_usable",
        "The token does not allow this key to be used for signing.",
    ),
}


def describe_error(exc):
    if isinstance(exc, JobError):
        return {"ok": False, "code": exc.code, "error": exc.message}
    name = type(exc).__name__
    if name in PKCS11_ERRORS:
        code, msg = PKCS11_ERRORS[name]
        return {"ok": False, "code": code, "error": msg}
    detail = str(exc).strip()
    text = "%s: %s" % (name, detail) if detail else name
    return {"ok": False, "code": "error", "error": text}


# ---------------------------------------------------------------- helpers


def _load_lib(path):
    import pkcs11

    if not os.path.isfile(path):
        raise JobError("no_driver", "Driver file not found: %s" % path)
    try:
        return pkcs11.lib(path)
    except Exception as exc:  # vendor libraries fail in many ways
        raise JobError(
            "driver_load_failed",
            "Could not load this driver (%s: %s)" % (type(exc).__name__, exc),
        )


def _clean(value):
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return str(value).replace("\x00", "").strip()


def _token_flags(token):
    import pkcs11

    f = token.flags
    TF = pkcs11.TokenFlag
    return {
        "login_required": bool(f & TF.LOGIN_REQUIRED),
        "protected_auth": bool(f & TF.PROTECTED_AUTHENTICATION_PATH),
        "pin_initialized": bool(f & TF.USER_PIN_INITIALIZED),
        "pin_count_low": bool(f & TF.USER_PIN_COUNT_LOW),
        "pin_final_try": bool(f & TF.USER_PIN_FINAL_TRY),
        "pin_locked": bool(f & TF.USER_PIN_LOCKED),
    }


def _name_part(name, key):
    try:
        value = name.native.get(key)
    except Exception:
        return ""
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v) for v in value)
    return _clean(value)


def cert_summary(der, obj_id=b"", label=""):
    from asn1crypto import x509

    cert = x509.Certificate.load(der)
    now = datetime.datetime.now(datetime.timezone.utc)
    try:
        usage = sorted(cert.key_usage_value.native) if cert.key_usage_value else []
    except Exception:
        usage = []
    is_ca = bool(cert.ca)
    can_sign = not is_ca and (
        not usage or "digital_signature" in usage or "non_repudiation" in usage
    )
    not_after = cert.not_valid_after
    not_before = cert.not_valid_before
    cn = _name_part(cert.subject, "common_name")
    return {
        "id": (obj_id or b"").hex(),
        "label": _clean(label),
        "cn": cn or _clean(cert.subject.human_friendly),
        "org": _name_part(cert.subject, "organization_name"),
        "subject": _clean(cert.subject.human_friendly),
        "issuer_cn": _name_part(cert.issuer, "common_name")
        or _clean(cert.issuer.human_friendly),
        "serial": format(cert.serial_number, "X"),
        "not_before": not_before.isoformat(),
        "not_after": not_after.isoformat(),
        "expired": now > not_after,
        "not_yet_valid": now < not_before,
        "is_ca": is_ca,
        "key_usage": usage,
        "can_sign": can_sign,
        "fingerprint": cert.sha256.hex(),
    }


def _list_certs(session):
    import pkcs11
    from pkcs11 import Attribute, ObjectClass

    certs = []
    for obj in session.get_objects({Attribute.CLASS: ObjectClass.CERTIFICATE}):
        try:
            der = obj[Attribute.VALUE]
        except Exception:
            continue
        try:
            obj_id = obj[Attribute.ID] or b""
        except Exception:
            obj_id = b""
        try:
            label = obj[Attribute.LABEL] or ""
        except Exception:
            label = ""
        try:
            certs.append(cert_summary(der, obj_id, label))
        except Exception:
            continue
    certs.sort(key=lambda c: (not c["can_sign"], c["expired"], c["cn"].lower()))
    return certs


def _open_session(token, pin, use_token_prompt):
    import pkcs11

    if use_token_prompt:
        return token.open(user_pin=pkcs11.PROTECTED_AUTH)
    if pin is None or pin == "":
        raise JobError("login_required", "Enter the token PIN.")
    return token.open(user_pin=pin)


def _find_token(lib, slot_id, serial):
    tokens = []
    for slot in lib.get_slots(token_present=True):
        try:
            tokens.append((slot, slot.get_token()))
        except Exception:
            continue
    if not tokens:
        raise JobError("no_token", "No token is plugged in for this driver.")
    for slot, token in tokens:
        if serial and _clean(token.serial) == serial:
            return token
    for slot, token in tokens:
        if slot.slot_id == slot_id and not serial:
            return token
    raise JobError(
        "no_token",
        "The token you selected is no longer plugged in. Refresh the token list.",
    )


# ------------------------------------------------------------------ probe


def cmd_probe(job):
    lib = _load_lib(job["lib"])
    pin = job.get("pin")
    info = {
        "manufacturer": _clean(getattr(lib, "manufacturer_id", "")),
        "description": _clean(getattr(lib, "library_description", "")),
        "version": ".".join(str(v) for v in getattr(lib, "library_version", ()) or ()),
    }
    tokens = []
    for slot in lib.get_slots(token_present=True):
        try:
            token = slot.get_token()
        except Exception:
            continue
        entry = {
            "slot_id": slot.slot_id,
            "label": _clean(token.label),
            "serial": _clean(token.serial),
            "manufacturer": _clean(token.manufacturer_id),
            "model": _clean(token.model),
            "flags": _token_flags(token),
            "certs": [],
            "certs_need_pin": False,
        }
        try:
            want_login = bool(pin) and job.get("serial") in (None, "", entry["serial"])
            if want_login:
                session = token.open(user_pin=pin)
            else:
                session = token.open()
            try:
                entry["certs"] = _list_certs(session)
            finally:
                session.close()
        except Exception as exc:
            if pin:
                raise
            entry["cert_error"] = describe_error(exc)["error"]
        if not entry["certs"] and entry["flags"]["login_required"] and not pin:
            entry["certs_need_pin"] = True
        if not entry["certs"] and not entry["flags"]["pin_initialized"] and not entry["label"]:
            continue  # blank, unformatted slot: nothing to sign with
        tokens.append(entry)
    try:
        slots_total = len(lib.get_slots(token_present=False))
    except Exception:
        slots_total = -1
    return {"ok": True, "lib": job["lib"], "info": info, "tokens": tokens, "slots_total": slots_total}


# ------------------------------------------------------------------- sign


def _latin1(text):
    return _clean(text).encode("latin-1", "replace").decode("latin-1")


def _resolve_key(session, cert_id, cert_label, cert_der):
    """Find the private key that belongs to the chosen certificate.

    Returns kwargs for PKCS11Signer (key_id / key_label).
    """
    from asn1crypto import x509
    from pkcs11 import Attribute, ObjectClass

    keys = list(session.get_objects({Attribute.CLASS: ObjectClass.PRIVATE_KEY}))
    if not keys:
        raise JobError(
            "no_key",
            "No private key was found on the token for this certificate.",
        )

    def attr(obj, a):
        try:
            return obj[a]
        except Exception:
            return None

    if cert_id:
        for k in keys:
            if attr(k, Attribute.ID) == cert_id:
                return {"key_id": cert_id}
    # Match on the RSA modulus when the IDs differ.
    try:
        pub = x509.Certificate.load(cert_der).public_key
        if pub.algorithm == "rsa":
            modulus = pub["public_key"].parsed["modulus"].native
            for k in keys:
                m = attr(k, Attribute.MODULUS)
                if m and int.from_bytes(m, "big") == modulus:
                    kid = attr(k, Attribute.ID)
                    if kid:
                        return {"key_id": kid}
                    klabel = attr(k, Attribute.LABEL)
                    if klabel:
                        return {"key_label": klabel}
    except Exception:
        pass
    if cert_label:
        for k in keys:
            if attr(k, Attribute.LABEL) == cert_label:
                return {"key_label": cert_label}
    if len(keys) == 1:
        kid = attr(keys[0], Attribute.ID)
        if kid:
            return {"key_id": kid}
        klabel = attr(keys[0], Attribute.LABEL)
        if klabel:
            return {"key_label": klabel}
    raise JobError(
        "no_key",
        "Could not match a private key on the token to this certificate.",
    )


def _stamp_style(job, rotation):
    from pyhanko import stamp
    from pyhanko.pdf_utils import layout, text

    ap = job.get("appearance") or {}
    lines = ["Digitally signed by", "%(cn)s"]
    if ap.get("show_org") and job.get("org"):
        lines.append("%(org)s")
    if ap.get("show_reason", True) and job.get("reason"):
        lines.append("Reason: %(reason)s")
    if ap.get("show_location", True) and job.get("location"):
        lines.append("Location: %(location)s")
    if ap.get("show_date", True):
        lines.append("Date: %(ts)s")
    from dscsigner.stamps import RotatedTextStampStyle

    return RotatedTextStampStyle(
        stamp_text="\n".join(lines),
        timestamp_format="%d-%b-%Y %H:%M:%S %Z",
        border_width=1,
        background=None,
        text_box_style=text.TextBoxStyle(font_size=10),
        inner_content_layout=layout.SimpleBoxLayoutRule(
            x_align=layout.AxisAlignment.ALIGN_MIN,
            y_align=layout.AxisAlignment.ALIGN_MID,
            margins=layout.Margins(left=4, right=4, top=3, bottom=3),
        ),
        page_rotation=rotation,
    )


def cmd_sign(job):
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers
    from pyhanko.sign import pkcs11 as hanko_p11
    from pkcs11 import Attribute, ObjectClass
    from pkcs11 import exceptions as p11exc

    src = job["input"]
    dst = job["output"]
    with open(src, "rb") as f:
        data = f.read()
    if not data.lstrip()[:5] == b"%PDF-":
        raise JobError("bad_pdf", "That file is not a PDF.")

    placements = job.get("placements") or []
    visible = bool(placements)

    lib = _load_lib(job["lib"])
    token = _find_token(lib, job.get("slot_id"), job.get("serial") or "")
    flags = _token_flags(token)
    if flags["pin_locked"]:
        raise JobError("pin_locked", PKCS11_ERRORS["PinLocked"][1])

    cert_id = bytes.fromhex(job.get("cert_id") or "")
    fingerprint = job.get("cert_fingerprint") or ""

    session = _open_session(token, job.get("pin"), bool(job.get("use_token_prompt")))
    try:
        # Re-read the chosen certificate from the token itself.
        chosen = None
        for obj in session.get_objects({Attribute.CLASS: ObjectClass.CERTIFICATE}):
            try:
                der = obj[Attribute.VALUE]
                summary = cert_summary(der, obj[Attribute.ID] or b"", obj[Attribute.LABEL] or "")
            except Exception:
                continue
            if fingerprint and summary["fingerprint"] == fingerprint:
                chosen = (der, summary, obj[Attribute.LABEL] or "")
                break
            if not fingerprint and cert_id and summary["id"] == cert_id.hex():
                chosen = (der, summary, obj[Attribute.LABEL] or "")
                break
        if chosen is None:
            raise JobError(
                "no_cert",
                "The selected certificate is not on this token any more. Refresh the token list.",
            )
        cert_der, summary, cert_label = chosen
        if summary["expired"] and not job.get("allow_expired"):
            raise JobError(
                "cert_expired",
                "This certificate expired on %s." % summary["not_after"][:10],
            )
        from asn1crypto import x509

        signing_cert = x509.Certificate.load(cert_der)
        key_kwargs = _resolve_key(session, cert_id, cert_label, cert_der)

        def make_signer(raw):
            return hanko_p11.PKCS11Signer(
                session,
                signing_cert=signing_cert,
                other_certs_to_pull=None,  # embed the chain stored on the token
                use_raw_mechanism=raw,
                **key_kwargs,
            )

        text_params = {
            "cn": _latin1(summary["cn"]),
            "org": _latin1(summary["org"]),
            "reason": _latin1(job.get("reason")),
            "location": _latin1(job.get("location")),
        }
        job = dict(job, org=summary["org"])
        reason = _clean(job.get("reason")) or None
        location = _clean(job.get("location")) or None

        raw_mode = False
        signer = make_signer(False)
        targets = placements if visible else [None]
        field_names = []
        for target in targets:
            name = "DSCSigner_%s" % uuid.uuid4().hex[:10]
            attempt = 0
            while True:
                attempt += 1
                writer = IncrementalPdfFileWriter(io.BytesIO(data), strict=False)
                if writer.prev.encrypted:
                    raise JobError(
                        "encrypted",
                        "Password-protected PDFs are not supported yet. Remove the password first.",
                    )
                meta = signers.PdfSignatureMetadata(
                    field_name=name,
                    reason=reason,
                    location=location,
                    md_algorithm="sha256",
                )
                if target is None:
                    spec = fields.SigFieldSpec(sig_field_name=name)
                    style = None
                else:
                    box = tuple(float(v) for v in target["box"])
                    spec = fields.SigFieldSpec(
                        sig_field_name=name, on_page=int(target["page"]), box=box
                    )
                    style = _stamp_style(job, int(target.get("rotation") or 0))
                pdf_signer = signers.PdfSigner(
                    meta, signer=signer, stamp_style=style, new_field_spec=spec
                )
                out = io.BytesIO()
                try:
                    pdf_signer.sign_pdf(
                        writer, output=out, appearance_text_params=text_params
                    )
                except (p11exc.MechanismInvalid, p11exc.FunctionNotSupported):
                    # Older tokens only do raw RSA: hash here, sign on token.
                    if raw_mode or attempt > 1:
                        raise
                    raw_mode = True
                    signer = make_signer(True)
                    continue
                data = out.getvalue()
                field_names.append(name)
                break
    finally:
        try:
            session.close()
        except Exception:
            pass

    tmp = "%s.part-%s" % (dst, uuid.uuid4().hex[:6])
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dst)
    return {
        "ok": True,
        "output": dst,
        "signatures": len(field_names),
        "signer": summary["cn"],
        "raw_mechanism": raw_mode,
    }


HANDLERS = {"probe": cmd_probe, "sign": cmd_sign}


def main():
    raw = sys.stdin.buffer.read()
    out_fd = os.dup(1)
    os.dup2(2, 1)  # anything a driver prints goes to stderr, not into our JSON
    try:
        job = json.loads(raw.decode("utf-8"))
        handler = HANDLERS.get(job.get("cmd"))
        if handler is None:
            raise JobError("bad_job", "Unknown job.")
        result = handler(job)
    except BaseException as exc:  # noqa: BLE001 - must always answer
        result = describe_error(exc)
    try:
        sys.stdout.flush()
    except Exception:
        pass
    os.write(out_fd, json.dumps(result).encode("utf-8"))
    os.close(out_fd)
    os._exit(0)  # skip vendor library teardown, which often crashes
