import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock, patch

from bridge import adb, phone, sms, sms_server


class ViewerTests(unittest.TestCase):
    def setUp(self):
        self.server = sms_server.serve(0)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, url, authorized=True, **extra):
        c = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        if authorized:
            extra["X-Pairleaf"] = self.server.token
        c.request("GET", url, headers=extra)
        r = c.getresponse()
        data = r.read()
        c.close()
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        return r.status, data

    def test_session_and_host(self):
        with patch.object(sms_server, "api_threads") as read:
            self.assertEqual(self.get("/api/threads", False)[0], 403)
            self.assertEqual(self.get("/api/threads", Host="example.org")[0], 403)
            self.assertNotIn(self.server.token.encode(), self.get("/")[1])
            self.server.demo = True
            self.assertEqual(self.get("/api/threads")[0], 403)
            read.assert_not_called()

    def test_api(self):
        with patch.object(sms_server, "api_threads", return_value={"threads":[]}) as read:
            self.assertEqual(json.loads(self.get("/api/threads")[1]), {"threads":[]})
            read.assert_called_once_with(5)
            self.assertEqual(self.get("/api/messages?thread_id=-1")[0], 400)
            self.assertEqual(self.get("/api/threads?limit=bad")[0], 400)
            self.assertEqual(self.get("/../app.py")[0], 404)

    def test_release_on_error(self):
        with patch.object(sms_server, "_get_adb", return_value=Mock()), \
             patch.object(sms_server, "_contacts_cached", return_value={}), \
             patch.object(sms, "fetch_messages", side_effect=RuntimeError("private content")), \
             patch.object(adb, "release") as release:
            code, data = self.get("/api/messages?thread_id=3")
            self.assertEqual(code, 500)
            self.assertNotIn(b"private content", data)
            release.assert_called_once()

    def test_latest_in_order(self):
        rows = [dict(address="a", date=i) for i in range(9,0,-1)]
        with patch.object(sms_server, "_get_adb", return_value=Mock()), \
             patch.object(sms_server, "_contacts_cached", return_value={}), \
             patch.object(sms, "fetch_messages", return_value=rows), patch.object(adb, "release"):
            result = json.loads(self.get("/api/messages?thread_id=3")[1])
            self.assertEqual([m["date"] for m in result["messages"]], [5,6,7,8,9])
            self.assertEqual(result["total"], 9)


class SettingsTests(unittest.TestCase):
    def test_private_config(self):
        with tempfile.TemporaryDirectory() as d, patch.object(adb, "CONFIG_DIR", Path(d)), \
             patch.object(adb, "CONFIG_FILE", Path(d)/"config.json"):
            adb.save_config({"notifications": True})
            self.assertEqual(adb.load_config(), {"notifications": True})
            self.assertEqual(adb.CONFIG_FILE.stat().st_mode & 0o077, 0)

    def test_requires_confirmation(self):
        device = Mock()
        device.shell.return_value = "Broadcast completed: result=0"
        with self.assertRaises(RuntimeError):
            phone.helper_mode(device, False)
        device.shell.return_value = "Broadcast completed: result=1"
        phone.helper_mode(device, False)
