"""One physical invitation, one encrypted connection, and a live Houston rack."""
from contextlib import contextmanager, ExitStack
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import secrets
import select
import shutil
import socket
import ssl
import subprocess
import tempfile
import time

import sys
import zipfile

# Avahi's Python bindings are provided by the OS outside Launchpad's venv.
if __name__ == "__main__" and sys.prefix != sys.base_prefix:
    os.execv(sys._base_executable, [sys._base_executable, __file__, *sys.argv[1:]])

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bin import shuttle_web
from webkiosk.data_paths import user_imports_dir, user_recordings_dir
from webkiosk.user_archive import write_snapshot, add_tree

DISCOVERY = b"artemis-shuttle/1"
PORT = 48762


def advertise():
    # The group is owned by this private D-Bus connection. Closing it revokes
    # the advertisement immediately, including when the terminal is cancelled.
    import dbus
    bus = dbus.SystemBus(private=True)
    service = "org.freedesktop.Avahi"
    server = dbus.Interface(bus.get_object(service, "/"), service + ".Server")
    group = dbus.Interface(bus.get_object(service, server.EntryGroupNew()), service + ".EntryGroup")
    group.AddService(-1, 0, 0, "Shuttle " + socket.gethostname(), "_artemis-shuttle._udp",
                     "", "", PORT, dbus.Array([], signature="ay"))
    group.Commit()
    return bus


def invite(session):
    code = f"{secrets.randbelow(100_000_000):08d}"
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(code.encode(), salt=salt, n=32768, r=8, p=1, maxmem=64 << 20)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers("ECDHE-PSK-CHACHA20-POLY1305")
    context.set_psk_server_callback(lambda identity: key if identity == "shuttle" else b"")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as discovery, socket.socket() as listener, shuttle_web.invite_browser() as web:
        discovery.bind(("", PORT))
        listener.bind(("", 0))
        listener.listen(2)
        offer = DISCOVERY + b" " + str(listener.getsockname()[1]).encode() + b" " + salt.hex().encode()
        try:
            announcement = advertise()
        except Exception:
            announcement = None  # Broadcast discovery remains available.
        alias = None
        if web is not None:
            try:
                alias = shuttle_web.advertise_alias()
            except Exception:
                pass  # The pedal hostname and LAN IP remain usable.
        if "--launchpad" in sys.argv:
            print(json.dumps({"code": code, "host": socket.gethostname() + ".local" if web else ""}), flush=True)
        else:
            qr = subprocess.check_output(["qrencode", "-t", "UTF8", "-m", "4", "-l", "L",
                                          f"artemis-shuttle://pair/{code}"], text=True)
            captions = {4: "SHUTTLE", 6: "Linux pairing code", 7: code, 10: "Expires in two minutes",
                        11: "Close to cancel"}
            if web is not None:
                captions[13] = "Web: " + socket.gethostname() + ".local"
            for index, line in enumerate(qr.splitlines()):
                print(line + "   " + captions.get(index, ""))
            sys.stdout.flush()
        deadline = time.monotonic() + 120
        failures = 0
        while time.monotonic() < deadline and failures < 5:
            readable, _, _ = select.select([listener, discovery] + ([web] if web else []), [], [], max(0, deadline - time.monotonic()))
            if discovery in readable:
                data, peer = discovery.recvfrom(128)
                if data == DISCOVERY:
                    discovery.sendto(offer, peer)
            if listener in readable or web in readable:
                browser = web in readable
                if browser:
                    raw, worker = shuttle_web.accept_browser(web, salt)
                else:
                    raw, _ = listener.accept()
                with raw:
                    raw.settimeout(10 if browser else 3)
                    if not browser:
                        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    try:
                        paired = context.wrap_socket(raw, server_side=True)
                        if announcement is not None:
                            announcement.close()
                        if alias is not None:
                            alias.close()
                        if browser:
                            session.callback(shuttle_web.reap, worker)
                        return paired
                    except OSError:
                        if browser:
                            shuttle_web.reap(worker)
                        failures += 1
    raise ValueError("Pairing expired. Launch Shuttle for a new code.")


def send(stream, message):
    stream.write(json.dumps(message, separators=(",", ":"), allow_nan=False).encode() + b"\n")
    stream.flush()


def read(stream):
    line = stream.readline(4097)
    if not line:
        raise EOFError
    if len(line) > 4096 or not line.endswith(b"\n"):
        raise ValueError("Invalid Shuttle request.")
    return json.loads(line)


def post(port, path, body, timeout=5):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        reply = json.load(connection.getresponse())
        if not reply.get("ok"):
            raise ValueError(reply.get("error") or reply.get("message") or "Houston rejected the request.")
        return reply.get("result", reply)
    finally:
        connection.close()


def rpc(method, params=None):
    return post(8765, "/rpc", {"id": "shuttle", "method": method, "params": params or {}})


def rack_update(previous, current):
    def shape(rack):
        return [(p["stackId"], p["instanceId"], p["id"], p["name"], p["enabled"], tuple(p["parameters"])) for p in rack]
    if previous is None or shape(previous) != shape(current):
        return {"rack": current}
    changes = []
    for old, pedal in zip(previous, current):
        for key, value in pedal["parameters"].items():
            if old["parameters"].get(key) != value:
                changes.append({"stackId": pedal["stackId"], "instanceId": pedal["instanceId"], "parameter": key, "value": value})
    return {"changes": changes}


