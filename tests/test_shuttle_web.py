import importlib.util
import socket
import unittest

from bin import shuttle_web


@unittest.skipUnless(importlib.util.find_spec("websockets"), "optional browser transport")
class WebFraming(unittest.TestCase):
    def connect(self, origin, path="/shuttle"):
        from websockets.sync.client import connect
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        browser = self.enterContext(socket.create_connection(listener.getsockname()))
        salt = bytes(range(16))
        tls, worker = shuttle_web.accept_browser(listener, salt)
        self.addCleanup(shuttle_web.reap, worker)
        self.enterContext(tls)
        tls.settimeout(3)
        ws = self.enterContext(connect("ws://localhost" + path, sock=browser, origin=origin,
                                       open_timeout=3, close_timeout=1, proxy=None))
        self.assertEqual(ws.recv(timeout=3), salt)
        return ws, tls

    def test_opaque_binary_round_trip(self):
        ws, tls = self.connect("https://try.trinity-labs.co.uk")
        ws.send(b"\x00\xffhandshake")
        self.assertEqual(tls.recv(128), b"\x00\xffhandshake")
        tls.sendall(b"\xff\x00records")
        self.assertEqual(ws.recv(timeout=3), b"\xff\x00records")

    def test_rejects_unknown_origins_and_paths(self):
        from websockets.exceptions import InvalidStatus
        for origin, path, status in [("https://unrelated.example", "/shuttle", 403),
                                     ("https://try.trinity-labs.co.uk", "/rpc", 404)]:
            with self.subTest(path=path), self.assertRaises(InvalidStatus) as error:
                self.connect(origin, path)
            self.assertEqual(error.exception.response.status_code, status)
