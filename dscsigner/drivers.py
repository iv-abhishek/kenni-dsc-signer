"""Find PKCS#11 token drivers installed on this computer.

Nothing here loads a driver. Loading (which runs vendor code) only ever
happens inside the worker process.
"""

import glob
import json
import os
import re
import sys

# Where each brand's Mac driver is normally installed. Entries are only used if
# the file exists. See docs/TOKENS.md for how each path was verified.
KNOWN_DRIVERS = [
    # ProxKey / Watchdata - tested with this app on a real token
    "/usr/local/lib/wdProxKeyUsbKeyTool/libwdpkcs_Proxkey.dylib",
    # HYP2003 / ePass2003 "India" package (Feitian, EnterSafe) - vendor guide
    "/usr/local/lib/libcastle_v2.1.0.0.dylib",
    # ePass2003 international package - unverified
    "/usr/local/lib/libcastle.1.0.0.dylib",
    # SafeNet eToken (Thales, SafeNet Authentication Client) - vendor guides
    "/usr/local/lib/libeTPkcs11.dylib",
    "/Library/Frameworks/eToken.framework/Versions/Current/libeToken.dylib",
    # InnaIT (Precision Biometric) - user report
    "/opt/Precision_Biometric/InnaITDSC/libraries/libInnaITPKCS11Driver.dylib",
    # Gemalto / IDPrime classic client - user report
    "/usr/local/lib/pkcs11/libgclib.dylib",
    "/usr/local/lib/ClassicClient/libgclib.dylib",
    # Oberthur / IDEMIA AWP - user report
    "/usr/local/AWP/lib/libOcsCryptoki.dylib",
    "/Library/AWP/lib/libOcsCryptoki.dylib",
    # Trust Key (Watchdata based) - unverified
    "/usr/local/lib/wdTrustKeyUsbKeyTool/libwdpkcs_TrustKey.dylib",
    "/usr/local/lib/TrustKey/libwdpkcs_TrustKey.dylib",
    # mToken CryptoID (Longmai) - unverified
    "/usr/local/lib/libcryptoid_pkcs11.dylib",
    "/usr/local/lib/libcryptoide_pkcs11.dylib",
    # OpenSC (generic; also drives ePass2003 and many smart cards)
    "/Library/OpenSC/lib/opensc-pkcs11.so",
    "/opt/homebrew/lib/opensc-pkcs11.so",
    "/usr/local/lib/opensc-pkcs11.so",
]

SCAN_DIRS = [
    "/usr/local/lib",
    "/usr/local/lib/*",
    "/usr/local/AWP/lib",
    "/Library/AWP/lib",
    "/opt/*/*/libraries",
    "/Library/Application Support/*/lib",
    "/opt/homebrew/lib/softhsm",
    # Linux locations, used for development and automated tests
    "/usr/lib/softhsm",
]

NAME_RE = re.compile(
    r"(pkcs|p11|castle|cryptoki|cryptoid|etoken|etpkcs|gclib|softhsm)", re.IGNORECASE
)
EXT_RE = re.compile(r"\.(dylib|so)$")
SKIP_RE = re.compile(r"(p11-kit|onepin|pkcs11-spy|libp11\.|wrapper|engine)", re.IGNORECASE)


def unsafe_reason(path):
    """Why a driver file should not be loaded, or '' if it looks fine.

    A driver is code that runs with the user's rights and sees the PIN, so a
    file that any other account on the computer could have replaced is refused.
    """
    try:
        st = os.stat(path)
        parent = os.stat(os.path.dirname(path))
    except OSError:
        return "file cannot be read"
    if st.st_mode & 0o002:
        return "the driver file can be changed by any user account on this computer"
    if (parent.st_mode & 0o002) and not (parent.st_mode & 0o1000):
        return "the driver's folder can be changed by any user account on this computer"
    uid = getattr(os, "getuid", lambda: 0)()
    if st.st_uid not in (0, uid):
        return "the driver file belongs to another user account"
    return ""


