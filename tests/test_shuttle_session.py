"""Check delta ordering and rollback using the same stream as a paired client."""
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("shuttle_gateway", Path(__file__).resolve().parents[1] / "bin" / "shuttle.py")
gateway = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gateway)


class Session:
    def __init__(self, commands):
        self.incoming = io.BytesIO(b"".join(json.dumps(c).encode() + b"\n" for c in commands))
        self.outgoing = io.BytesIO()
        self.readline = self.incoming.readline
        self.write = self.outgoing.write
        self.flush = self.outgoing.flush


class ShuttleSessionTests(unittest.TestCase):
    def setUp(self):
        self.target = {"stackId": "primary", "instanceId": "drive-2", "parameter": "tone"}
        self.control = {**self.target, "value": .6, "expected": .4, "interactionId": "drag-1", "sequence": 1}

    def test_local_undo_of_remote_commit_between_polls_reaches_controller(self):
        def active_rack():
            return {"rack": [{"stackId": "primary", "id": "drive", "instanceId": "drive-2",
                              "name": "Drive", "enabled": True, "parameters": {"tone": .4}}]}
        session = Session([{"op": "rack"}, {"op": "commit", **self.control}, {"op": "rack"}, {"op": "disconnect"}])
        with patch.object(gateway, "rpc", side_effect=[active_rack(), {"value": .6}, active_rack()]):
            gateway.control(session)
        last = json.loads(session.outgoing.getvalue().splitlines()[-1])
        self.assertEqual(last["changes"], [{**self.target, "value": .4}])

    def test_disconnect_during_drag_restores_baseline(self):
        session = Session([{"op": "preview", **self.control}])
        with patch.object(gateway, "rpc", return_value={}) as rpc, self.assertRaises(EOFError):
            gateway.control(session)
        method, params = rpc.call_args.args
        self.assertEqual(method, "runtime.virtualPedal.parameter.set")
        self.assertEqual((params["value"], params["shuttleExpected"], params["sequence"]), (.4, .4, 2))
