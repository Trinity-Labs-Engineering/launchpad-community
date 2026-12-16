"""Frame the native Shuttle TLS stream for a browser. No destination is supplied by the client."""
import contextlib
import http
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading

PORT = 48763
ALIAS = "artemis-shuttle.local"


@contextlib.contextmanager
def invite_browser():
    if importlib.util.find_spec("websockets") is None:
        yield None
        return
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("", PORT))
            listener.listen(2)
        except OSError:
            yield None
            return
        yield listener


def advertise_alias():
    import dbus
    bus = dbus.SystemBus(private=True)
    name = "org.freedesktop.Avahi"
    server = dbus.Interface(bus.get_object(name, "/"), name + ".Server")
    group = dbus.Interface(bus.get_object(name, server.EntryGroupNew()), name + ".EntryGroup")
    links = json.loads(subprocess.check_output(["ip", "-j", "-4", "addr", "show", "up", "scope", "global"]))
    for link in links:
        for address in link["addr_info"]:
            group.AddAddress(link["ifindex"], 0, 16, ALIAS, address["local"])  # AVAHI_PUBLISH_NO_REVERSE
    group.Commit()
    return bus


def accept_browser(listener, salt):
    with listener.accept()[0] as incoming:
        incoming.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        tls_side, relay_side = socket.socketpair()
        with relay_side:
            try:
                worker = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(incoming.fileno()),
                                  str(relay_side.fileno()), salt.hex()], pass_fds=(incoming.fileno(), relay_side.fileno()),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
            except OSError:
                tls_side.close()
                raise
        return tls_side, worker


def reap(worker):
    try:
        worker.wait(timeout=2)
    except subprocess.TimeoutExpired:
        worker.terminate()
        worker.wait()


def relay():
    from websockets.server import ServerProtocol
    from websockets.sync.server import ServerConnection
    origins = ["https://try.trinity-labs.co.uk", "https://trinity-labs.co.uk", "https://www.trinity-labs.co.uk",
               re.compile(r"https?://(?:localhost|127\.0\.0\.1)(?::[0-9]+)?")]
    origins.extend(os.environ.get("ARTEMIS_SHUTTLE_WEB_ORIGINS", "").split())
    with socket.socket(fileno=int(sys.argv[1])) as net, socket.socket(fileno=int(sys.argv[2])) as link:
        ws = ServerConnection(net, ServerProtocol(origins=origins, max_size=65536), close_timeout=1)
        def request(conn, req):
            if req.path != "/shuttle":
                return conn.respond(http.HTTPStatus.NOT_FOUND, "Unknown endpoint")
        ws.handshake(process_request=request, timeout=5)
        # The public salt is followed exclusively by TLS records in both directions.
        ws.send(bytes.fromhex(sys.argv[3]))
        def from_browser():
            try:
                for packet in ws:
                    if not isinstance(packet, bytes):
                        break
                    link.sendall(packet)
            finally:
                with contextlib.suppress(OSError):
                    link.shutdown(socket.SHUT_RDWR)
        threading.Thread(target=from_browser, daemon=True).start()
        try:
            while packet := link.recv(65536):
                ws.send(packet)
        finally:
            ws.close()


if __name__ == "__main__":
    relay()
