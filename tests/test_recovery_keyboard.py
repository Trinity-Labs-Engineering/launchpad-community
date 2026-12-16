from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "onscreen-keyboard" / "native"))

from gtk_keyboard.model import rows, shortcut_arguments  # noqa: E402


class RecoveryKeyboardLayoutTests(unittest.TestCase):
    def test_browser_shortcuts_reserve_real_keycodes_without_pressing_padding(self) -> None:
        keys = ("-M", "ctrl", "-k", "l", "-s", "150", "-k", "c", "-m", "ctrl")
        command = shortcut_arguments(keys)
        padding = command[:92]
        self.assertEqual(padding[::2], ["-p"] * 46)
        self.assertEqual(padding[1::2][37], "l")
        self.assertEqual(padding[1::2][45], "c")
        self.assertEqual(command[92:], [*keys, "-s", "100"])

    def test_every_full_layout_uses_three_24_column_rows(self) -> None:
        for layer in ("alpha", "number", "symbol"):
            with self.subTest(layer=layer):
                layout = rows(layer)
                self.assertEqual(len(layout), 3)
                self.assertEqual([sum(key.span for key in row) for row in layout], [24, 24, 24])

    def test_alpha_shift_matches_shared_keyboard(self) -> None:
        first_row = rows("alpha", shifted=True)[0]
        self.assertEqual([key.label for key in first_row], ["HIDE", *list("QWERTYUIOP"), "DEL"])

    def test_layer_switches_are_explicit_actions(self) -> None:
        switches = [key for row in rows("number") for key in row if key.action == "layer"]
        self.assertEqual([(key.label, key.value) for key in switches], [(".?", "symbol"), ("ABC", "alpha")])


if __name__ == "__main__":
    unittest.main()
