"""Test modem handoff checks with synthetic headers and device metadata."""

from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import titan2_ccci as ccci  # noqa: E402
import titan2_ufs as ufs  # noqa: E402
from usb_wire import sha  # noqa: E402


class ModemTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.node = self.root / ccci.MODEM[1:]
        self.node.mkdir(parents=True)
        (self.root / 'compatible').write_bytes(b'unihertz,titan2\0')
        (self.node / 'compatible').write_bytes(b'mediatek,mt6878-ccci\0')
        (self.node / 'status').write_bytes(b'disabled\0')
        self.info = self.node / 'ccci,modem_info_v2'
        self.fields = (65536, 1024, 0, 3, 2, 1, 0)
        self.info.write_bytes(ccci.HEADER.pack(*self.fields) + bytes(16))
        self.resv = self.root / 'reserved-memory'
        self.resv.mkdir()
        for prop in ('#size-cells', '#address-cells'):
            (self.resv / prop).write_bytes(struct.pack('>I', 2))
        (self.resv / 'ranges').touch()
        for i, name in enumerate((*ccci.SHARED, ccci.MD), 1):
            node = self.resv / str(i)
            node.mkdir()
            (node / 'compatible').write_bytes(name + b'\0')
            (node / 'no-map').touch()
            (node / 'reg').write_bytes(struct.pack('>QQ', 65536 * i, 65536))

    def isolation_calls(self):
        clear = ('regmap_clear_bits(scpsys->base, pd->data->ext_buck_iso_offs,'
                 '\n\t\t\t\t  pd->data->ext_buck_iso_mask);')
        enable = ('regmap_set_bits(scpsys->base, pd->data->ext_buck_iso_offs,'
                  '\n\t\t\t\tpd->data->ext_buck_iso_mask);')
        return clear, enable

    def test_isolation_experiment_requires_both_writes(self):
        import ccci_provider as provider

        clear, enable = self.isolation_calls()
        output = provider.check_isolation(clear + '\n' + enable)
        before, after = output.split('}\n')
        self.assertIn('tinux_md_isolation(scpsys, pd->data, false)', before)
        self.assertIn('goto err_pwr_ack;', before)
        self.assertIn('tinux_md_isolation(scpsys, pd->data, true)', after)
        self.assertIn('return ret;', after)
        for code in (clear, enable, clear * 2 + enable, clear + enable * 2):
            with self.assertRaisesRegex(ValueError, 'expected one isolation'):
                provider.check_isolation(code)

    def provider_calls(self):
        marker = 'static int scpsys_power_on_internal('
        body = [marker, *self.isolation_calls()]
        for direction, action in (('disable', 'clr'), ('enable', 'set')):
            body.extend([
                f'\tret = scpsys_bus_protect_{direction}(pd, 0);',
                f'\telse\n\t\tregmap_write(regmap, bpd->bus_prot_{action}, '
                'bpd->bus_prot_set_clr_mask);',
            ])
        return body

    def test_bus_protection_is_checked_at_both_boundaries(self):
        import ccci_provider as provider

        body = self.provider_calls()
        source = '\n'.join(body)
        result = provider.checked_provider(source)
        for direction, block in (('disable', 'false'), ('enable', 'true')):
            call = f'ret = scpsys_bus_protect_{direction}(pd, 0);'
            self.assertIn(call + '\n\tif (!ret && pd->data ==', result)
            self.assertIn(f'!tinux_md_bus(pd, {block})', result)
        self.assertEqual(result.count('else if (regmap_write('), 2)
        for key in body:
            with self.subTest(key=key):
                for change in ('', key + '\n' + key):
                    with self.assertRaises(ValueError):
                        provider.checked_provider(source.replace(key, change))

    def test_board_objects_include_the_checked_callbacks(self):
        import ccci_provider as provider
        import ccci_standby as standby

        source = '\n'.join(self.provider_calls())
        files = {provider.DRIVER: source}
        with patch.object(provider, 'verified', return_value=files):
            output = standby.provider(self.root)
        self.assertTrue(output.startswith(provider.checked_provider(source)))
        for state in ('true', 'false'):
            isolation = f'tinux_md_isolation(scpsys, pd->data, {state})'
            self.assertEqual(output.count(isolation), 1)
            self.assertEqual(output.count(f'tinux_md_bus(pd, {state})'), 1)

    def test_provider_shutdown_substitutions(self):
        import ccci_provider as provider

        put = '\tret = pm_runtime_put_sync(ccci->dev);\n'
        ack = ('\tif (ret >= 0 && mtk_ccci_md_pwr_ack(ccci) > 0) {\n'
               '\t\tret = -EIO;\n\t}\n')
        flight = ('\tmtk_ccci_sip(ccci, CCCI_SIP_MD_FLIGHT_MODE_SET, '
                  '1, 0, &res);\n')
        gate = '\tmtk_ccci_topckgen_md_clk(ccci, false);\n'
        off = ('static int mtk_ccci_power_off(void)\n{\n' + put + ack +
               '\tmdelay(4);\n' + flight + gate + '}\n')
        fsm = off + 'static int mtk_ccci_power_on(void)\n'
        self.assertEqual(provider.shutdown(fsm, False), off)
        updated = provider.shutdown(fsm, True)
        self.assertNotIn(put, updated)
        self.assertNotIn(ack, updated)
        self.assertLess(updated.index('test_put(ccci)'),
                        updated.index('test_off_complete(ccci)'))
        self.assertLess(updated.index('return -EIO;'), updated.index('mdelay'))
        self.assertLess(updated.index('mdelay'), updated.index('test_still_off'))
        self.assertLess(updated.index('test_still_off'), updated.index(flight))
        self.assertIn('if (res.a0 || mtk_ccci_topckgen_md_clk', updated)
        for anchor in (put, ack, flight, gate):
            for substitute in ('', anchor * 2):
                with self.assertRaisesRegex(ValueError, 'expected one'):
                    provider.shutdown(fsm.replace(anchor, substitute), True)

    def test_checked_provider_sources(self):
        from hashlib import sha256
        import ccci_provider as provider

        pins = {}
        for name in provider.PINS:
            data = name.as_posix().encode()
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            pins[name] = sha256(data).hexdigest()

        with patch.object(provider, 'PINS', pins):
            for name in pins:
                with self.subTest(name=name):
                    path = self.root / name
                    original = path.read_bytes()
                    path.write_bytes(original + b'!')
                    with self.assertRaisesRegex(ValueError, 'unrecognized'):
                        provider.source(self.root)
                    path.unlink()
                    with self.assertRaisesRegex(ValueError, 'missing regular'):
                        provider.source(self.root)
                    target = path.with_suffix('.copy')
                    target.write_bytes(original)
                    path.symlink_to(target)
                    with self.assertRaisesRegex(ValueError, 'missing regular'):
                        provider.source(self.root)
                    path.unlink()
                    path.write_bytes(original)

    def test_stages(self):
        ccci.check_handoff(self.root, False)
        with self.assertRaises(ValueError):
            ccci.check_handoff(self.root, True)
        (self.node / 'status').write_bytes(b'okay\0')
        ccci.check_handoff(self.root, True)
        for name in ccci.FORBIDDEN:
            with self.subTest(prop=name):
                path = self.node / name
                path.touch()
                with self.assertRaises(ValueError):
                    ccci.check_handoff(self.root, True)
                path.unlink()

    def test_lk_header(self):
        for pos, bad in [(0, 65537), (1, 65537), (1, 40), (2, 1), (3, 2),
                         (4, 0), (4, 14), (5, 2), (6, 1)]:
            with self.subTest(pos=pos, bad=bad):
                data = list(self.fields)
                data[pos] = bad
                self.info.write_bytes(ccci.HEADER.pack(*data))
                with self.assertRaisesRegex(ValueError, 'handoff'):
                    ccci.check_handoff(self.root, False)
        self.info.write_bytes(bytes(31))
        with self.assertRaisesRegex(ValueError, 'short'):
            ccci.check_handoff(self.root, False)

    def test_reservations(self):
        node = self.resv / '2'
        (node / 'no-map').unlink()
        with self.assertRaisesRegex(ValueError, 'invalid modem'):
            ccci.tag_window(self.resv)
        (node / 'no-map').touch()
        extra = self.resv / 'other'
        extra.mkdir()
        (extra / 'reg').write_bytes(struct.pack('>QQ', 65535, 2))
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            ccci.tag_window(self.resv)
        (extra / 'reg').write_bytes(struct.pack('>QQ', (1 << 64) - 1, 2))
        with self.assertRaisesRegex(ValueError, 'range'):
            ccci.tag_window(self.resv)
        (extra / 'reg').unlink()
        (extra / 'compatible').write_bytes((node / 'compatible').read_bytes())
        (extra / 'reg').write_bytes(struct.pack('>QQ', 500000, 65536))
        (extra / 'no-map').touch()
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            ccci.tag_window(self.resv)

    def driver_tree(self):
        params = self.root / 'sys/module/mtk_ccci/parameters'
        params.mkdir(parents=True)
        for name in ccci.PARAMS:
            (params / name).write_bytes(b'N\n')
        bus = self.root / 'sys/bus/platform'
        driver = bus / 'drivers/mtk-ccci-md'
        driver.mkdir(parents=True)
        return params, bus, driver

    def test_manual_binding_disabled(self):
        _, bus, driver = self.driver_tree()
        (driver / 'uevent').touch()
        ccci.check_driver(self.root, False)
        link = bus / 'devices/d180000.mddriver/driver'
        link.parent.mkdir(parents=True)
        for bound in (False, True):
            if bound:
                link.symlink_to(driver)
            for control in ('bind', 'unbind'):
                with self.subTest(bound=bound, control=control):
                    path = driver / control
                    path.touch(mode=0o200)
                    with self.assertRaisesRegex(ValueError, 'manual modem'):
                        ccci.check_driver(self.root, bound)
                    path.unlink()

    def test_controls_off(self):
        params, bus, driver = self.driver_tree()
        ccci.check_driver(self.root, False)
        for name in ccci.PARAMS:
            with self.subTest(name=name):
                (params / name).write_bytes(b'Y\n')
                with self.assertRaisesRegex(ValueError, 'parameter'):
                    ccci.check_driver(self.root, False)
                (params / name).write_bytes(b'N\n')
        link = bus / 'devices/d180000.mddriver/driver'
        link.parent.mkdir(parents=True)
        link.symlink_to(driver)
        with self.assertRaisesRegex(ValueError, 'binding'):
            ccci.check_driver(self.root, False)
        dev = self.root / 'dev'
        dev.mkdir()
        for name in ccci.DEVICES:
            (dev / name).touch()
        with self.assertRaisesRegex(ValueError, 'root-only'):
            ccci.check_driver(self.root, True)
        self.check_bound(dev)

    def check_bound(self, dev):
        original = Path.lstat
        info = SimpleNamespace(st_mode=stat.S_IFCHR | 0o600, st_uid=0)

        def metadata(path):
            return info if path.parent == dev else original(path)

        with patch.object(Path, 'lstat', metadata):
            ccci.check_driver(self.root, True)
            info.st_mode |= 0o004
            with self.assertRaisesRegex(ValueError, 'root-only'):
                ccci.check_driver(self.root, True)
            (self.root / 'sys/class/wwan/port').mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'WWAN'):
                ccci.check_driver(self.root, True)

    @unittest.skipUnless(all(map(shutil.which, ('dtc', 'fdtput', 'fdtget'))),
                         'needs device tree tools')
    def test_only_one_status_change(self):
        dtb = self.root / 'test.dtb'
        config = (b'CONFIG_WWAN=y\nCONFIG_MTK_CCCI=y\n'
                  b'CONFIG_OF_RESERVED_MEM=y\nCONFIG_CMDLINE=""\n')
        src = b'''/dts-v1/;
/ { soc@0 { mddriver@d180000 { status = "disabled"; };
    ufshci@112b0000 { mediatek,ufs-rtff-mtcmos; }; }; };
'''
        subprocess.run(['dtc', '-q', '-o', dtb, '-I', 'dts', '-O', 'dtb'],
                       input=src, check=True)
        before = dtb.read_bytes()
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            ccci.enable(dtb, config)
        with patch.object(ufs, 'TREE', sha(before)):
            with self.assertRaisesRegex(ValueError, 'configuration'):
                ccci.enable(dtb, config.replace(b'CCCI=y', b'CCCI=m'))
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                ccci.enable(dtb, config)
            self.assertEqual(dtb.read_bytes(), before)
            ref = self.root / 'ref.dtb'
            ref.write_bytes(before)
            subprocess.run(['fdtput', '-t', 's', ref, ccci.MODEM,
                            'status', 'okay'], check=True)
            with patch.object(ccci, 'PROBE_TREE', sha(ref.read_bytes())):
                ccci.enable(dtb, config)
                self.assertEqual(dtb.read_bytes(), ref.read_bytes())


