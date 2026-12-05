<img src="docs/icon.png" width="96" alt="Kenni DSC Signer icon">

# Kenni DSC Signer

Sign PDFs on a Mac with a USB digital signature (DSC) token. Free and open source.

Open a PDF, drag a box where the signature should go, enter your token PIN.
The signed PDF validates in Adobe Acrobat. No Windows, no virtual machine, no
subscription.

![Kenni DSC Signer window](docs/screenshot.png)

*Screenshot taken with a software test token.*

## Why

Most DSC tokens sold in India ship with tools that assume Windows. On a Mac,
signing a PDF with a ProxKey, HYP2003 or similar token usually means running
Windows in a virtual machine or fighting Acrobat's PKCS#11 settings. This app
talks to the token's own Mac driver directly and does one job: sign PDFs.

## Features

- Finds installed token drivers and lists the signing certificates on each token
- Visible stamp on one page, the first or last page, or every page, or an invisible signature
- Stamps stay upright on rotated (scanned) pages
- Saves a signed copy; your original file is never changed
- Lists signatures already in a PDF and checks they are unchanged
- Warns when a token has few PIN attempts left, so you don't lock it by accident
- Works fully offline. No account, no telemetry, no network connections

## Requirements

- macOS 13 or newer (developed on Apple silicon)
- Your token's Mac driver, installed from the vendor or your DSC provider
- To build from source: Python 3.11 or newer (`brew install python@3.13`)

## Install

**Download:** if a `.dmg` is listed under
[Releases](https://github.com/iv-abhishek/kenni-dsc-signer/releases), open it
and drag **Kenni DSC Signer** to Applications. Release builds are for Apple
silicon Macs (M1 and newer).

Unless the release notes say the build is notarized, macOS will block the
first launch because the app is not signed with an Apple Developer ID:

1. Open the app once and dismiss the warning.
2. Go to System Settings → Privacy & Security, scroll down, and click
   **Open Anyway** next to Kenni DSC Signer.

Before doing that, check the download against the SHA-256 checksum published
with the release: `shasum -a 256 ~/Downloads/Kenni-DSC-Signer-*.dmg`

**Build it yourself** (the safer route, and the only one for Intel Macs):

```
git clone https://github.com/iv-abhishek/kenni-dsc-signer.git
cd kenni-dsc-signer
bash build_mac.sh
open "dist/Kenni DSC Signer.app"
```

Building needs Python 3.11 or newer. The first build downloads the libraries
and takes a few minutes. To run from source without building the app:
`bash build_mac.sh --run`.

## Using it

1. Plug in the token and open the app. Your certificate appears under
   **Token and certificate**. If it doesn't, see [Troubleshooting](docs/TROUBLESHOOTING.md).
2. Click **Open PDF…** or drop a PDF on the window.
3. Drag on the page to draw the signature box. Choose which pages get the stamp.
4. Click **Sign PDF** and enter the token PIN.
5. The signed copy is saved next to the original as `name_signed.pdf`.

Open the signed file in Adobe Acrobat Reader to see the full validity status,
including the issuing authority chain.

## Token support

| Token | Status |
|---|---|
| ProxKey (Watchdata) | Tested on a real token, validated in Adobe Acrobat |
| HYP2003 / ePass2003 (Feitian) | Driver location from vendor documentation; not yet tested |
| SafeNet eToken (Thales) | Driver location from vendor documentation; not yet tested |
| InnaIT (Precision Biometric), Gemalto, Oberthur AWP | Driver location from user reports; not yet tested |
| mToken (Longmai), Trust Key | Driver location unknown; add it by hand |
| Any other PKCS#11 token | Use **My token is not listed…** and pick the driver's `.dylib` file |

Details and how to report a token: [docs/TOKENS.md](docs/TOKENS.md).

## Security and privacy

- The private key never leaves the token. Only a document hash is sent to it.
- The PIN goes to the token for one signing job. It is never stored or logged.
- No network connections of any kind.
- Vendor drivers run in a separate short-lived process, away from the app.

The full threat model, what was reviewed, and known limits are in
[SECURITY.md](SECURITY.md).

## Not there yet

- Password-protected PDFs
- Trusted timestamps and long-term validation (LTV)
- Checking the issuing authority (for example the CCA India chain) inside the app
- Non-Latin text (for example Hindi) in the visible stamp
- Signing into an existing empty signature field
- Batch signing of many files
- A Developer ID signed and notarized download

## How it works

```
dscsigner/worker.py   token work: list certificates, sign (isolated process)
dscsigner/server.py   local service the window talks to (127.0.0.1 only)
dscsigner/pdfops.py   page rendering, box-to-PDF coordinates, signature listing
dscsigner/stamps.py   signature stamp appearance
dscsigner/drivers.py  where token drivers are looked for
dscsigner/ui/         the window's interface
tests/                end-to-end tests against a software token
```

Built on [pyHanko](https://github.com/MatthiasValvekens/pyHanko) (PDF signing),
[python-pkcs11](https://github.com/pyauth/python-pkcs11) (token access),
[pypdfium2](https://github.com/pypdfium2-team/pypdfium2) (page rendering) and
[pywebview](https://github.com/r0x0r/pywebview) (the window).

## How it was built

This project was written with AI assistance (Anthropic's Claude). It is
tested end to end against a software token, and by the maintainer on a real
ProxKey token with the result validated in Adobe Acrobat. It has not had an
independent security audit. See [SECURITY.md](SECURITY.md).

## Contributing

Token test reports are the most useful contribution. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## Disclaimer

This is an independent project. It is not affiliated with or endorsed by any
token manufacturer, certifying authority, or the Controller of Certifying
Authorities. Product names are trademarks of their owners. Whether a signature
is legally valid depends on your certificate and the law that applies to you,
not on this app. A digital signature certificate must only be used by the
person it was issued to.

## License

[MIT](LICENSE)
