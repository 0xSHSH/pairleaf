#!/usr/bin/env python3
"""Pairleaf - a lightweight Mac <-> Android Continuity app (menu bar).

Universal clipboard, notification check, AirDrop-style file send, Handoff-style links,
media controls, SMS viewer, screen mirroring. Talks to the phone over adb: USB, same Wi-Fi
(mDNS), the phone's hotspot, or its remembered IPv6 address, so the network doesn't matter.

On-click only: nothing talks to the phone in the background. Each menu action connects on
demand and disconnects when done, because an idle wireless adb link keeps the phone awake.
"""

import queue
import re
import subprocess
import threading
import time
from pathlib import Path

import objc
import rumps
import keyring
from AppKit import NSObject

from bridge import adb as adbmod
from bridge import phone as phonemod
from bridge import sms_server

DOWNLOADS = Path.home() / "Downloads" / "FromPhone"
URL_RE = re.compile(r"^https?://\S+$")


def pbpaste() -> str:
    try:
        return subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return ""


def pbcopy(text: str) -> None:
    try:
        subprocess.run(["pbcopy"], input=text, text=True, timeout=3)
    except Exception:
        pass


def _log(msg: str) -> None:
    try:
        p = adbmod.CONFIG_DIR / "app.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def _alert(title: str, msg: str) -> None:
    """Show an alert from any thread (rumps.alert must run on the main thread)."""
    try:
        from PyObjCTools import AppHelper
        AppHelper.callAfter(rumps.alert, title, msg)
    except Exception:
        pass


