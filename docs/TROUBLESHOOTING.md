# Troubleshooting

## "No token driver found on this Mac"

The app found no driver file. Install your token's Mac driver from the vendor
or your DSC provider, then press **Refresh**. If the driver is installed
somewhere unusual, use **My token is not listed…** and choose its `.dylib`
file. See [TOKENS.md](TOKENS.md).

## "No token detected"

A driver loaded but saw no token. Under the message the app lists each
driver it checked and what that driver said.

- Press **Refresh** again. A token that was busy for a moment can be missed.
- Unplug the token, plug it in again, press **Refresh**.
- Avoid USB hubs if possible; try another port or adapter.
- Close other apps that may be holding the token (the vendor's token manager,
  a browser with the token loaded, a Windows virtual machine with the USB
  device attached).
- Check the token works at all on this Mac:
  `pkcs11-tool --module /path/to/driver.dylib -L` (from `brew install opensc`).

## A driver shows "Could not load this driver"

Usually an Intel-only driver on an Apple silicon Mac, or a driver that
depends on files that are missing. See the Apple silicon section in
[TOKENS.md](TOKENS.md).

## "Driver found, but not loaded"

The driver file can be changed by any user account on this Mac. Some vendor
installers leave it that way (seen with the ProxKey driver). A driver is code
that receives your PIN, so the app asks before loading such a file.

- Click **Use this driver** to accept it. The app remembers that exact file
  and asks again if the file ever changes.
- Or fix the permissions once, after which the app stops asking. For ProxKey:
  `sudo chmod o-w /usr/local/lib/wdProxKeyUsbKeyTool /usr/local/lib/wdProxKeyUsbKeyTool/*.dylib`

## The certificate is listed but greyed out

- **Expired**: the certificate's validity has ended. Renew the DSC.
- **Not for signing**: this is the encryption certificate. Many tokens carry
  two; pick the other one.

## "Wrong PIN"

Stop and check before trying again. Tokens lock after a small number of wrong
attempts, and unlocking needs the vendor's tool or your DSC provider. The app
never retries a PIN by itself.

## The PIN window does not appear

Some tokens show their own PIN window, which can open behind other windows.
Look for it in the Dock or with Mission Control.

## Adobe Acrobat shows "validity unknown"

The signature is intact, but Acrobat does not trust the issuing authority on
your Mac. That is an Acrobat trust setting, not a problem with the signature.
In Acrobat: Signature Properties → Show Signer's Certificate → Trust → Add to
Trusted Certificates, for the root certificate of your certifying authority.

## Hindi or other non-Latin text shows as "?" in the stamp

The visible stamp currently supports Latin characters only. The reason and
location stored inside the signature are not affected.

## "Password-protected PDFs are not supported yet"

Remove the password first (Preview → File → Export, without encryption), then
sign.

## The window says it is "no longer connected to the app"

The window was reloaded. Quit the app and open it again.

## The build fails

- `Python 3.11 or newer is needed`: `brew install python@3.13`.
- Errors while installing libraries: check your internet connection and run
  `bash build_mac.sh` again. Delete the `.venv` folder to start clean.
