# Vocabpil Mobile App (PWA)

Vocabpil is now an installable **Mobile App (PWA)** for Android and iPhone with automated German vocabulary generation via **GitHub Actions + Gemini**.

## Quick Start (Test on Your Phone Right Now over Wi-Fi)

1. Activate your venv and start the local server:
   ```powershell
   .\venv\Scripts\python.exe server.py
   ```
2. Open the **Phone (Wi-Fi)** URL printed in the terminal (for example `http://192.168.x.x:8000`) on your phone's browser.
3. Tap **Install** / **Add to Home Screen**.

## 24/7 Cloud Mobile App + Automation (Free via GitHub Pages & Actions)

1. Push this repo to GitHub (`vinayakpookat/vocapil`).
2. Enable **GitHub Pages**:
   - Repo **Settings → Pages → Build and deployment → Source: Deploy from a branch**
   - Branch: **`main`**, Folder: **`/docs`** → **Save**
   - Your mobile app URL will be: `https://vinayakpookat.github.io/vocapil/`
3. Download **Android APK** (`Vocabpil.apk`):
   - Built automatically by `.github/workflows/build-apk.yml` and published to **Releases**:
     `https://github.com/vinayakpookat/vocapil/releases/latest/download/Vocabpil.apk`
4. Set GitHub Secrets & Variables (**Settings → Secrets and variables → Actions**):
   - Secret `GEMINI_API_KEY`: your Google Gemini API key (required)
   - Variable `APP_URL`: `https://vinayakpookat.github.io/vocapil/`
   - Secret `NTFY_TOPIC` (recommended): any unique topic name like `vocabpil-vinayak-9482`
   - Optional: keep `TELEGRAM_TOKEN` & `CHAT_ID` if you also want Telegram to send a redirect button (`📱 Open Vocabpil App`) instead of long chat messages.
5. Install the free **ntfy** app on Android/iOS and subscribe to your `NTFY_TOPIC`. When GitHub Actions runs at 8 AM / 6 PM / 10 PM / Sunday, tapping the notification opens the Vocabpil Mobile App directly to the new words!
