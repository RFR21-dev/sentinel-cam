# Sentinel CAM — Smart IoT Security Camera

Single-camera engineering prototype for AI Thinker ESP32-CAM (Arduino-ESP32 3.x), a Python cloud relay, and a responsive browser dashboard. No PC is required after deployment. Use only to monitor places you are authorized to monitor.

## 1. What is included
- `firmware/SentinelCAM/SentinelCAM.ino`: full camera firmware; built-in ESP32 libraries only.
- `firmware/SentinelCAM/secrets.h`: local configuration placeholders (never upload edited credentials).
- `firmware/SentinelCAM/cloud_ca.h`: public CA trust anchors for Let's Encrypt and Google Trust Services. TLS verification is mandatory; no `setInsecure()`.
- `server/app.py`: WSGI backend, authentication, JPEG relay, camera controls, motion alerts.
- `server/dashboard.html`, `login.html`, `static/`: responsive website.
- `server/test_app.py`: local automated test, uses synthetic JPEGs.
- `render.yaml`: optional Render Blueprint; manual deployment instructions below are sufficient.

## 2. Cloud deployment (first)
1. Extract the ZIP. Create a **private** GitHub repository named `sentinel-cam`. Upload the unedited project contents, so `server/` is at the repository root. Do not upload your ESP32 backup or real credentials. Keep `secrets.h` local after editing. The placeholder version in this ZIP contains no real secrets.
2. Go to https://dashboard.render.com/ → New → Web Service → connect the repository.
3. Select Python, Root Directory `server`, Build Command `pip install -r requirements.txt`, Start Command `gunicorn --workers 1 --threads 4 --timeout 30 --bind 0.0.0.0:$PORT app:app`, Health Check Path `/health`, and Free for prototype testing (or paid for more reliable service). Keep exactly one instance/worker because the current state lives in RAM.
4. Under Environment Variables set:

| Name | Value |
|---|---|
| ADMIN_PASSWORD | Your unique strong password (16+ characters) |
| DEVICE_TOKEN | A random 64-character hexadecimal token |
| SESSION_SECRET | A DIFFERENT random 64-character hexadecimal token |
| TELEGRAM_BOT_TOKEN | Optional; leave unset for now |
| TELEGRAM_CHAT_ID | Optional; leave unset for now |

Windows CMD: generate the two independent tokens locally using the Python you previously installed:

```cmd
py -c "import secrets; print('DEVICE_TOKEN='+secrets.token_hex(32)); print('SESSION_SECRET='+secrets.token_hex(32))"
```

5. Deploy. Copy your actual HTTPS URL from Render. Open that URL and sign in using ADMIN_PASSWORD. The dashboard will show Offline until the camera starts. Do not use a made-up domain.

