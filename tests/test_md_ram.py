"""Diskless handoff checks using only in-memory wire data and temp files."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import gzip
import inspect
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import titan2_md_bundle as bundle  # noqa: E402
import titan2_md_link as link  # noqa: E402
import titan2_md_menu as menu  # noqa: E402
import titan2_md_pid1 as pid  # noqa: E402
from titan2_gpu import installed_menu  # noqa: E402


class BundleTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.base = self.folder / 'source'
        self.record = self.base / bundle.RECORD
        self.record.parent.mkdir(parents=True)
        self.record.write_bytes(bytes(2432))
        (self.base / 'md_cmn').mkdir()
        self.data = bundle.pack(self.base)
        self.digest = sha256(self.data).hexdigest()
        self.image = b'mock container'
        for key, value in [('IMAGE', len(self.image)),
                           ('FIRMWARE', sha256(self.image).hexdigest())]:
            change = patch.object(bundle, key, value)
            change.start()
            self.addCleanup(change.stop)

    def test_layout(self):
        target = self.folder / 'ram'
        with patch.object(os, 'chown'):
            bundle.install(target, self.image, self.data, self.digest, 45)
        self.assertEqual(bundle.pack(target / 'store/ro/nvdata'), self.data)
        self.assertFalse(list((target / 'store/rw').iterdir()))
        self.assertEqual((target / 'modem.img').read_bytes(), self.image)
        pin = target / 'store/ro/nvdata' / bundle.RECORD
        self.assertEqual(pin.stat().st_mode & 0o777, 0o440)

    def test_corrupt(self):
        for image, data in ((b'x', self.data), (self.image, self.data[:-1])):
            with self.assertRaises(ValueError):
                bundle.validate(image, data, self.digest)

    def test_truncated(self):
        for size in range(len(self.data)):
            with self.assertRaises(ValueError):
                list(bundle.records(self.data[:size]))

    def test_extra_fields(self):
        for name in ('md', 'md/../oops', '/md/file', 'md//x', 'md/x\n',
                     'md/new/name', 'md_cmn/.', 'other', bundle.RECORD):
            record = bundle.HEADER.pack(len(name), 0) + name.encode()
            with self.assertRaises(ValueError):
                list(bundle.records(self.data + record))

    def test_aliases(self):
        path = self.base / 'md_cmn/link'
        path.symlink_to(self.record)
        with self.assertRaises(ValueError):
            bundle.pack(self.base)
        path.unlink()
        os.link(self.record, path)
        with self.assertRaises(ValueError):
            bundle.pack(self.base)

    def transfer(self, frame):
        with redirect_stdout(StringIO()):
            a, b = socket.socketpair()
            with a, b, patch.object(bundle, 'install') as install:
                a.sendall(frame)
                a.shutdown(socket.SHUT_WR)
                pid.receive(b.fileno(), b'x' * 32, self.digest)
                install.assert_called_once_with(pid.SPOOL, self.image,
                                                self.data, self.digest, pid.FS,
                                                pid.RPC)
                b.shutdown(socket.SHUT_WR)
                self.assertEqual(a.recv(256), b'MD1 ' + b'x' * 32 + b'\nOK\n')

    def test_framing(self):
        packet = (b'MDRAM\n' + len(self.data).to_bytes(4, 'big')
                  + self.image + self.data + b'ARM\n')
        self.transfer(packet)
        for frame in (packet[:-1], packet[:10], packet[1:],
                      b'MDRAM\n' + bytes(4), b'MDRAM\n' + b'\xff' * 4):
            with self.assertRaises(ValueError):
                self.transfer(frame)

    def test_only_one_start_even_on_failure(self):
        modem = pid.Trial()
        with (patch.object(pid, 'diskless'), patch.object(pid, 'parameters'),
              patch.object(pid, 'unused'), patch.object(pid, 'battery'),
              patch.object(pid, 'step'), patch.object(pid, 'write') as send):
            send.side_effect = OSError('simulated')
            with self.assertRaises(OSError):
                modem.start_guarded()
            with self.assertRaises(ValueError):
                modem.start_guarded()
            send.assert_called_once_with(pid.md.FSM, 'start')

    def test_no_start_when_guard_rejects(self):
        for key in ('diskless', 'parameters', 'unused', 'battery'):
            with (patch.object(pid, 'diskless'), patch.object(pid, 'parameters'),
                  patch.object(pid, 'unused'), patch.object(pid, 'battery'),
                  patch.object(pid, 'write') as send):
                getattr(pid, key).side_effect = ValueError
                with self.assertRaises(ValueError):
                    pid.Trial().start_guarded()
                send.assert_not_called()


class LinkTest(unittest.TestCase):
    token = b'd' * 32

    def exchange(self, rounds, shipment, failure=None):
        from concurrent.futures import ThreadPoolExecutor

        called = []
        observed = []

        def check(stage):
            called.append(stage)
            if failure == stage:
                raise ValueError('must stay on the phone')

        checks = {s: lambda s=s: check(s) for s in link.STAGES}
        with ThreadPoolExecutor(1) as workers:
            left, right = socket.socketpair()
            with left, right:
                result = workers.submit(link.device, left.fileno(),
                                        self.token, checks)
                args = right.fileno(), self.token, observed.append
                if failure:
                    with self.assertRaises(ValueError):
                        link.host(*args, rounds=rounds, shipment=shipment)
                    with self.assertRaises(ValueError):
                        result.result(1)
                    self.assertEqual(called[-1], failure)
                else:
                    link.host(*args, rounds=rounds, shipment=shipment)
                    self.assertIs(result.result(1), shipment)
                    self.assertEqual(called, list(link.STAGES) * rounds)
                self.assertEqual(observed, [s.decode() for s in called])

    def test_leaf_failure_stops_or_returns_without_start(self):
        from concurrent.futures import ThreadPoolExecutor

        def fail():
            raise link.LeafRefusal(b'010')

        checks = dict.fromkeys(link.STAGES, self.fail)
        checks[b'APU'] = lambda: None
        checks[b'POLICY'] = fail
        for shipment in (True, False):
            left, right = socket.socketpair()
            seen = []
            with ThreadPoolExecutor(1) as workers, left, right:
                peer = workers.submit(link.device, left.fileno(),
                                      self.token, checks)
                with self.assertRaises(link.LeafRefusal) as ctx:
                    link.host(right.fileno(), self.token, seen.append,
                              rounds=2, shipment=shipment)
                self.assertEqual(ctx.exception.flags, b'010')
                self.assertEqual(seen, ['APU', 'POLICY'])
                if shipment:
                    with self.assertRaises(link.LeafRefusal):
                        peer.result(1)
                else:
                    self.assertIs(peer.result(1), False)

    def test_rejected_leaf_never_takes_an_action_except_back(self):
        def fail():
            raise link.LeafRefusal(b'001')

        checks = dict.fromkeys(link.STAGES, self.fail)
        checks[b'APU'] = lambda: None
        checks[b'POLICY'] = fail
        for action in (b'START\n', b'AGAIN\n', b'OTHER\n'):
            left, right = socket.socketpair()
            with left, right:
                right.sendall(b'MDCHK\nCHECK ' + self.token + b'\n' + action)
                with self.assertRaises(link.LeafRefusal):
                    link.device(left.fileno(), self.token, checks)
                left.shutdown(socket.SHUT_WR)
                self.assertEqual(right.recv(512), link.hello(self.token) +
                                 b'APU\nOK\nPOLICY\nPD\n001\n')

    def test_leaf_frame_is_bounded_and_negative_only(self):
        for bad in (b'000', b'01F', b'01e0', b'0\n2', b'007', b'01b',
                    b'001 private', b'0\x000', b'01', b'\xff\xff\xff'):
            left, right = socket.socketpair()
            with left, right:
                right.sendall(link.hello(self.token) +
                              b'APU\nOK\nPOLICY\nPD\n' + bad + b'\n')
                right.shutdown(socket.SHUT_WR)
                with self.assertRaises(ValueError):
                    link.host(left.fileno(), self.token, lambda name: None)
                left.shutdown(socket.SHUT_WR)
                self.assertEqual(right.recv(512),
                                 b'MDCHK\nCHECK ' + self.token + b'\n')

    def test_recheck_and_return(self):
        self.exchange(link.ROUNDS, False)

    def test_shipment_requires_a_complete_check(self):
        self.exchange(1, True)
        for stage in link.STAGES:
            with self.subTest(stage=stage):
                self.exchange(1, True, stage)

    def test_no_legacy_or_mismatched_client(self):
        for frame in (b'MDRAM\n', b'MDCHK\nCHECK ' + b'a' * 32 + b'\n'):
            left, right = socket.socketpair()
            with left, right:
                right.sendall(frame)
                right.shutdown(socket.SHUT_WR)
                checks = dict.fromkeys(link.STAGES, self.fail)
                with self.assertRaises(ValueError):
                    link.device(left.fileno(), self.token, checks)

    def test_limit_and_unknown_action(self):
        for action in (b'AGAIN\n' * link.ROUNDS,
                       b'WRITE\n', b'BACK!\n', b'STAR'):
            left, right = socket.socketpair()
            with left, right:
                right.sendall(b'MDCHK\nCHECK ' + self.token + b'\n' + action)
                right.shutdown(socket.SHUT_WR)
                checks = dict.fromkeys(link.STAGES, lambda: None)
                with self.assertRaises(ValueError):
                    link.device(left.fileno(), self.token, checks)
        for count in (0, True, link.ROUNDS + 1):
            with self.assertRaises(ValueError):
                link.host(-1, self.token, self.fail, rounds=count)

    def test_probe_never_runs_helpers(self):
        with (patch.object(pid, 'step'), patch.object(pid, 'diskless'),
              patch.object(pid, 'kernel_health'),
              patch.object(pid, 'usb', return_value=False),
              patch.object(pid, 'bootloader') as restart,
              patch.object(pid, 'helpers') as helpers,
              patch.object(pid, 'write') as write):
            pid.run()
            restart.assert_called_once_with()
            helpers.assert_not_called()
            write.assert_not_called()

    def test_usb_role_settles_before_bind(self):
        with (patch.object(pid, 'SYS') as sysfs, patch.object(pid, 'step'),
              patch.object(pid.time, 'sleep') as sleep,
              patch.object(pid, 'read', side_effect=['none', 'device'])):
            sysfs.glob.side_effect = [[], ['role'], ['role'], ['udc']]
            pid.wait_usb()
            self.assertEqual(sleep.call_count, 2)
            sysfs.glob.side_effect = [['first', 'second']]
            with self.assertRaises(ValueError):
                pid.wait_usb()
            sysfs.glob.side_effect = [[]] * 100
            with self.assertRaises(ValueError):
                pid.wait_usb()

    def test_reboot_targets_only_the_bootloader(self):
        with (patch.object(pid.os, 'getpid', return_value=1),
              patch.object(pid.os, 'uname') as uname,
              patch.object(pid, 'only') as modes,
              patch.object(pid, 'step'),
              patch.object(pid, 'kernel_health') as health,
              patch.object(pid, 'LIB') as libc):
            uname.return_value.machine = 'aarch64'
            modes.return_value = 'normal recovery'
            with self.assertRaises(ValueError):
                pid.bootloader()
            libc.syscall.assert_not_called()
            modes.return_value = 'normal bootloader recovery'
            with self.assertRaises(OSError):
                pid.bootloader()
            health.assert_called_once_with()
            libc.syscall.assert_called_once()
            command, magic, second, mode, arg = libc.syscall.call_args.args
            self.assertEqual((command, magic.value, second, mode.value, arg),
                             (142, 0xfee1dead, 672274793, 0xa1b2c3d4,
                              b'bootloader'))

    def test_reboot_needs_pid1(self):
        with (patch.object(pid.os, 'getpid', return_value=10),
              patch.object(pid, 'LIB') as libc):
            with self.assertRaises(ValueError):
                pid.bootloader()
            libc.syscall.assert_not_called()


class KernelHealthTest(unittest.TestCase):
    def test_oops_policy(self):
        with patch.object(pid, 'read', side_effect=['1', '0', '0']):
            pid.kernel_health()
        for reads in (['0'], ['1', '10'], ['1', '0', '128'],
                      ['1', '0', '640'], ['1', '0', 'invalid']):
            with (self.subTest(reads=reads),
                  patch.object(pid, 'read', side_effect=reads),
                  self.assertRaises(ValueError)):
                pid.kernel_health()

    def test_refuse_usb_after_oops(self):
        with (patch.object(pid, 'step'), patch.object(pid, 'diskless'),
              patch.object(pid, 'kernel_health', side_effect=ValueError) as gate,
              patch.object(pid, 'usb') as usb):
            with self.assertRaises(ValueError):
                pid.run()
            gate.assert_called_once_with()
            usb.assert_not_called()

    def test_recheck_before_modem_start(self):
        with (patch.object(pid, 'read', side_effect=['1', '0', '128']),
              patch.object(pid, 'write') as send):
            with self.assertRaises(ValueError):
                pid.Trial().start_guarded()
            send.assert_not_called()


class InitTest(unittest.TestCase):
    def test_bootstrap_and_script_locations(self):
        import titan2_md_initrd as builder
        runtime = b'base'
        stub = b'fake executable'
        args = b'1' * 64, b'2' * 32
        with (patch.object(builder, 'RUNTIME', sha256(runtime).hexdigest()),
              patch.object(builder, 'BOOTSTRAP', sha256(stub).hexdigest())):
            for base, first in ((b'', stub), (runtime, b'')):
                with self.assertRaises(ValueError):
                    builder.assemble(base, first, *args)
            output = builder.assemble(runtime, stub, *args)
            self.assertTrue(output.startswith(runtime))
            archive = gzip.decompress(output[len(runtime):])
            self.assertIn(b'init\0', archive)
            self.assertEqual(archive.count(stub), 1)
            self.assertIn(b'libexec/tinux-md.py\0', archive)
            self.assertEqual(archive.count(Path(pid.__file__).read_bytes()), 1)

            marker = b'return-result\0'
            collector = b'libexec/titan2_md_result.py\0'
            self.assertNotIn(marker, archive)
            self.assertNotIn(collector, archive)
            opted = builder.assemble(runtime, stub, *args, return_result=True)
            extra = gzip.decompress(opted[len(runtime):])
            self.assertIn(marker, extra)
            self.assertIn(collector, extra)
            with self.assertRaises(ValueError):
                builder.assemble(runtime, stub, *args, return_result=1)
            probe = builder.assemble(runtime, stub, *args, probe_only=True)
            checks = gzip.decompress(probe[len(runtime):])
            self.assertIn(b'probe-only\0', checks)
            self.assertNotIn(marker, checks)
            self.assertNotIn(collector, checks)
            for mode in ({'probe_only': 1},
                         {'probe_only': True, 'return_result': True}):
                with self.assertRaises(ValueError):
                    builder.assemble(runtime, stub, *args, **mode)

    def test_no_early_seed_or_hidden_platform_failure(self):
        from ready_boot import verify_lab
        text, start = inspect.getsourcelines(pid.check_platform)
        at, = (n for n, s in enumerate(text, start) if 'unihertz,titan2' in s)
        lines = ['TINUX_MD RANDOM_WAIT', '[    3.2] random: crng init done',
                 'TINUX_MD RANDOM_READY', 'TINUX_MD pid1',
                 'TINUX_MD platform', '[    3.4] TINUX_MD platform',
                 f'TINUX_REJECT platform line {at} errno 0',
                 'POWER OFF IN 60s']
        log = '\n'.join(lines)
        verify_lab(log)
        early = lines[1::-1] + lines[2:]
        for bad in ('\n'.join(early), log.replace('RANDOM_READY', 'FAIL'),
                    log.replace('errno 0', 'errno 2'),
                    log + '\nTINUX_MD gadget', log + '\nKernel panic',
                    log + '\nFatal Python error: _Py_HashRandomization_Init'):
            with self.assertRaises(RuntimeError):
                verify_lab(bad)


class IsolationTest(unittest.TestCase):
    def setUp(self):
        from titan2_modem_tree import ISOLATED
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dt = Path(folder.name) / 'tree'
        self.sysfs = Path(folder.name) / 'sys'
        root = patch.object(pid, 'SYS', self.sysfs)
        root.start()
        self.addCleanup(root.stop)
        self.files = []
        for node in ISOLATED:
            path = self.dt / node.lstrip('/') / 'status'
            path.parent.mkdir(parents=True)
            path.write_bytes(b'disabled\0')
            self.files.append(path)

    def test_live_tree_must_keep_all_six_devices_disabled(self):
        self.assertEqual(len(self.files), 6)
        pid.check_isolation(self.dt)
        for path in self.files:
            with self.subTest(node=path.parent.name):
                path.write_bytes(b'okay\0')
                with self.assertRaises(ValueError):
                    pid.check_isolation(self.dt)
                path.unlink()
                with self.assertRaises(FileNotFoundError):
                    pid.check_isolation(self.dt)
                path.write_bytes(b'disabled\0')

    def test_reject_radio_even_before_network_interface(self):
        for kind in ('ieee80211', 'bluetooth'):
            device = self.sysfs / 'class' / kind / 'registered'
            device.mkdir(parents=True)
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                pid.check_isolation(self.dt)
            device.rmdir()
        pid.check_isolation(self.dt)

    def test_refuse_wrong_device_before_edit(self):
        import titan2_modem_tree as builder
        for target in builder.ISOLATED:
            def lookup(path, node, prop):
                if prop == 'compatible':
                    return 'wrong' if node == target else builder.ISOLATED[node]
                return 'okay'

            with (self.subTest(target=target),
                  patch.object(builder, 'read_property', side_effect=lookup),
                  patch.object(builder.subprocess, 'run') as run,
                  self.assertRaisesRegex(ValueError, 'unexpected lab device')):
                builder.isolate(self.dt)
            run.assert_not_called()


class MenuTest(unittest.TestCase):
    def test_manual_only(self):
        prior = installed_menu()
        ram = menu.config(prior)
        self.assertIn(b'TIMEOUT 0\nDEFAULT rescue\n', ram)
        self.assertEqual(ram.count(b'\nLABEL '), 2)
        self.assertIn(prior[prior.index(b'LABEL rescue\n'):], ram)
        lab = ram.split(b'LABEL md\n', 1)[1]
        self.assertIn(b' oops=panic panic=0 ', lab)
        self.assertEqual(lab.count(b' panic='), 1)
        self.assertEqual(lab.split().count(b'loglevel=7'), 1)
        self.assertNotIn(b'debian', ram)
        self.assertNotIn(b'tinux.stage=', ram)
        self.assertNotIn(b'wwan_ports=1', ram)
        self.assertNotIn(b'mtk_ccci.data=1', ram)
        with self.assertRaises(ValueError):
            menu.config(prior.replace(b'tinux.rescue=1', b'tinux.rescue=0'))


class PlatformTest(unittest.TestCase):
    token = b'6' * 32

    def test_loader_is_exclusive(self):
        import titan2_md_initrd as builder
        with (patch.object(builder, 'RUNTIME', sha256(b'a').hexdigest()),
              patch.object(builder, 'BOOTSTRAP', sha256(b'b').hexdigest())):
            args = b'a', b'b', b'1' * 64, self.token
            raw = builder.assemble(*args, platform_only=True)
            archive = gzip.decompress(raw[1:])
            self.assertIn(b'platform-only\0', archive)
            self.assertIn(b'return-result\0', archive)
            self.assertNotIn(b'probe-only\0', archive)
            passive = builder.assemble(*args, passive_only=True)
            overlay = gzip.decompress(passive[1:])
            self.assertIn(b'passive-only\0', overlay)
            self.assertNotIn(b'platform-only\0', overlay)
            idle = builder.assemble(*args, passive_only=True, idle_control=True)
            self.assertIn(b'idle-control\0', gzip.decompress(idle[1:]))
            self.assertNotIn(b'idle-control\0', overlay)
            active = builder.assemble(*args, return_result=True,
                                      ready_idle=True)
            lab = gzip.decompress(active[1:])
            self.assertIn(b'ready-idle\0', lab)
            self.assertIn(b'return-result\0', lab)
            self.assertNotIn(b'passive-only\0', lab)
            self.assertNotIn(b'ready-idle\0', gzip.decompress(idle[1:]))
            for mode in ({'idle_control': True}, {'idle_control': 1},
                         {'ready_idle': True}, {'ready_idle': 1},
                         {'ready_idle': True, 'passive_only': True},
                         {'ready_idle': True, 'probe_only': True},
                         {'ready_idle': True, 'return_result': True,
                          'idle_control': True},
                         {'platform_only': 1}, {'passive_only': 1},
                         {'passive_only': True, 'platform_only': True},
                         {'passive_only': True, 'return_result': True},
                         {'platform_only': True, 'return_result': True},
                         {'platform_only': True, 'probe_only': True}):
                with self.assertRaises(ValueError):
                    builder.assemble(*args, **mode)

    def test_latch_keeps_only_one_consistent_probe_step(self):
        sample = (b'6,151,672341,-;mtk-lpm ' + pid.LATCH
                  + b'step 12.255 (0x12340cff), footprint 0xeeee1234, '
                    b'event 0x01234567, EMI_SLB_CON 0x42574257\n'
                    b' DEVICE=private\n')
        self.assertEqual(pid.probe_step([sample]), b'0cff')
        plain = sample.replace(b'mtk-lpm ', b'')
        self.assertEqual(pid.probe_step([plain]), b'0cff')
        zero = sample.replace(b'12.255', b'0.0').replace(b'0cff', b'0000')
        self.assertEqual(pid.probe_step([zero]), b'0000')
        for records in ([], [sample, sample], [sample[1:]],
                        [sample.replace(b'6,151', b'14,151')],
                        [sample.replace(b'6,151', b'6,x')],
                        [sample.replace(b',-;', b',c;')],
                        [sample.replace(b'12.255', b'12.254')],
                        [sample.replace(b'0cff', b'0ef0')],
                        [sample.replace(b'42574257', b'private')],
                        [sample.replace(pid.LATCH, b'suspend wake up')]):
            self.assertEqual(pid.probe_step(records), b'????')

    def test_latch_lost_record_and_open_failure(self):
        with (patch.object(pid.os, 'open', return_value=7) as op,
              patch.object(pid.os, 'close') as close,
              patch.object(pid.os, 'read', side_effect=BrokenPipeError)):
            self.assertEqual(pid.previous_step(), b'????')
            close.assert_called_once_with(7)
            self.assertEqual(op.call_args.args[1] & os.O_ACCMODE, os.O_RDONLY)
            op.side_effect = PermissionError
            self.assertEqual(pid.previous_step(), b'????')

    def test_probe_exchange_never_arms_sleep(self):
        from concurrent.futures import ThreadPoolExecutor
        for step, result in ((b'0cff', (12, 255)), (b'????', None)):
            a, b = socket.socketpair()
            with a, b, ThreadPoolExecutor(1) as pool:
                calls = []
                checks = {s: lambda key=s: calls.append(key)
                          for s in link.STAGES}
                future = pool.submit(link.platform_device, a.fileno(),
                                     self.token, checks, self.fail,
                                     passive=True, latch=lambda: step)
                self.assertEqual(link.latch_host(b.fileno(), self.token),
                                 result)
                self.assertIs(future.result(timeout=2), False)
                self.assertEqual(calls, [b'APU', b'HEALTH'])

    def test_latch_exit_cannot_fall_through_to_rtc(self):
        from contextlib import nullcontext
        with (patch.object(pid, 'wait_usb'), patch.object(pid, 'step'),
              patch.object(pid, 'acm_port', return_value=nullcontext(5)),
              patch.object(Path, 'read_bytes', return_value=self.token),
              patch.object(Path, 'read_text', return_value='a' * 64),
              patch.object(Path, 'is_file', lambda p: p.name == 'passive-only'),
              patch.object(link, 'platform_device', return_value=False) as call,
              patch.object(pid, 'diskless'), patch.object(pid, 'kernel_health'),
              patch.object(pid, 'bootloader') as boot,
              patch.object(pid, 'battery') as unplug,
              patch.object(pid, 'active_trial') as active):
            pid.run()
            self.assertIs(call.call_args.kwargs['latch'], pid.previous_step)
            boot.assert_called_once_with()
            unplug.assert_not_called()
            active.assert_not_called()

    def test_latch_is_bounded_and_passive_only(self):
        for passive, step, action in ((True, b'private', b'BACK!\n'),
                                      (True, b'0000', b'RTC20\n'),
                                      (True, b'0000', b'START\n'),
                                      (False, b'0000', b'BACK!\n')):
            a, b = socket.socketpair()
            with a, b:
                b.sendall(b'LATCH\nPROBE ' + self.token + b'\n' + action)
                b.shutdown(socket.SHUT_WR)
                with self.assertRaises(ValueError):
                    link.platform_device(
                        a.fileno(), self.token, dict.fromkeys(link.STAGES,
                                                             lambda: None),
                        self.fail, passive=passive, latch=lambda: step)
                a.shutdown(socket.SHUT_WR)
                reply = b.recv(1024)
                self.assertNotIn(b'private', reply)
                self.assertNotIn(b'UNPLUG', reply)

    def test_history_is_only_bits(self):
        sample = (b'TINUX_MD USB_WAIT\nTINUX_MD SLEEP_20s\n'
                  b'PM: suspend entry (s2idle)\nprivate text here')
        self.assertEqual(pid.stage_flags(sample), b'10000100100')
        with patch.object(pid, 'mount', side_effect=OSError):
            self.assertEqual(pid.previous_console(), b'?' * 11)

    def test_protocol(self):
        from concurrent.futures import ThreadPoolExecutor
        a, b = socket.socketpair()
        with a, b, ThreadPoolExecutor(1) as pool:
            called, history = [], []
            checks = {s: lambda key=s: called.append(key) for s in link.STAGES}
            future = pool.submit(link.platform_device, a.fileno(), self.token,
                                 checks, lambda: b'?' * 11)
            link.platform_host(b.fileno(), self.token, history.append)
            self.assertIsNone(future.result(timeout=2))
        self.assertEqual(called, list(link.STAGES))
        self.assertEqual(history, [b'?' * 11])

    def test_no_shipment_or_unfiltered_history(self):
        for first, history in ((b'MDCHK\n', b'?' * 11),
                               (b'PMCHK\n', b'?' * 11),
                               (b'PMCHK\n', b'private')):
            a, b = socket.socketpair()
            with a, b:
                b.sendall(first + b'PLATFORM ' + self.token + b'\nSTART\n')
                b.shutdown(socket.SHUT_WR)
                with self.assertRaises(ValueError):
                    link.platform_device(a.fileno(), self.token,
                                         dict.fromkeys(link.STAGES, lambda: None),
                                         lambda: history)
                a.shutdown(socket.SHUT_WR)
                self.assertNotIn(b'private', b.recv(1024))

    def test_platform_route_without_helpers(self):
        with (patch.object(pid, 'step'), patch.object(pid, 'diskless'),
              patch.object(pid, 'kernel_health'), patch.object(pid, 'battery'),
              patch.object(pid, 'usb', return_value='platform'),
              patch.object(pid, 'only', return_value='none'),
              patch.object(pid.time, 'sleep'),
              patch.object(pid, 'platform_trial', return_value='sample'),
              patch.object(pid, 'finish') as finish,
              patch.object(pid, 'active_trial') as active):
            pid.run()
            active.assert_not_called()
            finish.assert_called_once_with('sample', detached=True,
                                           auto_back=True)

    def test_platform_reset_even_on_failure(self):
        from contextlib import nullcontext
        import titan2_md_result as output
        for fail in (True, False):
            test = pid.PM / 'pm_test'
            table = {test: '[none] platform', pid.APU: pid.IDLE,
                     pid.PM / 'wakeup_count': '11',
                     pid.md.STATS / 'success': '1',
                     pid.md.STATS / 'fail': '0', pid.RTC / 'wakealarm': ''}
            writes = []

            def write(path, value):
                writes.append((path, value))
                if path == test:
                    table[test] = '[' + value + ']'
                if path == pid.PM / 'state' and fail:
                    raise OSError(16, 'busy')

            with (patch.object(pid, 'diskless'), patch.object(pid, 'battery'),
                  patch.object(pid, 'check_owner'), patch.object(pid, 'unused'),
                  patch.object(pid, 'step'), patch.object(pid, 'parameters'),
                  patch.object(pid, 'kernel_health'),
                  patch.object(pid, 'write', write),
                  patch.object(pid, 'read', table.__getitem__),
                  patch.object(pid.md, 'cpu_sample', return_value={}),
                  patch.object(output, 'watch_pll', return_value=nullcontext())):
                if fail:
                    with self.assertRaises(OSError):
                        pid.platform_trial()
                else:
                    result = pid.platform_trial()
                    output.validate(result)
                    self.assertEqual(result, 'TINUX_PLATFORM_OK no_cpu_sleep')
            self.assertEqual(writes, [(test, 'platform'),
                                      (pid.PM / 'wakeup_count', '11'),
                                      (pid.PM / 'state', 'freeze'),
                                      (test, 'none')])

    def test_no_active_success_in_platform_result(self):
        import titan2_md_result as output
        output.validate('TINUX_REJECT PM_TEST line 77 errno 16\n'
                        'TINUX_PLL univpll=univpll_d4 mmpll=off')
        for text in ('TINUX_PLATFORM_OK', 'TINUX_PLATFORM_OK no_cpu_sleep\n',
                     'TINUX_PLATFORM_OK no_cpu_sleep\nTINUX_RAM_OK ready'):
            with self.assertRaises(ValueError):
                output.validate(text)

    def test_distinct_passive_endpoint(self):
        from concurrent.futures import ThreadPoolExecutor
        a, b = socket.socketpair()
        with a, b, ThreadPoolExecutor(1) as pool:
            history = []
            checks = dict.fromkeys(link.STAGES, lambda: None)
            future = pool.submit(link.platform_device, a.fileno(), self.token,
                                 checks, lambda: b'0' * 11, passive=True)
            link.platform_host(b.fileno(), self.token, history.append,
                               passive=True)
            self.assertIsNone(future.result(timeout=2))
            self.assertEqual(history, [b'0' * 11])
        for action in (b'MDCHK\n', b'PMCHK\n',
                       b'LKRTC\nLK-OWNED ' + self.token + b'\nSTART\n'):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(action)
                b.shutdown(socket.SHUT_WR)
                link.platform_device(a.fileno(), self.token, checks,
                                     lambda: b'0' * 11, passive=True)

    def test_passive_does_not_start_modem(self):
        from test_ready import ENTRY, WAKE, FSM
        import titan2_md_result as out
        initial = FSM.replace('terminal on exception: yes',
                              'power off on exception: no')
        with (patch.object(pid, 'step'), patch.object(pid, 'diskless'),
              patch.object(pid, 'kernel_health'), patch.object(pid, 'battery'),
              patch.object(pid, 'parameters'), patch.object(pid, 'unused'),
              patch.object(pid, 'read', return_value=pid.IDLE),
              patch.object(pid.Trial, 'fsm', return_value=initial),
              patch.object(pid.md, 'cpu_sample') as counters,
              patch.object(pid, 'timed_freeze', return_value=(ENTRY, WAKE, 9)),
              patch.object(pid, 'write') as write):
            first = {(1, 1): (0, 0)}
            counters.side_effect = [first, first, first, {(1, 1): (1, 0)}]
            with self.assertRaises(ValueError):
                pid.passive_trial()
            text = pid.passive_trial()
            write.assert_not_called()
        out.validate(text)
        self.assertIn('md_sleep_ms unavailable', text)
        self.assertTrue(text.endswith('TINUX_RAM_OK passive'))
        for bad in [text.replace('passive', 'ready'),
                    text.replace('lk-owned', 'ready'),
                    text.replace('unavailable', '0')]:
            with self.assertRaises(ValueError):
                out.validate(bad)

    def test_no_real_freeze_with_test_selected(self):
        with (patch.object(pid, 'read', return_value='none [platform]'),
              patch.object(pid, 'write') as write):
            with self.assertRaises(ValueError):
                pid.timed_freeze()
            write.assert_not_called()

    def test_idle_control_restores_on_failure(self):
        knob = pid.md.PARAMS / 'suspend_src_all'
        values = {knob: 'Y'}
        writes = []

        def write(path, value):
            writes.append((path, value))
            values[path] = {'0': 'N', '1': 'Y'}[value]

        with (patch.object(pid, 'read', values.__getitem__),
              patch.object(pid, 'write', write)):
            with self.assertRaises(OSError), pid.cpu_profile(True):
                self.assertEqual(values[knob], 'N')
                raise OSError('failed freeze')
            self.assertEqual(writes, [(knob, '0'), (knob, '1')])
            self.assertEqual(values[knob], 'Y')
            values[knob] = 'N'
            with self.assertRaises(ValueError), pid.cpu_profile(True):
                self.fail('should reject unexpected setting')
            self.assertEqual(len(writes), 2)

    def test_ready_idle_needs_real_cpu_entry_and_restores(self):
        from test_ready import ENTRY, WAKE
        knob = pid.md.PARAMS / 'suspend_src_all'
        values = {knob: 'Y'}
        wake = WAKE.replace('bl31_path suspend', 'bl31_path idle')

        def freeze():
            self.assertEqual(values[knob], 'N')
            return ENTRY, wake, 9

        def write(path, value):
            self.assertEqual(path, knob)
            values[path] = {'0': 'N', '1': 'Y'}[value]

        first = {(2, 5): (0, 0)}
        with (patch.object(pid, 'write', write),
              patch.object(pid, 'read', values.__getitem__),
              patch.object(pid, 'timed_freeze', side_effect=freeze),
              patch.object(pid, 'kernel_health'),
              patch.object(pid.md, 'cpu_sample') as sample):
            sample.side_effect = [first, first, first, {(2, 5): (1, 1)}]
            with self.assertRaises(ValueError):
                pid.measured_freeze(True)
            self.assertEqual(values[knob], 'Y')
            records = pid.measured_freeze(True)
            self.assertEqual(values[knob], 'Y')
            self.assertEqual(pid.hook_detail(*records[:2]),
                             'hook_only bl31_path idle ufs_26m 00 00')

    def test_ready_idle_is_a_distinct_measurement(self):
        from test_ready import fixture, ENTRY, WAKE
        from unittest.mock import Mock
        import titan2_md_result as output
        wake = WAKE.replace('bl31_path suspend', 'bl31_path idle')
        board = fixture()
        board.suspend_once.return_value = ENTRY, wake, 9
        result = pid.ready.trial(board, Mock(), ready_idle=True)
        board.start_guarded.assert_called_once_with()
        board.suspend_once.assert_called_once_with()
        text = pid.summary(result, detail=pid.hook_detail(ENTRY, wake))
        output.validate(text)
        self.assertTrue(text.endswith('TINUX_RAM_OK ready_idle'))
        for invalid in (text.split('\n', 1)[1], text.removesuffix('_idle'),
                        text.replace('path idle', 'path suspend'),
                        text.replace('00 00', '00 11')):
            with self.assertRaises(ValueError):
                output.validate(invalid)
        board = fixture()
        board.suspend_once.return_value = ENTRY, wake, 9
        with self.assertRaises(ValueError):
            pid.ready.trial(board, Mock())
        with self.assertRaises(ValueError):
            pid.ready.trial(fixture(), Mock(), ready_idle=True)
        board = fixture()
        with self.assertRaises(ValueError):
            pid.ready.trial(board, Mock(), ready_idle=1)
        board.start_guarded.assert_not_called()

    def test_control_path_and_ufs(self):
        from test_ready import ENTRY, WAKE, FSM, ACTIVE
        from test_md_sleep import snapshot
        import titan2_md_result as out
        idle = WAKE.replace('bl31_path suspend', 'bl31_path idle')
        before = pid.md.parse(FSM)
        active = pid.md.parse(ACTIVE)
        with self.assertRaises(ValueError):
            pid.ready.interval(before, before, ENTRY, idle, 9)
        with self.assertRaises(ValueError):
            pid.ready.interval(active, active, ENTRY, idle, 9, path='idle')
        result = pid.ready.interval(before, before, ENTRY, idle, 9, path='idle')
        text = ('hook_only bl31_path idle ufs_26m 00 01\n'
                + pid.summary(result, passive=True))
        out.validate(text)
        for bad in (text.replace('00 01', '11 00'),
                    text.replace('idle', 'unknown')):
            with self.assertRaises(ValueError):
                out.validate(bad)
        self.assertEqual(pid.ufs_clock(ENTRY), '00')
        req = snapshot(0, 0, 'ufs(26m)', 'none', extra=[(12, 1, 1)])
        self.assertEqual(pid.ufs_clock(req), '10')
        with self.assertRaises(ValueError):
            pid.ufs_clock(req.replace('ufs(26m)', 'none'))


class PowerAuditTest(unittest.TestCase):
    token = b'3' * 32
    row = b'001 fU______________ 0 paaaaaaaa.'

    def test_probe_image_cannot_reach_normal_transfer(self):
        from contextlib import nullcontext
        with (patch.object(pid, 'acm_port', return_value=nullcontext(3)),
              patch.object(pid, 'wait_usb'), patch.object(pid, 'step'),
              patch.object(Path, 'read_bytes', return_value=self.token),
              patch.object(Path, 'read_text', return_value='a' * 64),
              patch.object(Path, 'is_file', return_value=True),
              patch.object(link, 'audit_device', return_value=False) as audit,
              patch.object(link, 'device') as normal,
              patch.object(pid, 'receive') as receive):
            self.assertIs(pid.usb(), False)
            audit.assert_called_once_with(3, self.token, pid.wait_apu,
                                          pid.probe_snapshot)
            audit.return_value = True
            with self.assertRaises(ValueError):
                pid.usb()
            normal.assert_not_called()
            receive.assert_not_called()

    def test_check_only_cable(self):
        from concurrent.futures import ThreadPoolExecutor

        for row in (self.row, b'48e fU______________ 0 paaaaaaaa.', b'000 fUD_____________ 1 .aaaaaaaa.',
                    b'000 0_______________ 1 .aaaaaaaa.',
                    b'001 ?_______________ ? ??????????',
                    b'001 xUfUfUfUfUfUfUf! 0 ..p......p'):
            left, right = socket.socketpair()
            with left, right, ThreadPoolExecutor(1) as workers:
                calls = []
                peer = workers.submit(link.audit_device, left.fileno(),
                                      self.token, lambda: calls.append('apu'),
                                      lambda: row)
                result = link.audit_host(right.fileno(), self.token)
                self.assertIs(peer.result(1), False)
                self.assertEqual(result, link.validate_audit(row))
                self.assertEqual(calls, ['apu'])

    def test_bad_diagnostics_never_accept_data_or_start(self):
        for row in (self.row[:-1], self.row + b'0',
                    self.row.replace(b'fU', b'_U'),
                    self.row.replace(b'001', b'00f'),
                    self.row.replace(b'fU', b'U0'),
                    self.row.replace(b'fU', b'f!'),
                    self.row.replace(b' 0 ', b' 2 '),
                    self.row.replace(b'pa', b'p\n')):
            with self.assertRaises(ValueError):
                link.validate_audit(row)
        for request in (b'MDCHK\n', b'MDRAM\n', b'PDCHK\nPROBE ' +
                        self.token + b'\nSTART\n'):
            left, right = socket.socketpair()
            with left, right:
                right.sendall(request)
                with self.assertRaises(ValueError):
                    link.audit_device(left.fileno(), self.token,
                                      lambda: None, lambda: self.row)
                left.shutdown(socket.SHUT_WR)
                self.assertNotIn(b'BACK\n', right.recv(256))

    def test_provider_and_neighbors(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            provider = root / 'bus/platform/devices/scpsys'
            node = root / 'firmware/devicetree/base/soc@0/syscon@1c001000'
            provider.mkdir(parents=True)
            (node / 'power-controller').mkdir(parents=True)
            (provider / 'of_node').symlink_to(node / 'power-controller')
            (provider / 'state_synced').write_text('0')
            trace = root / 'module/mtk_pm_domains/parameters/tinux_mm_probe'
            trace.parent.mkdir(parents=True)
            trace.write_text('fU\n')
            for slot, name in enumerate(link.CONSUMERS):
                item = provider / f'consumer:{slot}'
                (item / 'consumer').mkdir(parents=True)
                (node.parent / name).mkdir()
                (item / 'consumer/of_node').symlink_to(node.parent / name)
                state = 'active' if slot else 'available'
                (item / 'status').write_text(state)
            with (patch.object(pid, 'SYS', root),
                  patch.object(pid, 'kernel_health'),
                  patch.object(pid, 'leaf_states', return_value='001')):
                self.assertEqual(pid.probe_snapshot(), self.row)
                trace.write_text('private\n')
                (provider / 'consumer:9').mkdir()
                self.assertEqual(pid.probe_snapshot(),
                                 b'001 ?_______________ 0 paaaaaaaa?')
                (provider / 'of_node').unlink()
                self.assertEqual(pid.probe_snapshot(),
                                 b'001 ?_______________ ? ??????????')