def file_sha256(path):
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def accept_driver(path):
    """Remember that the user chose to use this exact driver file.

    The file's SHA-256 is stored, so if the file is ever replaced the app
    asks again instead of loading the new one.
    """
    path = os.path.realpath(path)
    cfg = load_config()
    accepted = cfg.get("accepted_drivers", {})
    accepted[path] = file_sha256(path)
    cfg["accepted_drivers"] = accepted
    save_config(cfg)


def is_accepted(path):
    want = load_config().get("accepted_drivers", {}).get(path)
    if not want:
        return False
    try:
        return file_sha256(path) == want
    except OSError:
        return False


def brand_for(path):
    name = os.path.basename(path).lower()
    m = re.match(r"libwdpkcs_(.+)\.dylib", os.path.basename(path), re.IGNORECASE)
    if m:
        tag = m.group(1)
        if tag.lower() == "proxkey":
            return "ProxKey (Watchdata)"
        return "%s (Watchdata)" % tag
    if "castle" in name:
        return "ePass2003 / HYP2003 (Feitian)"
    if "innait" in name:
        return "InnaIT (Precision Biometric)"
    if "gclib" in name:
        return "Gemalto / IDPrime"
    if "ocscryptoki" in name:
        return "Oberthur / IDEMIA AWP"
    if "etpkcs" in name or "etoken" in name:
        return "SafeNet eToken (Thales)"
    if "cryptoid" in name:
        return "mToken (Longmai)"
    if "opensc" in name:
        return "OpenSC (generic smart cards)"
    if "softhsm" in name:
        return "SoftHSM (software test token)"
    return os.path.basename(path)


def config_dir():
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support/DSCSigner")
    else:
        base = os.path.expanduser("~/.config/dscsigner")
    os.makedirs(base, exist_ok=True)
    return base


def _config_path():
    return os.path.join(config_dir(), "config.json")


def load_config():
    try:
        with open(_config_path(), "r", encoding="utf-8") as f:
            cfg = json.load(f)
            if isinstance(cfg, dict):
                return cfg
    except (OSError, ValueError):
        pass
    return {}


def save_config(cfg):
    tmp = _config_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, _config_path())


def add_custom_driver(path):
    path = os.path.realpath(os.path.expanduser(path))
    if not os.path.isfile(path):
        raise ValueError("That file does not exist.")
    if not EXT_RE.search(path):
        raise ValueError("A token driver is a .dylib (or .so) file.")
    cfg = load_config()
    custom = cfg.get("custom_drivers", [])
    if path not in custom:
        custom.append(path)
    cfg["custom_drivers"] = custom
    save_config(cfg)
    return path


def find_drivers():
    """Installed drivers: [{'path', 'brand', 'custom', 'unsafe'}]. `unsafe` is a
    reason string when the file must not be loaded."""
    found = []
    seen = set()

    def add(p, custom=False):
        if not os.path.isfile(p):
            return
        real = os.path.realpath(p)
        if real in seen:
            return
        seen.add(real)
        found.append(
            {
                "path": real,
                "brand": brand_for(real),
                "custom": custom,
                "unsafe": "" if not unsafe_reason(real) or is_accepted(real) else unsafe_reason(real),
            }
        )

    for p in KNOWN_DRIVERS:
        add(p)
    for pattern in SCAN_DIRS:
        for d in glob.glob(pattern):
            if not os.path.isdir(d):
                continue
            try:
                names = sorted(os.listdir(d))
            except OSError:
                continue
            for n in names:
                if EXT_RE.search(n) and NAME_RE.search(n) and not SKIP_RE.search(n):
                    add(os.path.join(d, n))
    for p in load_config().get("custom_drivers", []):
        add(p, custom=True)
    extra = os.environ.get("DSCSIGNER_EXTRA_DRIVERS", "")
    for p in filter(None, extra.split(os.pathsep)):
        add(p, custom=True)
    return found