## 3. Program ESP32-CAM
1. Keep your original `esp32_backup.bin` safe. Save your working AP CameraWebServer sketch separately. This new firmware replaces the AP firmware; it does not retain a local web server.
2. Open `firmware/SentinelCAM/SentinelCAM.ino` as its own sketch in Arduino IDE (do NOT paste into CameraWebServer). The three headers are automatically included from the same directory.
3. Edit `secrets.h`: set WIFI_NAME to your internet-connected 2.4 GHz network, WIFI_PASSWORD, CLOUD_URL to the exact HTTPS URL with no path, DEVICE_TOKEN to the same token as Render. Escape `"` and `\` in C++ string values if your credentials contain them. No Telegram credentials are stored in the ESP32.
4. Board: AI Thinker ESP32-CAM; port COM8 if unchanged; upload speed 115200 if available; 4 MB flash; PSRAM enabled if selectable. Huge APP (3MB No OTA) if needed. Arduino-ESP32 3.x recommended. No additional Arduino library needed.
5. Upload, then reset. Open Serial Monitor at 115200. Expected messages: `Sentinel CAM: connecting to Wi-Fi and syncing clock...` followed by `Cloud online | IP: ... | free heap: ...` when a frame is accepted. If your programming adapter does not auto-reset, exit download mode (release GPIO0 from GND) and reset.
6. Visit the Render HTTPS URL, log in, and wait for a current frame. Test using a phone on mobile data (not the same Wi-Fi). Camera must have power and internet; phone also needs internet. A stable regulated 5 V supply through the proper 5 V input, rated around 1–2 A, is recommended; do not apply 5 V to 3.3 V or GPIO pins. Keep the board ventilated, especially when using flash.

## 4. Dashboard and motion
- Camera sends a JPEG over authenticated HTTPS, then receives requested settings. Browser fetches the latest frame only; no audio, high-frame-rate video codec, or recording. Default QVGA and target 1 FPS. 1–3 FPS are targets, not guaranteed (TLS and link speed can reduce actual FPS). No PSRAM means VGA is disabled in firmware.
- Capture downloads the current JPEG. Flash toggles GPIO4; the server automatically requests OFF after 30 seconds and device turns off on communication failure. Do not use the SD card simultaneously. The timeout is best-effort; not a safety-rated lighting controller.
- Brightness, contrast, resolution, and target FPS are controllable. Actual resolution is displayed. Controls take effect on subsequent device uploads.
- Motion detection: resize frames to 48×36 grayscale; count pixels whose absolute change is >=24 intensity levels. Two consecutive frames above the selected changed-pixel percentage trigger an event; 30-second cooldown. Global lighting changes, shadows and moving objects can trigger alerts; slow or small movement can be missed. Sensitivity threshold lower = more sensitive. Temporarily disarmed/suppressed for five seconds after camera-setting changes. This is not AI person recognition.
- Latest frame and 50 motion events are held in memory only, reset on server restart. No long-term storage or recording. Server login cookie expires in 12 hours. Logout clears browser cookie; change SESSION_SECRET to revoke outstanding cookies. Use one device, one admin and one server instance. Free hosting is unsuitable for guaranteed monitoring; can restart/spin down, has usage limits and might suspend. Paid hosting is still not a certified alarm system.
- Bandwidth: 20 KB JPEG at 1 FPS ≈1.73 GB/day camera upload before protocol overhead; viewing also consumes server outbound bandwidth. Actual frame sizes and FPS vary. Consider lower resolution and a suitable data plan.

## 5. Telegram notifications (optional)
1. Open https://t.me/BotFather → `/newbot`; create a bot and copy its token. Start a private chat with your new bot and send `/start`.
2. To find the chat ID without entering the bot token in a browser URL, run this local Python command in CMD and paste the token when prompted. It prints chat IDs only:

```cmd
py -c "import getpass,json,urllib.request; t=getpass.getpass('Bot token: '); d=json.load(urllib.request.urlopen('https://api.telegram.org/bot'+t+'/getUpdates',timeout=15)); print([u['message']['chat']['id'] for u in d.get('result',[]) if 'message' in u])"
```

3. In Render → Environment set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`; save/redeploy. Do not put them into GitHub or share screenshots of them. If no chat ID appears, send a new message to your bot; existing webhook configurations may block getUpdates.
4. Move a hand repeatedly in front of the camera after arming motion. Two successive changed frames above threshold should trigger an event and a text notification. Dashboard reports Telegram delivery status. Telegram does not receive the images.

## 6. Troubleshooting
- Wi-Fi reconnecting: check network name/password, 2.4 GHz and internet. The viewing phone does NOT need the same Wi-Fi.
- Waiting for NTP: internet/DNS/NTP may be blocked, fix this; do not disable TLS verification.
- Cloud error 401: mismatched DEVICE_TOKEN. 400: malformed frame or unsupported size. Negative HTTPClient code: network/TLS issue. 502/503: deployment or hosting availability; check Render logs and health endpoint. If TLS certificates change, update trusted CA roots from the provider's official certificate repository rather than disabling verification.
- Dashboard offline: check Serial output and Render logs; camera needs accepted frames at least every 12 seconds for Online status.
- `Camera init error`: verify AI Thinker pin map, camera ribbon, power and PSRAM; board may differ.
- Frame too slow: choose 160×120 or 320×240, stable network and power. This is low-rate remote JPEG live view, not 30 FPS CCTV.

## 7. Local test (optional, no hardware)
From `server/`, run `py -m pip install Pillow` and `py test_app.py`. This tests the WSGI backend directly, not deployed HTTPS or the physical camera. For a local website demo set these environment variables in CMD (test values only):

```cmd
set ADMIN_PASSWORD=local-test-password
set DEVICE_TOKEN=0123456789abcdef0123456789abcdef
set SESSION_SECRET=abcdef0123456789abcdef0123456789
set LOCAL_TEST=1
py app.py
```

Open http://127.0.0.1:8000 and log in. It will show Offline; only a device frame upload makes it online. Never set LOCAL_TEST=1 on Render.

## References
- Render deployment: https://render.com/docs/your-first-deploy
- Render free plan: https://render.com/docs/free
- Render TLS: https://render.com/docs/tls
- Espressif camera pins: https://github.com/espressif/arduino-esp32/blob/master/libraries/ESP32/examples/Camera/CameraWebServer/camera_pins.h
- Telegram bot API: https://core.telegram.org/bots/api

## Verification status
Backend integration test passed locally (login, authorization, valid/invalid JPEG upload, motion event, frame retrieval, controls, flash expiry). JavaScript syntax checks passed. Arduino build/flash, production TLS connection, real camera FPS, live cloud deployment and Telegram delivery were not tested here; those must be verified on the target device/account. This is a prototype, not a production security certification.
