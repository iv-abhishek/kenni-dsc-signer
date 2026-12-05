# Security

Kenni DSC Signer handles a token PIN and produces legally meaningful
signatures, so this page says plainly what it protects, what it does not, and
what has been checked.

## Reporting a vulnerability

Please use **Security → Report a vulnerability** on the GitHub repository
(private advisory). Do not open a public issue for a security problem.

## Design

| Concern | What the app does |
|---|---|
| Private key | Stays on the token. The app sends a SHA-256 document hash to the token and receives the signature. |
| PIN | Typed into the app (or the token's own prompt), passed to the token for one job, then dropped. Never written to disk, never logged. |
| Network | The app makes no outbound connections. |
| Vendor drivers | Loaded only in a short-lived worker process, never in the app process. A crashing driver cannot take the app down. |
| Driver files | A driver that is world-writable, sits in a world-writable folder, or belongs to another user account is not loaded until you accept it. The app then pins that file's SHA-256 and asks again if the file changes. |
| Window ↔ app channel | A local service bound to 127.0.0.1 on a random port. Every call needs a random per-launch token. The window is started with a one-time launch code that is exchanged for the token once and then dies, so the token never appears in a URL or process listing. Host and Origin headers are checked, which blocks other websites and DNS rebinding. |
| Interface | Strict Content-Security-Policy, no inline scripts, no remote resources, cannot be framed. All text is inserted as text, never as HTML. |
| Your files | The original PDF is never modified. The signed copy is written to a temporary name and renamed only when complete. |
| Certificate | Re-read from the token at signing time and matched by SHA-256 fingerprint. Expired certificates are refused. |
| PIN lockout | One login attempt per signing job, no silent retries. The app shows the token's "few attempts left" and "last attempt" warnings. |

## What was reviewed

- Manual review of every source file for: authentication of the local
  service, path handling, command execution, HTML injection, PIN handling,
  driver loading and file writes.
- [bandit](https://bandit.readthedocs.io/) static analysis: no medium or high
  severity findings. The low severity notes are deliberate
  (subprocess use with fixed argument lists, and tolerant error handling
  around vendor drivers).
- [pip-audit](https://pypi.org/project/pip-audit/) on the pinned
  dependencies: no known vulnerabilities at the time of the check
  (December 2026).
- End-to-end tests (`tests/`) covering access control, wrong PIN, refusal to
  overwrite the original, signature validity, stamp placement on rotated
  pages and tamper detection.
- Signatures validated independently with poppler's `pdfsig` and with Adobe
  Acrobat (real ProxKey token).

The code was written with AI assistance (Anthropic's Claude), and the review
above was carried out the same way. This is a self-review, not an independent
audit.

## Known limits

- **A compromised Mac is out of scope.** Malware running as your user can
  read keystrokes and use the token while it is unlocked, with this app or
  any other.
- **Vendor drivers are closed-source code** that runs with your rights and
  receives the PIN. Install drivers only from the vendor or your DSC
  provider.
- **The PIN lives briefly in process memory.** Python cannot wipe strings
  from memory.
- **PDFs are parsed by the app.** Rendering uses pdfium (the engine in
  Chrome), in the app process and without an extra sandbox. Prefer signing
  documents from sources you trust.
- **The app does not judge the issuing authority.** "Unchanged since
  signing" means the signed bytes are intact. It does not mean the signer's
  certificate chains to a trusted root or has not been revoked. Use Adobe
  Acrobat for that.
- **No trusted timestamp.** The signing time comes from your Mac's clock.
- **Release DMGs are not Developer ID signed or notarized** unless the
  release notes say so. macOS cannot vouch for where such a download came
  from, so check its SHA-256 checksum against the release page, or build
  from source.
- **Dependencies are pinned by version, not by hash.**
