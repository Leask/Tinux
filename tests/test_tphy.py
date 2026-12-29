"""Regression checks for the single-registration T-PHY change."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import titan2_tphy as phy  # noqa: E402


class TphyTest(unittest.TestCase):
    def test_reject_wrong_input(self):
        with self.assertRaisesRegex(ValueError, 'unmodified'):
            phy.prepare(b'unrelated kernel')
        for data in (phy.FIELD, phy.CREATE, phy.FIELD + phy.CREATE * 2):
            with patch.object(phy, 'SOURCE', sha256(data).hexdigest()):
                with self.assertRaisesRegex(ValueError, 'layout'):
                    phy.prepare(data)

    def test_guard_only_file_creation(self):
        fixture = b''.join([
            b'#include <stdbool.h>\nstruct instance {\n', phy.FIELD, b'};\n',
            b'static int created, setups;\n',
            b'#define debugfs_create_file(name, inst) (++created)\n',
            b'static void files(struct instance *inst) {\n',
            phy.CREATE, b' inst);\n}\n',
            b'static void lookup(struct instance *inst) {\n',
            b'    setups++;\n    files(inst);\n}\n',
            b'int main(void) {\n',
            b'    struct instance a = {0}, b = {0};\n',
            b'    lookup(&a); lookup(&a); lookup(&b); lookup(&a);\n',
            b'    return setups != 4 || created != 2;\n}\n',
        ])
        with patch.object(phy, 'SOURCE', sha256(fixture).hexdigest()):
            changed = phy.prepare(fixture)
            with self.assertRaises(ValueError):
                phy.prepare(changed)
        self.assertEqual(changed.replace(phy.FLAG, b'').replace(phy.GUARD, b''),
                         fixture)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'check'
            subprocess.run(['cc', '-std=c11', '-Werror', '-x', 'c', '-',
                            '-o', target], input=changed, check=True, timeout=30)
            subprocess.run([target], check=True, timeout=5)
