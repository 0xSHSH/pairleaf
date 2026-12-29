<img src="web/leaf.svg" width="62" alt="Pairleaf logo">

# Pairleaf

**A local companion for your Mac and Android phone**<br>
Pairleaf edition, interface and improvements by **Shanmukh Sharma**
[Get the Android helper and full ZIP](https://github.com/0xSHSH/pairleaf/releases/tag/v1.0.0-beta.1) · [Build checks](https://github.com/0xSHSH/pairleaf/actions/workflows/check.yml)


Send a file from the menu bar, copy text between devices, check notifications and read SMS without a cloud account. Pairleaf combines a native macOS menu, an optional Android helper and a browser inbox served only on your Mac.

![Pairleaf inbox in light mode with sample conversations](docs/screenshots/light.png)

<details>
<summary>See dark mode, conversation search and the compact layout</summary>

<img src="docs/screenshots/dark.png" width="72%" alt="Dark inbox with a message search">
<img src="docs/screenshots/mobile.png" width="23%" alt="Compact inbox with unread counters">

These screenshots show the real web interface using fictional conversations. The compact layout works in narrow windows on the Mac. It does not expose your SMS server to a phone browser.

</details>

## Try it without a phone

From the project root, with Python 3.12, run the command below. No Android permissions, ADB or third-party Python packages are required for this demo.

```sh
python3 -m bridge.sms_server --demo --open
```

- Use **/** for inbox search. Search names, numbers or previews in the loaded list. Select **Show all** to include older conversations within the 180-day inbox window.
- Star a conversation to keep it in **Starred**. This saves thread IDs in this browser. Demo and live stars are separate. Clear site data when changing devices.
- Search inside a conversation with the magnifier. Enter and Shift+Enter move between results. Load earlier messages first to search beyond the most recent five.
- Click a bubble to copy its text. Reading SMS here does not mark it read on the phone. Sending SMS is intentionally unavailable.
- Press Escape for a privacy screen. It hides the inbox and pauses refresh until you choose **Show inbox**. It is a visual cover, not a password lock. Close the tab and quit Pairleaf to end the session.

## Mac menu

| Task | Pairleaf |
|---|---|
| Universal Clipboard | "Copy Mac Clipboard → Phone" / "Paste Phone Clipboard → Mac" on click |
| Notification check | "Check Phone Now" fetches battery, media and notifications in one request; recent ones are listed in the menu (click to copy the text) and new ones alert when "Alert on New Notifications" is on |
| Messages | "Messages (SMS)…" opens a local two-pane SMS viewer (threads, contact names, unread counts, auto-refresh) using a private local link; shows the 5 newest conversations and the last 5 messages by default, with "Show all" / "Show earlier" buttons |
| AirDrop | "Send File to Phone…" → saved to the phone's `Download` folder |
| Photos | "Save Latest Photo to Mac" → pulls the newest camera photo to `~/Downloads/FromPhone` |
| Handoff | "Open Link on Phone…" (uses the Mac clipboard URL) / "Open Phone Link on Mac" |
| Now Playing | Shows the phone's current track; Play/Pause, Next, Previous from the menu |
| Screen Mirroring | "Mirror Screen (scrcpy)" (unlocks the phone first if needed) |
| Unlock | "Unlock Phone" wakes the phone and swipes past the lock screen; "Set Phone PIN…" stores an optional numeric PIN in macOS Keychain so unlock and mirror can enter it |
| Personal Hotspot | "Turn On Phone Hotspot & Connect" / "Turn Off Hotspot & Rejoin Wi-Fi" |
| Status | Last checked battery % (and charging bolt) in the menu bar, device name, time of last check |
| Refresh | Opening the menu requests a snapshot. The visible SMS tab can auto-refresh every eight seconds. Turn off Auto-refresh for manual updates. |

The **Files & Links**, **Playback**, **Connection** and **Phone Lock** submenus group less frequent actions. Notification and clipboard previews are hidden by default. Use **Hide Notification Previews** to change that preference.

## Requirements

- macOS (Apple Silicon recommended) with `python3` (3.12) and `adb` (`brew install android-platform-tools`)
- An Android phone (Android 11+; Android 15 was the upstream target) with **USB debugging** and/or
  **Wireless debugging** enabled, paired with the Mac
- `scrcpy` for screen mirroring (`brew install scrcpy`) — optional
- For source builds of the on-phone helpers: JDK 17+ and the Android SDK
  (`platforms;android-35`+ and `build-tools` with `d8`, `aapt2`, `zipalign`, `apksigner`)

## Setup

```sh
# Open the extracted Pairleaf directory in Terminal first.
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt

# Build the on-phone helpers (prebuilt copies are not committed):
python android/build.py     # -> android/clipboard.dex  (clipboard, tether)
python helper/build.py      # -> helper/pairleafhelper.apk

# Connect the phone once over USB or wireless adb, then:
python tools/check.py       # diagnostic: finds the phone, tests clipboard/battery/notifications
python app.py               # or: python tools/make_app.py && open ~/Applications/Pairleaf.app
```

If your ZIP includes the two build outputs, you may skip the helper builds. The APK is debug-signed. Locally rebuilding creates a different signing key. Android may require removing the previous debug helper first, which erases its settings. Pairleaf uses its own package and settings directory. Disable the previous helper before switching.

Install the phone helper from the menu (**Install Helper on Phone**) or manually:

```sh
adb -s <phone> install -r helper/pairleafhelper.apk
adb -s <phone> shell pm grant com.pairleaf.helper android.permission.WRITE_SECURE_SETTINGS
adb -s <phone> shell pm grant com.pairleaf.helper android.permission.BLUETOOTH_CONNECT
adb -s <phone> shell pm grant com.pairleaf.helper android.permission.POST_NOTIFICATIONS
adb -s <phone> shell dumpsys deviceidle whitelist +com.pairleaf.helper
adb -s <phone> shell am start -n com.pairleaf.helper/.MainActivity
```

## How it connects

<img src="docs/architecture.svg" alt="Architecture diagram" width="860">

`bridge/adb.py` looks for the phone in this order:

1. The address set in **Set Device Address…** (menu)
2. Anything adb already sees — **USB**, or a wireless connection
3. The **helper app** on the same Wi-Fi: mDNS service `_pairleaf._tcp` → `GET http://<phone>:27185/status`
   gives the current adb port (the helper advertises `adb tcpip 5555` mode as port 5555)
4. adb's own mDNS discovery (`_adb-tls-connect._tcp`)
5. Remembered endpoints from earlier sessions (Wi-Fi IPv4/IPv6)
6. **Bluetooth fallback** — works with no Wi-Fi at all

### Helper app (keeps the connection alive)

Android's `AdbDebuggingManager` sets `adb_wifi_enabled=0` on every Wi-Fi disconnect, which is why
wireless debugging "turns itself off". `helper/` is a ~20 KB app, **Pairleaf Helper**
(`com.pairleaf.helper`), that fixes this:

- A foreground service (auto-starts on boot) watches `adb_wifi_enabled`; when Wi-Fi is connected and
  it is 0, it writes 1. Android's `AdbService` observes that setting and turns wireless debugging back
  on (works on Wi-Fi networks you have trusted once — tap "Always allow" the first time). It backs off
  and shows a hint if the current network is not trusted.
- It serves `GET http://<phone>:27185/status` and advertises `_pairleaf._tcp` via mDNS with the
  current adb port, so the Mac finds the phone and its new port even though adb's own mDNS discovery
  can be unreliable on macOS.
- It hosts the Bluetooth RFCOMM bridge (see below).
- Battery: one low-priority persistent notification, a 3 s poll, Doze-whitelisted at install. No
  location, no internet use beyond the LAN.

Rebuild the APK after changing `helper/src` with `python helper/build.py` (no Gradle needed).

### Same Wi-Fi, then Bluetooth fallback

Outside the SMS tab and active mirroring, each menu action finds the phone, runs its request and disconnects the
adb link when done, so the phone goes back to sleep (an idle wireless adb connection keeps it
awake). **Use Bluetooth Link (any network)** switches the phone to `adb tcpip 5555` + helper tcpip
mode so adb works over Wi-Fi on port 5555 and Bluetooth can take over when the phone is not
visible on the local network (mobile data or another network). On Wi-Fi/USB the app stops the
Bluetooth bridge and refuses to use Bluetooth while the phone is still visible on the local
network. Actions are logged in `~/Library/Application Support/Pairleaf/app.log`
(the bridge's own log is `bt.log`).

### Bluetooth link (works with no Wi-Fi / any network)

1. Menu → **Use Bluetooth Link (any network)**:
   - tells the helper via a privileged Android broadcast through your authorized ADB connection to stop managing wireless debugging,
   - runs `adb tcpip 5555` so adbd listens on `127.0.0.1:5555` even with Wi-Fi off,
   - starts `bridge/bt.py`, which opens the helper's RFCOMM service ("Pairleaf") over Bluetooth
     and exposes it as `127.0.0.1:15555`; the Mac then runs `adb connect 127.0.0.1:15555`.
2. The helper's `BtBridge` forwards each RFCOMM connection to adbd on the phone's loopback. The Mac
   probes candidate RFCOMM channels with `PING`/`PONG` to find the helper's (macOS has no Bluetooth
   PAN UI, and its SDP cache doesn't list the new record).
3. **Back to Wi-Fi Link** reverses it: the helper manages wireless debugging again, the bridge stops,
   and the Mac reconnects over the network.

Bluetooth is slower — fine for
clipboard, SMS and notifications. `adb tcpip` does not survive a phone reboot; the helper resets
tcpip mode on boot and goes back to wireless debugging, so reconnect on Wi-Fi/USB once after a
reboot. Don't reinstall the helper over the Bluetooth link itself — replacing the helper kills the
bridge mid-install.

### Phone hotspot

**Turn On Phone Hotspot & Connect** reads the phone's hotspot name/password (`Tether config` via
`app_process` as the shell user, using `TetheringManager` with `TETHER_PRIVILEGED`), starts the
hotspot, joins it from the Mac (`networksetup`) and reconnects adb on the hotspot gateway `:5555`.
**Turn Off Hotspot & Rejoin Wi-Fi** stops it and rejoins the Wi-Fi the Mac was on before. Starting
the hotspot turns the phone's Wi-Fi off, so the phone shares mobile data while the Mac is on the
hotspot.

## Security and privacy notes

- Pairleaf talks to your own devices only; there is no telemetry, cloud service or account.
- `adb tcpip 5555` listens on the phone's network interfaces without TLS; adb still requires an
  RSA-authorized host key, but use it on trusted networks only. `Back to Wi-Fi Link` / helper mode
  off returns the phone to wireless debugging.
- The helper advertises its ADB port and transport mode on the LAN via a read-only status endpoint on port 27185. This metadata is unauthenticated. The old HTTP mode toggle has been removed. Use only on trusted networks.
- The inbox listens on 127.0.0.1. Messages require a random session token. Keep the launch link private. If a page is stale, reopen Messages from the menu. A busy port causes the app to choose a free one.
- Only pair devices you own or administer. An authorized ADB connection is powerful. Avoid saving a PIN on a shared computer. Keychain protects it at rest, but automated entry passes it to ADB. Revoke debugging access when finished.
- The helper asks for `WRITE_SECURE_SETTINGS` (to toggle `adb_wifi_enabled`), `BLUETOOTH_CONNECT`
  (RFCOMM bridge), `POST_NOTIFICATIONS` and battery-optimization exemption.
- Settings and logs live in `~/Library/Application Support/Pairleaf/`.

## Limitations

- macOS only (the menu bar and Bluetooth parts use PyObjC / IOBluetooth).
- Clipboard sync is text-only; files/images are not synced through the clipboard. Android blocks
  clipboard access while the phone is locked, so sync only runs when the phone is unlocked.
- Notification and media parsing depend on `dumpsys` output (developed and tested on Samsung /
  Android 15); other vendors may format fields differently.
- The first notification snapshot does not trigger alerts. The helper has its own foreground service independent of the Mac menu.
- The hotspot and Bluetooth helpers rely on vendor/AOSP details that may differ on other phones.
- Notification banners need macOS notification permission for Pairleaf (System Settings →
  Notifications); allow it the first time.

## Testing and troubleshooting

```sh
python3 tests/test_parsers.py
python3 -m unittest discover -s tests
```

For browser checks, start demo mode with `--port 8774` in one terminal. In another, install Playwright with `npm install --no-save --no-package-lock playwright`, then run `npx playwright install chromium` and `node tests/studio.cjs`. Set `SHOTS=1` to regenerate screenshots.

| Symptom | What to check |
|---|---|
| Device missing | Unlock the phone and accept the ADB authorization prompt. Confirm the correct serial with `adb devices -l`. |
| Empty inbox | Some vendors or work profiles restrict the SMS provider. Check the phone connection and try **Refresh**. |
| Bluetooth fails | Allow Nearby devices on Android, pair both devices, and confirm the current Pairleaf helper is installed. |
| App moved | Rebuild the macOS wrapper after moving your folder or your Python environment. |

Device-free checks do not establish real-device compatibility. Test USB, Wi-Fi, Bluetooth, hotspot, mirroring and permissions on your own hardware before relying on them.

## Layout

- `app.py` — rumps menu-bar app; worker thread does all adb I/O, UI timer renders state
- `bridge/adb.py` — device discovery (USB, helper mDNS, adb mDNS, remembered endpoints, Bluetooth) and adb runner
- `bridge/phone.py` — pure parsers (notifications, battery, media, clipboard protocol) + phone actions (files, links, media, helper install, Bluetooth prep, hotspot)
- `bridge/bt.py` — Bluetooth transport: RFCOMM channel to the helper ↔ `127.0.0.1:15555` for adb
- `bridge/sms.py`, `bridge/sms_server.py`, `web/sms.html` — SMS reader (adb `content://sms`, bodies fetched as hex) and local web viewer (`python -m bridge.sms_server --open` also runs it standalone)
- `android/src/Clipboard.java`, `android/src/Tether.java` → `android/clipboard.dex` — on-phone helpers run via `app_process` as the shell user (clipboard read/write/watch, hotspot config/start/stop)
- `helper/` — "Pairleaf Helper" Android app (source + `build.py` → `pairleafhelper.apk`)
- `tools/check.py` — CLI diagnostic; `tools/make_app.py` — builds `~/Applications/Pairleaf.app`
- `tests/test_parsers.py` — parser tests, no phone needed (`python tests/test_parsers.py`)

## License

Pairleaf is available under the [MIT License](LICENSE).


---

If you found this repository useful, you can support [Shanmukh Sharma’s open-source work](https://buymeacoffee.com/shanmukhsharma).

[![Buy me a coffee](https://img.shields.io/badge/Buy_me_a_coffee-FFDD00?style=flat-square&logo=buymeacoffee&logoColor=000000)](https://buymeacoffee.com/shanmukhsharma)