def trunc(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def phone_icon_path() -> str:
    """Render the macOS SF Symbol "iphone" to a template PNG for the menu bar (cached)."""
    p = adbmod.CONFIG_DIR / "phone_icon.png"
    if p.exists():
        return str(p)
    try:
        import AppKit
        img = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_("iphone", "Pairleaf")
        if img is None:
            return ""
        cfg = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(16, 0)
        img = img.imageWithSymbolConfiguration_(cfg)
        rep = AppKit.NSBitmapImageRep.imageRepWithData_(img.TIFFRepresentation())
        data = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
        p.parent.mkdir(parents=True, exist_ok=True)
        data.writeToFile_atomically_(str(p), True)
        return str(p)
    except Exception:
        return ""


class _MenuOpenDelegate(NSObject):
    """NSMenu delegate: fires when the menu-bar icon's menu is opened."""

    def initWithCallback_(self, callback):
        self = objc.super(_MenuOpenDelegate, self).init()
        if self is None:
            return None
        self.callback = callback
        return self

    def menuWillOpen_(self, menu):
        try:
            self.callback()
        except Exception:
            pass


class BridgeApp(rumps.App):
    def __init__(self):
        icon = phone_icon_path()
        super().__init__("Pairleaf", title="" if icon else "📱", quit_button=None)
        self._icon_ok = bool(icon)
        if icon:
            self.icon = icon
            self.template = True
        self.cfg = adbmod.load_config()
        self.notify_on = self.cfg.get("notifications", True)
        self.adb = adbmod.Adb()
        self.stop = False
        self.lock = threading.Lock()
        self.state = {
            "connected": False, "via": "", "name": "", "status": "Click the phone icon to check",
            "battery": None, "charging": False, "media": None, "recent": [], "phone_clip": "",
            "busy": False, "last_check": None,
        }
        self.pending_alerts: list[dict] = []
        self.pending_toasts: list[tuple[str, str]] = []
        self._seen: set[str] | None = None  # notification keys from the last check
        self._jobs: queue.Queue = queue.Queue()
        self._pending_actions = 0
        self._check_queued = False
        self._cancel_check = threading.Event()
        self._mirror_proc = None

        # --- menu ---
        self.status_item = rumps.MenuItem("Click the phone icon to check")
        self.notif_toggle = rumps.MenuItem("Alert on New Notifications", callback=self.toggle_notify)
        self.notif_toggle.state = 1 if self.notify_on else 0
        self.media_item = rumps.MenuItem("Media: —")
        self.notif_menu = rumps.MenuItem("Recent Notifications")
        self.privacy = self.cfg.get("hide_previews", True)
        self.privacy_item = rumps.MenuItem("Hide Notification Previews", callback=self.toggle_privacy)
        self.privacy_item.state = int(self.privacy)

        def group(title, entries):
            item = rumps.MenuItem(title)
            for label, action in entries:
                item.add(rumps.MenuItem(label, callback=action))
            return item

        self.menu = [
            self.status_item,
            rumps.MenuItem("Check Phone Now", callback=self.act_check),
            self.notif_menu,
            rumps.separator,
            rumps.MenuItem("Messages (SMS)…", callback=self.act_sms_view),
            rumps.MenuItem("Copy Mac Clipboard → Phone", callback=self.act_copy_to_phone),
            rumps.MenuItem("Paste Phone Clipboard → Mac", callback=self.act_paste_from_phone),
            group("Files & Links", [
                ("Send File to Phone…", self.act_send_file),
                ("Save Latest Photo to Mac", self.act_latest_photo),
                ("Open Link on Phone…", self.act_open_link),
                ("Open Phone Link on Mac", self.act_open_phone_link)]),
            rumps.MenuItem("Mirror Screen (scrcpy)", callback=self.act_mirror),
            rumps.separator, self.media_item,
            group("Playback", [("Play / Pause", self.act_media_play),
                ("Next Track", self.act_media_next), ("Previous Track", self.act_media_prev)]),
            group("Connection", [
                ("Install Helper on Phone", self.act_install_helper),
                ("Turn On Phone Hotspot & Connect", self.act_hotspot),
                ("Turn Off Hotspot & Rejoin Wi-Fi", self.act_hotspot_off),
                ("Use Bluetooth Link (any network)", self.act_use_bt),
                ("Back to Wi-Fi Link", self.act_use_wifi),
                ("Set Device Address…", self.act_set_address)]),
            group("Phone Lock", [("Unlock Phone", self.act_unlock), ("Set Phone PIN…", self.act_set_pin)]),
            self.notif_toggle, self.privacy_item, rumps.separator,
            rumps.MenuItem("About Pairleaf", callback=lambda _: _alert("Pairleaf", "Mac + Android companion\nPairleaf edition by Shanmukh Sharma")),
            rumps.MenuItem("Quit Pairleaf", callback=self.quit_app),
        ]

        threading.Thread(target=self._job_worker, daemon=True, name="phone-worker").start()
        self._menu_delegate = _MenuOpenDelegate.alloc().initWithCallback_(self._on_menu_open)
        self.menu._menu.setDelegate_(self._menu_delegate)
        self.ui_timer = rumps.Timer(self._render, 0.5)
        self.ui_timer.start()

    # ---------------- helpers ----------------
    def _set(self, **kw):
        with self.lock:
            self.state.update(kw)

    def _bg(self, fn):
        def run():
            try:
                fn()
            except Exception as e:
                _alert("Pairleaf", str(e))
        threading.Thread(target=run, daemon=True).start()

    # ---------------- on-demand connection ----------------
    def _job_worker(self):
        """Run phone jobs one at a time so clicks are never dropped while another job runs."""
        while not self.stop:
            kind, fn, quiet, hold = self._jobs.get()
            if kind == "check":
                with self.lock:
                    self._check_queued = False
                    skip = self._pending_actions > 0
                if skip:
                    continue
                self._cancel_check.clear()
                self._run_action(self._check_go, quiet=True, hold=False, is_check=True)
            else:
                try:
                    self._run_action(fn, quiet=quiet, hold=hold)
                finally:
                    with self.lock:
                        self._pending_actions -= 1
                        if self._pending_actions == 0:
                            self.state["busy"] = False

    def _on_phone(self, fn, *, quiet: bool = False, hold: bool = False):
        """Queue an action: connect when it runs, run fn(adb), then drop the adb link so the
        phone can sleep again (unless hold=True: fn keeps the link and releases it itself)."""
        with self.lock:
            self._pending_actions += 1
            self.state["busy"] = True
            self.state["status"] = "Connecting…"
        self._cancel_check.set()  # an action is waiting: stop a running menu-open check early
        self._jobs.put(("action", fn, quiet, hold))

    def _run_action(self, fn, *, quiet: bool = False, hold: bool = False, is_check: bool = False):
        with self.lock:
            if not is_check:
                self.state["busy"] = True
                self.state["status"] = "Connecting…"
        try:
            adb = self.adb
            addr = adb.ensure(wait=4)
            if not addr:
                # stale offline entries can make the first attempt fail: drop them and retry once
                adb.drop_offline()
                addr = adb.ensure(wait=3)
            if not addr:
                self._set(connected=False, status="Phone not reachable")
                if not quiet:
                    _alert("Pairleaf", "The phone isn't reachable. Make sure Wireless debugging "
                                          "is on and the phone is on the same Wi-Fi, or set the device address "
                                          "from the menu.")
                return
            self._set(connected=True, via=adb.via, status=f"Connected over {adb.via}")
            try:
                fn(adb)
            finally:
                with self.lock:
                    mirroring = self._mirror_proc is not None and self._mirror_proc.poll() is None
                if not hold and not mirroring:
                    adbmod.release(adb)
                self._set(connected=False)
        except Exception as e:
            _log(f"action failed: {type(e).__name__}")
            if not quiet:
                _alert("Pairleaf", str(e))
        finally:
            if is_check:
                with self.lock:
                    self.state["busy"] = False

    def _on_menu_open(self):
        """The menu bar icon was clicked: queue a background refresh of battery/media/notifications."""
        with self.lock:
            if self._check_queued or self._pending_actions > 0:
                return
            self._check_queued = True
        self._jobs.put(("check", None, True, False))

    def act_check(self, _):
        self._on_phone(self._check_go, quiet=False)

    def _check_go(self, adb):
        """Fetch battery, media and notifications in one adb call."""
        meta = adb.shell(phonemod.META_COMMAND, timeout=12)
        bat_s, _, rest = meta.partition(phonemod.META_MEDIA)
        media_s, _, rest = rest.partition(phonemod.META_POWER)
        _power_s, _, notif_s = rest.partition(phonemod.META_NOTIF)
        try:
            bat = phonemod.parse_battery(bat_s)
            self._set(battery=bat["level"], charging=bat["charging"])
        except Exception:
            pass
        try:
            self._set(media=phonemod.parse_media(media_s))
        except Exception:
            pass
        if self._cancel_check.is_set():
            return
        name = ""
        for args in (("settings", "get", "global", "device_name"), ("getprop", "ro.product.model")):
            try:
                v = adb.shell(*args, timeout=5).strip()
                if v and v != "null":
                    name = v
                    break
            except adbmod.AdbError:
                pass
        try:
            notes = phonemod.parse_notifications(notif_s)
            keys = {n["key"] for n in notes}
            if self._seen is None:
                # first check: fill the list, don't alert on everything already on the phone
                self._seen = keys
                recent = notes[:10]
            else:
                fresh = [n for n in notes if n["key"] not in self._seen]
                self._seen = keys
                if fresh:
                    recent = (fresh + self.state["recent"])[:10]
                    if self.notify_on:
                        with self.lock:
                            self.pending_alerts.extend(fresh)
                else:
                    recent = self.state["recent"]
            with self.lock:
                self.state["recent"] = recent
        except Exception:
            pass
        with self.lock:
            self.state.update(name=name or self.state["name"], last_check=time.time())
        _log(f"checked: battery={self.state['battery']} notifications={len(self.state['recent'])}")

    # ---------------- UI ----------------
    def _render(self, _timer=None):
        with self.lock:
            st = dict(self.state)
            alerts = self.pending_alerts[:]
            self.pending_alerts.clear()
            toasts = self.pending_toasts[:]
            self.pending_toasts.clear()
        for t_title, t_msg in toasts:
            if self.privacy: t_msg = "Check your phone for details."
            rumps.notification("Pairleaf", t_title, t_msg)
        for n in alerts:
            title = n["app"]
            sub = n["title"]
            msg = trunc(f"{sub} — {n['text']}" if sub else n["text"], 200)
            if self.privacy: msg = "New notification on your phone"
            rumps.notification("Pairleaf", title, msg)
        self._render_menu(st)

    def _render_menu(self, st):
        bat = st["battery"]
        bolt = " ⚡" if st["charging"] else ""
        # the menu bar shows only the phone icon; battery is in the status line inside the menu
        if not self._icon_ok:
            self.title = "📱"
        if st.get("busy") and not st["connected"]:
            line = "Connecting…"
        elif st["connected"]:
            line = f"Connected over {st['via']}"
            if st["name"]:
                line += f" · {st['name']}"
            if bat is not None:
                line += f" · {bat}%{bolt}"
        elif st.get("last_check"):
            line = f"Last check {time.strftime('%H:%M', time.localtime(st['last_check']))}"
            if st["name"]:
                line += f" · {st['name']}"
            if bat is not None:
                line += f" · {bat}%{bolt}"
        else:
            line = st["status"]
        if self.status_item.title != line:
            self.status_item.title = line

        m = st["media"]
        mline = "Media: —"
        if m:
            mline = f"{'▶' if m['playing'] else '⏸'} {trunc(m['title'], 30)}"
            if m["artist"]:
                mline += f" — {trunc(m['artist'], 20)}"
        if self.media_item.title != mline:
            self.media_item.title = mline

        # recent notifications submenu
        items = []
        for index, n in enumerate(st["recent"], 1):
            text = f"{n['app']} · {n['title']} — {n['text']}".strip(" —")
            if self.privacy: text = f"{index}. {n['app']} · Click to copy"
            items.append(rumps_item(trunc(text, 70), n))
        def clear_sub():
            if self.notif_menu._menu is not None:  # rumps creates the NSMenu on first add
                self.notif_menu.clear()

        if items:
            clear_sub()
            for it in items:
                self.notif_menu.add(it)
        elif list(self.notif_menu.keys()) != ["(none)"]:
            clear_sub()
            self.notif_menu.add(rumps.MenuItem("(none)"))

    # ---------------- menu actions ----------------
    def toggle_privacy(self, sender):
        self.privacy = not self.privacy
        sender.state = int(self.privacy)
        cfg = adbmod.load_config()
        cfg["hide_previews"] = self.privacy
        adbmod.save_config(cfg)

    def toggle_notify(self, sender):
        self.notify_on = not self.notify_on
        sender.state = 1 if self.notify_on else 0
        cfg = adbmod.load_config()
        cfg["notifications"] = self.notify_on
        adbmod.save_config(cfg)

    def act_copy_to_phone(self, _):
        text = pbpaste()
        if not text.strip():
            _alert("Pairleaf", "The Mac clipboard is empty.")
            return

        def go(adb):
            phonemod.push_dex(adb)
            adb.shell(f"CLASSPATH={phonemod.DEX_REMOTE}", "app_process", "/", "Clipboard",
                      "set", phonemod.clip_b64(text), timeout=20)
            rumps.notification("Pairleaf", "Copied to phone", "Clipboard transferred" if self.privacy else trunc(text, 120))

        self._on_phone(go)

    def act_paste_from_phone(self, _):
        def go(adb):
            phonemod.push_dex(adb)
            out = adb.shell(f"CLASSPATH={phonemod.DEX_REMOTE}", "app_process", "/", "Clipboard",
                            "get", timeout=20)
            kind, text = phonemod.parse_clip_line(out.strip().splitlines()[-1] if out.strip() else "")
            if kind == "clip" and text:
                pbcopy(text)
                self._set(phone_clip=text)
                rumps.notification("Pairleaf", "Pasted from phone", "Clipboard transferred" if self.privacy else trunc(text, 120))
            else:
                _alert("Pairleaf", "The phone clipboard has no text.")

        self._on_phone(go)

    def act_send_file(self, _):
        from AppKit import NSOpenPanel
        panel = NSOpenPanel.openPanel()
        panel.setCanChooseFiles_(True)
        panel.setCanChooseDirectories_(False)
        panel.setAllowsMultipleSelection_(True)
        if panel.runModal() != 1:
            return
        paths = [str(u.path()) for u in panel.URLs()]

        def go(adb):
            sent = [phonemod.send_file(adb, p) for p in paths]
            rumps.notification("Pairleaf", f"Sent {len(sent)} file(s)",
                               "Saved to Downloads on the phone")

        self._on_phone(go)

    def act_latest_photo(self, _):
        def go(adb):
            photos = phonemod.list_photos(adb, limit=1)
            if not photos:
                _alert("Pairleaf", "No photos found in DCIM/Camera.")
                return
            local = phonemod.pull_file(adb, photos[0], DOWNLOADS)
            subprocess.run(["open", "-R", str(local)])
            rumps.notification("Pairleaf", "Photo saved", local.name)

        self._on_phone(go)

    def act_open_link(self, _):
        clip = pbpaste().strip()
        default = clip if URL_RE.match(clip) else ""
        w = rumps.Window(message="URL to open on the phone:", title="Open Link on Phone",
                         default_text=default, ok="Open", cancel="Cancel", dimensions=(420, 120))
        r = w.run()
        if not r.clicked:
            return
        url = r.text.strip()
        if not url:
            return
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
            url = "https://" + url

        def go(adb):
            phonemod.open_url(adb, url)
            rumps.notification("Pairleaf", "Opened on phone", "Link opened" if self.privacy else trunc(url, 100))

        self._on_phone(go)

    def act_open_phone_link(self, _):
        def go(adb):
            phonemod.push_dex(adb)
            out = adb.shell(f"CLASSPATH={phonemod.DEX_REMOTE}", "app_process", "/", "Clipboard",
                            "get", timeout=20)
            kind, text = phonemod.parse_clip_line(out.strip().splitlines()[-1] if out.strip() else "")
            if kind == "clip" and text and URL_RE.match(text.strip()):
                subprocess.run(["open", text.strip()])
            else:
                _alert("Pairleaf", "The phone clipboard doesn't hold a link.")

        self._on_phone(go)

    def act_sms_view(self, _):
        def go():
            import webbrowser
            webbrowser.open(sms_server.start_in_background())

        self._bg(go)

    def _key(self, code: int):
        self._on_phone(lambda adb: adb.shell("input", "keyevent", str(code)), quiet=True)

    def act_media_play(self, _):
        self._key(85)

    def act_media_next(self, _):
        self._key(87)

    def act_media_prev(self, _):
        self._key(88)

    def act_unlock(self, _):
        def go(adb):
            pin = keyring.get_password("com.pairleaf.app", "phone-pin") or ""
            if not phonemod.unlock(adb, pin):
                _alert("Pairleaf", "The phone is still locked. If it has a screen-lock PIN, "
                                            "set it from the menu (Set Phone PIN…) and try again.")

        self._on_phone(go)

    def act_set_pin(self, _):
        script = ('display dialog "Enter the phone\'s screen-lock PIN (stored in macOS Keychain). '
                  'Leave empty to clear." default answer "" with hidden answer '
                  'buttons {"Cancel", "Save"} default button "Save" with title "Pairleaf"')
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if r.returncode != 0:
            return
        m = re.search(r"text returned:(.*)", r.stdout, re.S)
        pin = m.group(1).strip() if m else ""
        if pin and not re.fullmatch(r"[0-9]{4,16}", pin):
            _alert("Pairleaf", "Use a numeric PIN of 4–16 digits.")
            return
        if pin:
            keyring.set_password("com.pairleaf.app", "phone-pin", pin)
        elif keyring.get_password("com.pairleaf.app", "phone-pin"):
            keyring.delete_password("com.pairleaf.app", "phone-pin")

    def act_mirror(self, _):
        log_path = adbmod.CONFIG_DIR / "scrcpy.log"

        def go(adb):
            locked = phonemod.is_locked(adb)
            if locked:
                pin = keyring.get_password("com.pairleaf.app", "phone-pin") or ""
                if not phonemod.unlock(adb, pin):
                    _alert("Pairleaf", "The phone is still locked. Set the screen-lock PIN from the "
                                           "menu (Set Phone PIN…) if it has one.")
            try:
                p = phonemod.mirror(adb, log_path=log_path)
            except Exception as e:
                adbmod.release(adb)
                _alert("Pairleaf", f"Couldn't start scrcpy: {e}")
                return
            serial = adb.selected
            with self.lock:
                self._mirror_proc = p
            started = time.time()

            def watch():
                rc = p.wait()
                with self.lock:
                    self._mirror_proc = None
                    busy = self._pending_actions > 0 or self.state["busy"]
                if not busy and adb.selected == serial:
                    adbmod.release(adb)
                if rc != 0 and time.time() - started < 5:
                    try:
                        tail = log_path.read_text(errors="replace")[-400:].strip()
                    except Exception:
                        tail = ""
                    _log(f"scrcpy exited rc={rc}: {tail}")
                    _alert("Pairleaf", f"scrcpy exited ({rc}).\n{tail}")

            threading.Thread(target=watch, daemon=True, name="scrcpy-watch").start()

        self._on_phone(go, hold=True)

    def act_install_helper(self, _):
        def go(adb):
            phonemod.install_helper(adb)
            _alert("Pairleaf", "Helper installed and running on the phone. It will keep "
                                        "wireless debugging on automatically from now on.")

        self._on_phone(go)

    def act_hotspot(self, _):
        def go(adb):
            info = phonemod.hotspot_and_connect(adb)
            rumps.notification("Pairleaf", "Connected to phone hotspot", info)

        self._on_phone(go)

    def act_hotspot_off(self, _):
        def go(adb):
            phonemod.hotspot_off(adb)
            rumps.notification("Pairleaf", "Hotspot off", "Mac is back on its Wi-Fi network")

        self._on_phone(go)

    def act_use_bt(self, _):
        def go(adb):
            phonemod.prepare_bluetooth(adb)
            rumps.notification("Pairleaf", "Bluetooth link ready", "adb now runs over Bluetooth (tcpip 5555)")

        self._on_phone(go)

    def act_use_wifi(self, _):
        def go(adb):
            phonemod.restore_wifi_mode(adb)
            rumps.notification("Pairleaf", "Back to Wi-Fi", "Wireless debugging is managed by the helper again")

        self._on_phone(go)

    def act_set_address(self, _):
        w = rumps.Window(
            message="Phone address for adb (ip:port or [ipv6]:port). Leave empty for automatic "
                    "(USB, same Wi-Fi, phone hotspot, remembered addresses).",
            title="Set Device Address", default_text=self.adb.address or "", ok="Save", cancel="Cancel",
            dimensions=(480, 140))
        r = w.run()
        if not r.clicked:
            return
        addr = r.text.strip()
        cfg = adbmod.load_config()
        if addr:
            cfg["address"] = addr
        else:
            cfg.pop("address", None)
        adbmod.save_config(cfg)
        self.adb = adbmod.Adb(address=addr)
        self._set(connected=False, status="Address saved")

    def quit_app(self, _):
        self.stop = True
        rumps.quit_application()


def rumps_item(title: str, note: dict) -> rumps.MenuItem:
    def cb(_):
        text = note["text"] or note["title"]
        pbcopy(text)
        rumps.notification("Pairleaf", "Copied notification text", "Saved to the Mac clipboard")

    return rumps.MenuItem(title, callback=cb)


if __name__ == "__main__":
    BridgeApp().run()
