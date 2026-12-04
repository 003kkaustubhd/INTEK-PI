# INTEK-PI Installation, Signing, Upgrade & Rollback Guide (M9)

## 1. Installing INTEK-PI

### Windows 10 / 11
1. Download `INTEK-PI_<version>_x64-setup.exe` (NSIS, recommended) or `.msi` and `SHA256SUMS-windows.txt` from the GitHub Release.
2. Verify checksum: `Get-FileHash INTEK-PI_<version>_x64-setup.exe -Algorithm SHA256`.
3. Run the installer (installs per-user by default — no Administrator privileges required; no Python installation required).
4. **Uninstall:** Use Windows *Installed Apps / Add or Remove Programs*. The NSIS pre-uninstall hook automatically stops `intek-pi-worker.exe` / `intek-pi-backend.exe` and removes the `HKCU\...\Run\INTEK-PI-BackgroundWorker` logon entry. User data in `%APPDATA%\com.intek.intekpi\` and reports in `Desktop\INTEK-PI Reports` are preserved unless you click **Delete everything** in Settings first.

### Linux (Ubuntu / Debian & AppImage)
- **DEB:** `sudo apt install ./intek-pi_<version>_amd64.deb` (pulls `libwebkit2gtk-4.1-0` and recommends `tesseract-ocr`). Removing the package cleanly disables and removes `~/.config/systemd/user/intek-pi-worker.service`.
- **AppImage:** `chmod +x intek-pi_<version>_amd64.AppImage && ./intek-pi_<version>_amd64.AppImage`. To remove the background worker before deleting an AppImage, click **Unregister worker** in **Automation**.

## 2. Tesseract OCR Decision (M9)
- **Linux DEB:** Declared in `recommends: ["tesseract-ocr"]` so `apt` installs it automatically without bloating the package or redistributing system libraries.
- **Windows & Linux AppImage:** INTEK-PI auto-detects Tesseract in this order:
  1. Custom `KPI_TESSERACT` environment variable.
  2. Bundled `tesseract/` folder placed next to the installed `intek-pi-backend` executable (optional enterprise/commercial bundle drop-in).
  3. System `PATH` or standard `C:\Program Files\Tesseract-OCR\tesseract.exe` (UB Mannheim Apache-2.0 build).
- If Tesseract is not installed, all non-OCR formats (CSV, XLSX/XLS, DOCX, text PDF, SQLite/SQL, JSON/TXT) work 100% normally, and scanned PDFs/images display a clear install hint.

## 3. Code Signing & GitHub Actions Secrets
Never commit certificates, private keys, or passwords to Git. Configure these **GitHub Actions repository secrets** for signed releases (`.github/workflows/release.yml`):

| Secret | Platform | Purpose |
|---|---|---|
| `WINDOWS_CERTIFICATE` | Windows | Base64-encoded `.pfx` Authenticode code-signing certificate |
| `WINDOWS_CERTIFICATE_PASSWORD` | Windows | Passphrase for the `.pfx` certificate |
| `GPG_PRIVATE_KEY` | Linux | ASCII-armored GPG private key for signing `SHA256SUMS-linux.txt` |
| `GPG_PASSPHRASE` | Linux | Passphrase for the GPG key |
| `GOOGLE_OAUTH_CLIENT_JSON` | Windows & Linux | Optional Google Desktop OAuth client JSON bundled into sidecars at release time so end users get 1-click **Sign in with Google** with zero JSON setup |

### Windows Certificate Options & Cost Implications
- **OV (Organization Validation) Code Signing (DigiCert / Sectigo / SSL.com):** ~\$200–\$450/year (hardware token or cloud HSM required since June 2023 CA/B Forum rules). Builds SmartScreen reputation over time.
- **Azure Trusted Signing (Microsoft):** ~\$10/month (Basic tier), native GitHub Actions integration, immediate SmartScreen reputation for verified organizations. **Recommended for commercial launch.**
- **EV (Extended Validation) Code Signing:** ~\$400–\$650/year (HSM/cloud HSM), immediate SmartScreen reputation.

## 4. Manual Updates, Backup & Rollback
INTEK-PI has **no auto-updater** and never checks the internet for updates.

### Upgrading
1. Close INTEK-PI (and stop any running scheduled job).
2. **Back up your app-data folder** (optional but recommended):
   - Windows: copy `%APPDATA%\com.intek.intekpi\intek_pi.db` to a backup location.
   - Linux: copy `~/.local/share/com.intek.intekpi/intek_pi.db`.
3. Run the newer installer over the existing installation. On launch, INTEK-PI automatically runs forward SQLite schema migrations while preserving all settings, mapping profiles, recipes, and history.

### Rollback
1. Uninstall the newer version (your data directory is preserved).
2. Reinstall the previous version installer.
3. If a newer version bumped the SQLite schema version, restore your backed-up `intek_pi.db` from step 2 before launching the older version.
