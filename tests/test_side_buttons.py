"""Side buttons keep ordinary key and wakeup properties on the native tree."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import titan2_gpu as menu  # noqa: E402

SOURCE = b"""/dts-v1/;
/ {
    soc@0 {
        spmi@1cc04000 {
            pmic@4 {
                keys {
                    power { linux,keycodes = <116>; wakeup-source; };
                    home { linux,keycodes = <249>; wakeup-source; };
                };
            };
        };
    };
    gpio-keys {
        key-volume-up { linux,code = <115>; };
        key-volume-down { linux,code = <114>; };
        key-func2 { linux,code = <250>; wakeup-source; };
    };
};
"""


class SideButtonTest(unittest.TestCase):
    def test_gnome_defaults_only_change_tapping(self):
        path = ROOT / 'configs/20-pointer'
        group, *values = path.read_text().splitlines()
        self.assertEqual(group, '[org/gnome/desktop/peripherals/touchpad]')
        self.assertCountEqual(values, ['tap-to-click=false',
                                       'tap-and-drag=false',
                                       'tap-and-drag-lock=false'])

    def test_reject_unknown_tree(self):
        with self.assertRaises(ValueError):
            menu.pointer_buttons(Path(__file__))

    @unittest.skipUnless(all(shutil.which(s) for s in
                             ('dtc', 'fdtget', 'fdtput')), 'requires dtc')
    def test_only_two_keycodes_change(self):
        def compile_tree(text):
            return subprocess.check_output(
                ['dtc', '-q', '-I', 'dts', '-O', 'dtb'], input=text)

        original = compile_tree(SOURCE)
        expected = compile_tree(SOURCE.replace(b'<249>', b'<272>')
                                .replace(b'<250>', b'<273>'))
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(menu, 'IR_TREE', menu.sha(original)), \
                patch.object(menu, 'BUTTON_TREE', menu.sha(expected)):
            dt = Path(tmp) / 'board.dtb'
            dt.write_bytes(original)
            menu.pointer_buttons(dt)
            self.assertEqual(dt.read_bytes(), expected)
            with self.assertRaises(ValueError):
                menu.pointer_buttons(dt)
            wrong = compile_tree(SOURCE.replace(b'<249>', b'<116>'))
            dt.write_bytes(wrong)
            with patch.object(menu, 'IR_TREE', menu.sha(wrong)):
                with self.assertRaises(ValueError):
                    menu.pointer_buttons(dt)
            self.assertEqual(dt.read_bytes(), wrong)
