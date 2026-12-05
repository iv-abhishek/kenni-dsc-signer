# Making a release

## Unsigned DMG

```
bash build_mac.sh --dmg
```

This writes `dist/Kenni-DSC-Signer-<version>-<arch>.dmg` and a `.sha256`
file next to it. Upload both to a GitHub release and paste the checksum into
the release notes. Users will need the **Open Anyway** step described in the
README.

The version comes from `dscsigner/__init__.py`. The DMG only runs on the
processor type it was built on (`arm64` for Apple silicon).

## Developer ID signed and notarized DMG

This removes the Gatekeeper warning for users. It needs a paid Apple
Developer account. This path has not been tested yet.

1. In Xcode → Settings → Accounts → Manage Certificates, create a
   **Developer ID Application** certificate.
2. Store notarization credentials in your keychain once (you will be asked
   for an app-specific password from appleid.apple.com):
   `xcrun notarytool store-credentials kenni-notary --apple-id YOU@example.com --team-id TEAMID`
3. Build:

```
CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)" \
NOTARY_PROFILE="kenni-notary" \
bash build_mac.sh --dmg
```

The name on the certificate is shown to users by macOS as the developer.

The app is signed with the entitlements in `packaging/entitlements.plist`.
Library validation is disabled there on purpose: token drivers are vendor
libraries signed by other teams, and the app could not load them otherwise.
