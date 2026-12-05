# Token support

The app works with any token that has a **PKCS#11 driver for macOS** (a
`.dylib` file installed by the vendor's Mac software). It looks in the usual
locations below, and anywhere else you point it with **My token is not
listed…**.

## Status

| Token | Driver file the app looks for | How the location is known | Signing tested |
|---|---|---|---|
| ProxKey (Watchdata) | `/usr/local/lib/wdProxKeyUsbKeyTool/libwdpkcs_Proxkey.dylib` | Real install, driver 5.0.1, Apple silicon | Yes, validated in Adobe Acrobat |
| HYP2003 (HyperPKI) and ePass2003 "India" package (Feitian) | `/usr/local/lib/libcastle_v2.1.0.0.dylib` | Hypersecu macOS user guide for HYP2003 | No |
| ePass2003, international package | `/usr/local/lib/libcastle.1.0.0.dylib` | Unverified guess | No |
| SafeNet eToken 5110 and others (Thales) | `/usr/local/lib/libeTPkcs11.dylib` | DigiCert and other CA guides for SafeNet Authentication Client | No |
| InnaIT (Precision Biometric) | `/opt/Precision_Biometric/InnaITDSC/libraries/libInnaITPKCS11Driver.dylib` | User report on the Adobe community forum | No |
| Gemalto / IDPrime classic client | `/usr/local/lib/pkcs11/libgclib.dylib` | User report on the Adobe community forum | No |
| Oberthur / IDEMIA AWP | `/usr/local/AWP/lib/libOcsCryptoki.dylib` | User report on the Adobe community forum | No |
| Trust Key | `/usr/local/lib/wdTrustKeyUsbKeyTool/libwdpkcs_TrustKey.dylib` | Unverified guess (Watchdata-style naming) | No |
| mToken CryptoID (Longmai) | `/usr/local/lib/libcryptoid_pkcs11.dylib` | Unverified guess | No |
| OpenSC | `/Library/OpenSC/lib/opensc-pkcs11.so` | OpenSC documentation | No |

The app also scans `/usr/local/lib` and its subfolders for files that look
like token drivers, so a driver in a slightly different place is often found
anyway.

**OpenSC as a fallback:** OpenSC includes its own driver for ePass2003-family
tokens and many smart cards. If the vendor driver gives trouble, installing
OpenSC (`brew install opensc`) may be enough for the app to see the token.

## Apple silicon

Some older vendor drivers are Intel-only and cannot be loaded by an Apple
silicon build of the app. If your driver loads in the vendor's own tool but
the app reports that it could not load it, check the file:

```
file /path/to/the/driver.dylib
```

It should list `arm64`. If it lists only `x86_64`, ask the vendor for a newer
Mac driver.

## Finding your driver file

1. Look in `/usr/local/lib` for a folder or file named after your token.
2. Check the vendor's instructions for "Adobe Acrobat PKCS#11 module" or
   "Firefox security device" on Mac. The path they tell you to enter there is
   the driver file.
3. In the app, click **My token is not listed…** and choose that file.

## Reporting a token

Open an issue with:

- Token brand and model
- Driver version and the full path of the `.dylib`
- Mac model and macOS version
- Whether the certificate was listed, whether signing worked, and whether
  Adobe Acrobat accepted the signature
- If something failed, the exact message the app showed

Never include your PIN, and you don't need to include your certificate.

## Testing without a real certificate

A blank token can be tested with a self-made test certificate, and the whole
app can be tested with a software token. See `tests/setup_test_token.sh`.
Signatures made with test certificates have no legal value.