@contextmanager
def display_invitation():
    # The browser connects once over a private local socket. A crashed invitation
    # may leave an inode behind, so place a fresh socket at the name atomically.
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    path = runtime / "artemis-shuttle-display.sock"
    with tempfile.TemporaryDirectory(dir=runtime) as tmp, socket.socket(socket.AF_UNIX) as listener:
        unique = Path(tmp) / "display"
        listener.bind(str(unique))
        listener.listen(1)
        listener.settimeout(1)
        inode = unique.stat().st_ino
        unique.replace(path)
        try:
            yield listener
        finally:
            if path.exists() and path.stat().st_ino == inode:
                path.unlink()


def control(stream, listener=None):
    display = None
    resources = ExitStack()
    previous = None
    pending = {}
    try:
        while True:
            command = read(stream)
            operation = command.get("op")
            if operation == "disconnect":
                return
            try:
                if operation == "surface" and listener is not None:
                    if display is None:
                        try:
                            peer, _ = listener.accept()
                        except TimeoutError:
                            raise ValueError("Waiting for the Houston display…")
                        peer.settimeout(8)
                        resources.enter_context(peer)
                        display = resources.enter_context(peer.makefile("rwb"))
                    send(display, {"events": command.get("events", [])})
                    line = display.readline(4 << 20)
                    if not line.endswith(b"\n"):
                        raise EOFError("Houston display closed.")
                    result = json.loads(line)
                elif operation == "rack":
                    rack = rpc("runtime.shuttle.rack")["rack"]
                    result = rack_update(previous, rack)
                    previous = rack
                elif operation in ("preview", "commit"):
                    params = {k: command[k] for k in ("stackId", "instanceId", "parameter", "value", "expected", "interactionId", "sequence")}
                    if not all(isinstance(params[k], (int, float)) and math.isfinite(params[k]) for k in ("value", "expected")):
                        raise ValueError("Invalid parameter value.")
                    params["shuttleExpected"] = params.pop("expected")
                    params["responseMode"] = "delta"
                    method = "preview" if operation == "preview" else "set"
                    result = rpc("runtime.virtualPedal.parameter." + method, params)
                    target = (params["stackId"], params["instanceId"], params["parameter"])
                    if operation == "preview":
                        pending[target] = params
                        result = {"queued": True}
                    else:
                        pending.pop(target, None)
                        # The acknowledgement changes the remote view between
                        # polls. Diff from what that view has actually received.
                        for pedal in previous or ():
                            if (pedal["stackId"], pedal["instanceId"]) == target[:2]:
                                pedal["parameters"][target[2]] = result["value"]
                else:
                    raise ValueError("Unknown control.")
                send(stream, {"id": command.get("id"), **result})
            except (ValueError, KeyError) as error:
                send(stream, {"id": command.get("id"), "op": operation, "error": str(error)})
    finally:
        resources.close()
        for params in pending.values():
            # Restore an unfinished drag only while its committed baseline still matches.
            try:
                rpc("runtime.virtualPedal.parameter.set", {**params, "value": params["shuttleExpected"], "sequence": params["sequence"] + 1})
            except (ValueError, OSError):
                pass


def run():
    with ExitStack() as session, invite(session) as conn, conn.makefile("rwb") as stream:
        conn.settimeout(120)
        print("Paired. Sending Houston data…", flush=True)
        with tempfile.TemporaryFile() as snapshot:
            with zipfile.ZipFile(snapshot, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
                write_snapshot(archive, portable=True)
                for name, root in (("Imports", user_imports_dir()), ("Recordings", user_recordings_dir())):
                    if root.is_dir():
                        add_tree(archive, root, Path("houston") / name, set())
            send(stream, {"bytes": snapshot.tell(), "device": hashlib.sha256(Path("/etc/machine-id").read_bytes()).hexdigest()[:32]})
            snapshot.seek(0)
            shutil.copyfileobj(snapshot, stream, length=256 * 1024)
            stream.flush()
        if read(stream) != {"op": "ready"}:
            return
        # The paired socket survives the terminal lease. Drop all PTY descriptors
        # before Houston takes the display, and leave no listening LAN port.
        reader, writer = os.pipe()
        if os.fork():
            os.close(writer)
            os.read(reader, 1)
            os._exit(0)
        os.close(reader)
        os.setsid()
        with open(os.devnull, "r+b", buffering=0) as null:
            for fd in range(3):
                os.dup2(null.fileno(), fd)
        os.write(writer, b"1")
        os.close(writer)
        try:
            with display_invitation() as listener:
                post(8764, "/api/apps/houston/launch", {}, timeout=90)
                send(stream, {"connected": True})
                conn.settimeout(12)
                control(stream, listener)
        except (ValueError, OSError, EOFError) as error:
            try:
                send(stream, {"error": str(error) or "Pedal disconnected."})
            except OSError:
                pass


if __name__ == "__main__":
    try:
        run()
    except (ValueError, OSError, EOFError) as error:
        print(str(error) or "Shuttle disconnected.", flush=True)
        time.sleep(2)