class CcifTest(unittest.TestCase):
    windows = {ccci.SHARED[1]: (0x100000, 0x300000),
               ccci.SHARED[2]: (0x400000, 0x2000000)}
    layout = (
        'md ap 0x010000000 md 0000000000 size 0x00010000 inf 0 attr 0\n'
        'nc id 19 ap 0x100000 md +000000000 size 0xb4400 flags 0\n'
        'nc id 20 ap 0x200000 md +0x100000 size 0x1e400 flags 0\n'
        'nc id 14 ap 0x220000 md +0x120000 size 0x1000 flags 0\n'
        'nc id 14 ap 0x221000 md +0x121000 size 0x100 flags 0x4\n'
        'nc id  4 ap 0x222000 md +0x122000 size 0x1000 flags 0\n'
        'c  id  1 ap 0x400000 md +0x300000 size 0x1600000 flags 0\n')
    state = (
        'state: lk-owned\nsleep: CCIF clock request released\n'
        '[MISS] module parameter power_ctrl=1\n'
        '[MISS] MD power domain attached (disabled)\n'
        '[ok]  topckgen regmap\n[ok]  CCIF reset\n[ok]  CCISM_MCU memory\n'
        '[ok]  md-vmodem-supply\n[ok]  md-vsram-supply\n'
        '[ok]  md-vdigrf-supply\n')

    def test_lengths_only(self):
        report = ccci.check_layout(self.layout, self.windows)
        self.assertEqual(report, [
            'CCISM_MCU bytes=738304 minimum=737920',
            'CCISM_MCU_EXP bytes=123904 minimum=123520',
            'RUNTIME_DATA bytes=4096 minimum=4096',
            'CCB_CTRL bytes=4096 minimum=1280',
            'CCB_DHL bytes=23068672 minimum=2101248'])

    def test_cached_ccb_layout(self):
        for old, new in [('0x1600000', '0x200000'), ('0x400000', '0x400004'),
                         ('+0x300000', '+0x300004'), ('0x1600000', '0x201008'),
                         ('id  1 ', 'id  0 '), ('+0x300000', '+0x122000')]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                ccci.check_layout(self.layout.replace(old, new), self.windows)
        for ident in (2, 3, 5, 6):
            row = f'c id {ident} ap 0x1a00000 md +0x1900000 size 0x1000 flags '
            with self.subTest(ident=ident):
                with self.assertRaisesRegex(ValueError, 'split'):
                    ccci.check_layout(self.layout + row + '0', self.windows)
                ccci.check_layout(self.layout + row + '0x4', self.windows)

    def test_ccb_header_bound(self):
        prefix, ctrl = self.layout.split('nc id  4')
        data = prefix + 'nc id  4' + ctrl.replace('size 0x1000', 'size 0x500')
        self.assertEqual(ccci.check_layout(data, self.windows)[-2],
                         'CCB_CTRL bytes=1280 minimum=1280')
        with self.assertRaisesRegex(ValueError, 'CCB_CTRL'):
            ccci.check_layout(data.replace('0x500 ', '0x4fc '), self.windows)

    def test_ccb_missing_padding_duplicate_or_alias(self):
        header = next(row for row in self.layout.splitlines() if 'id  4' in row)
        for row in ('', header + '\n' + header, header.replace('flags 0', 'flags 0x4'),
                    header.replace('0x222000', '0x222001'),
                    header.replace('0x222000', '0x221080'),
                    header.replace('+0x122000', '+0x121080')):
            text = self.layout.replace(header + '\n', row + '\n' if row else '')
            with self.subTest(row=row):
                with self.assertRaisesRegex(ValueError, 'CCB_CTRL'):
                    ccci.check_layout(text, self.windows)

    def test_bad_regions(self):
        for old, new in [
                ('0xb4400', '0xb427c'), ('0x1e400', '0x1e27c'),
                ('size 0x1000 ', 'size 0xffc '), ('id 20', 'id 18'),
                ('flags 0x4', 'flags 0'), ('0x200000', '0x200001'),
                ('0x200000', '0x2f0000'), ('+0x120000', '+0xb4380'),
                ('+0x120000', '+0xbffffff0'), ('0x200000', '0x1b4380'),
                ('nc id 14', 'c  id 14'), ('c  id  1', 'z  id  1')]:
            with self.subTest(old=old, new=new):
                with self.assertRaises(ValueError):
                    ccci.check_layout(self.layout.replace(old, new), self.windows)

    def test_passive_checks(self):
        ccci.check_owner(self.state)
        for text in (self.state * 2, self.state + 'busy: locked',
                     self.state.replace('lk-owned', 'ready'),
                     self.state.replace('released', 'held'),
                     self.state.replace('md-vmodem', 'md-vsram'),
                     self.state.replace('[MISS]', '[ok]')):
            with self.assertRaises(ValueError):
                ccci.check_owner(text)

    @staticmethod
    def irq_map(tree):
        (tree / 'interrupt-names').write_bytes(b'wdt\0ccif0\0ccif1\0')
        (tree / 'interrupts').write_bytes(struct.pack(
            '>12I', 0, 491, 4, 0, 0, 228, 4, 0, 0, 229, 4, 0))

    def test_interrupt_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            self.irq_map(tree)
            ccci.check_irq_map(tree)
            expected = (tree / 'interrupts').read_bytes()
            for name, value in (
                    ('interrupts', expected[:-4]),
                    ('interrupts', expected[:32] + expected[16:32]),
                    ('interrupts', expected[:11] + b'\1' + expected[12:]),
                    ('interrupt-names', b'wdt\0ccif1\0ccif0\0'),
                    ('interrupts-extended', expected)):
                with self.subTest(prop=name):
                    self.irq_map(tree)
                    (tree / name).write_bytes(value)
                    with self.assertRaisesRegex(ValueError, 'interrupt map'):
                        ccci.check_irq_map(tree)

    def test_preflight(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tree = root / 'sys/firmware/devicetree/base' / ccci.MODEM[1:]
            tree.mkdir(parents=True)
            self.irq_map(tree)
            names = b'\0'.join(x.encode() for x in ccci.CLOCKS)
            (tree / 'clock-names').write_bytes(names + b'\0')
            debug = root / 'sys/kernel/debug'
            md = debug / 'd180000.mddriver'
            md.mkdir(parents=True)
            (md / 'fsm').write_text(self.state)
            (md / 'lk_layout').write_text(self.layout)
            for name in ccci.CLOCKS:
                clk = debug / 'clk' / ('ifrao_' + name.replace('-', '_'))
                clk.mkdir(parents=True)
                (clk / 'clk_prepare_count').write_text('0')
                (clk / 'clk_enable_count').write_text('0')
            with patch.object(ccci, 'check_driver') as driver, \
                    patch.object(ccci, 'check_handoff'), \
                    patch.object(ccci, 'reservations', return_value=self.windows):
                self.assertEqual(len(ccci.check_ccif(root)), 7)
                self.assertEqual(driver.call_count, 2)
                (clk / 'clk_enable_count').write_text('1')
                with self.assertRaisesRegex(ValueError, 'reference'):
                    ccci.check_ccif(root)
                (tree / 'tinux,ram-window').touch()
                with self.assertRaisesRegex(ValueError, 'passive profile'):
                    ccci.check_ccif(root)


class ReplayTest(unittest.TestCase):
    def test_rpc_sources_pinned(self):
        import ccci_rpc

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            header = root / ccci_rpc.BASE / 'mtk_ccci.h'
            header.parent.mkdir(parents=True)
            header.write_bytes(b'unverified')
            with self.assertRaisesRegex(ValueError, 'unrecognized'):
                ccci_rpc.source(root)
            original = header.rename(header.with_suffix('.original'))
            header.symlink_to(original)
            with self.assertRaisesRegex(ValueError, 'regular'):
                ccci_rpc.source(root)

    def test_pins_checked_before_compiling(self):
        import ccci_replay as replay

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(replay.subprocess, 'run') as compiler:
            root = Path(tmp)
            file = root / replay.FSM
            file.parent.mkdir(parents=True)
            file.write_text('untested kernel')
            with self.assertRaisesRegex(ValueError, 'unrecognized source'):
                replay.run(root, True)
            with self.assertRaisesRegex(ValueError, 'revision'):
                replay.candidate(file.read_text())
            compiler.assert_not_called()

    def test_standby_requires_pinned_platform_source(self):
        import ccci_standby as standby

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(standby, 'verified', return_value={}), \
                patch.object(standby.subprocess, 'run') as compiler:
            root = Path(tmp)
            folder = (root / standby.FSM).parent
            folder.mkdir(parents=True)
            platform = folder / standby.MD
            platform.write_text('changed')
            for strict in (False, True):
                with self.assertRaisesRegex(ValueError, 'unrecognized'):
                    standby.run(root, strict)
            target = platform.rename(folder / 'other.c')
            platform.symlink_to(target)
            with self.assertRaisesRegex(ValueError, 'regular'):
                standby.run(root, True)
            compiler.assert_not_called()

    def test_calibration_owner(self):
        src = ROOT / 'tests/ccci_calibration.c'
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'owner'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            src, '-o', binary], check=True, timeout=30)
            run = subprocess.run([binary], text=True, capture_output=True,
                                 check=True, timeout=10)
            self.assertEqual(run.stdout, 'Calibration owner contract passed.\n')

    def test_recovery_requires_guard(self):
        import ccci_replay as replay

        with self.assertRaisesRegex(ValueError, 'guarded path'):
            replay.source(ROOT, guarded=False, recover=True)

    def test_observer_pin_checked_before_compiling(self):
        import ccci_replay as replay

        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(replay.subprocess, 'run') as compiler:
            root = Path(tmp)
            folder = (root / replay.FSM).parent
            folder.mkdir(parents=True)
            for name in replay.HASHES:
                (folder / name).write_bytes(b'')
            hashes = dict.fromkeys(replay.HASHES, replay.sha256(b'').hexdigest())
            with patch.object(replay, 'HASHES', hashes):
                for name in ('mtk_ccci_hif.c', 'mtk_ccci_ccif.c'):
                    with self.subTest(name=name):
                        (folder / name).write_bytes(b'changed')
                        with self.assertRaisesRegex(ValueError, 'unrecognized'):
                            replay.run(root, guarded=True, recover=True)
                        (folder / name).write_bytes(b'')
            compiler.assert_not_called()

    def test_requires_bound(self):
        run = subprocess.run(
            [sys.executable, '-IB', ROOT / 'tools/titan2_ccci.py', '--ccif'],
            capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode, 2)
        self.assertIn('--ccif requires --bound', run.stderr)
