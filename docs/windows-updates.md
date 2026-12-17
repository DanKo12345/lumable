# Windows updates

0.4.7 cannot install updates. Install 0.5.0 manually once, or extract the
complete portable ZIP including LumaBLE.portable. From that version onward,
the Windows app downloads only after a click. A second click authorises the
restart. This is separate from Windows Authenticode and does not remove UAC
or SmartScreen.

## Release checklist

1. Build on a clean Windows runner with Windows release check. Verify the
   workflow's previous installer digest, version numbers and artefact names
   when advancing a release. The portable ZIP is made **after** compiling
   Setup. Use `python -m tools.make_portable` for local builds too. It adds
   the portable marker, creates the ZIP with slash-separated paths and runs
   the actual updater unpacker against every file before accepting the build.
   Do not repackage it with Windows PowerShell or Explorer.
2. Fetch the finished ZIP and Setup from the trusted build. Check the commit,
   Windows file versions and SHA-256 values against the build output.
   Test both packages before signing. Do not sign third-party binaries.
3. On the release machine run the following from the repository root in the
   build environment. Substitute the actual version without the leading v.
   Use an empty release directory containing only the two final packages.

       python -m tools.sign_update public
       python -m tools.sign_update sign 0.5.0-beta D:\release

4. Attach **all three** files to the same draft GitHub release, for example
   v0.5.0-beta: LumaBLE-Setup-0.5.0.exe, LumaBLE-0.5.0-beta-windows.zip,
   LumaBLE-update.v1. Do not regenerate or modify either package afterwards.
   Compare the uploaded SHA-256 values with the local files, then publish.
   A missing, expired or corrupt manifest blocks automatic installation.
   The signed record expires after 365 days. Publish a new signed release
   before expiry or direct users to the manual download.
5. On an isolated Windows machine verify both installed and portable upgrades
   from the previous auto-update capable release. Check cancellation, denied
   elevation, locked files, startup and preserved data. Never run these
   installer tests against a developer's real installation.

## Key handling

The Ed25519 public key in app/updates/manifest.py is independent of licensing.
Only the signing tool uses the private key. It is DPAPI-protected at
%LOCALAPPDATA%\LumaBLE-Release\update-v1.dpapi on the original user account.
Do not upload it, including as a CI artefact. Copying that file alone to
another machine is not a usable backup.

Before shipping the first build, run the following interactively, choosing a
new file on offline storage. Keep the passphrase separately. Verify that the
encrypted PKCS#8 backup opens and its public key matches the pinned key.

    python -m tools.sign_update backup E:\LumaBLE-update-backup.pem

Never use a test key in distributed builds. Losing the signing key without
a backup requires a manual installation to establish a new trust anchor.

## Boundaries

- The release feed is for discovery. The download URL is derived from the
  fixed GitHub repository and validated tag, not a URL in release notes.
  Tags outside the signed package naming convention open in the browser.
  An Ed25519 signature covers the version, expiry, sizes and SHA-256 hashes.
- A temporary copy of the current app waits for the original process to
  exit. It checks the package again with a Windows file lock. Only Setup
  requests elevation, and it reuses Inno's registered installation path.
- Portable replacement stages files on the same volume, backs up the old
  executable and _internal directory. If the replacement does not confirm
  startup, the updater stops it before rolling back. If it cannot stop it
  or the file moves fail, it keeps .lumable-swap-*/previous for recovery.
  Keep personal files outside _internal.
  This is not a transaction across a power loss. Setup uses Inno's own
  installation behaviour, not the portable rollback.
- The package directory and the temporary folder both need free space.
  The updater does not modify user data, licence files or scheduled tasks.
