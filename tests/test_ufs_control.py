"""Regression checks for the read-only UFS comparisons."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from boot_ram import newc  # noqa: E402
from test_ready import ACTIVE, ENTRY, FSM, WAKE  # noqa: E402
from test_ufs import fragments  # noqa: E402
import test_md_sleep as fixtures  # noqa: E402
import titan2_md_link as link  # noqa: E402
import titan2_md_menu as menu  # noqa: E402
import titan2_md_result as output  # noqa: E402
from titan2_gpu import installed_menu  # noqa: E402
import titan2_ufs_control as trial  # noqa: E402
from titan2_ufs_initrd import profiles  # noqa: E402

IDLE = WAKE.replace('bl31_path suspend', 'bl31_path idle')
PASSIVE = FSM.replace('terminal on exception: yes', 'power off on exception: no')
TOKEN = b'a' * 32
ANSWER = 'md sleep: last answer 0x0 0x0 0x0 0x0, last stop waited 0 ms\n'
SAMPLE = ACTIVE.replace('terminal on exception: yes',
                        'power off on exception: no') + ANSWER


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.gpt = ''.join(
            f'{lba} {len(piece) // 4096} {sha256(piece).hexdigest()}\n'
            for lba, piece in fragments().values())

    def test_exact_ranges(self):
        self.assertEqual(len(trial.ranges(self.gpt, 4096)), 5)
        start, rest = self.gpt.split('\n', 1)
        for bad in (rest, self.gpt + start, self.gpt.replace('0 1 ', '8 1 '),
                    self.gpt.replace('2 3 ', '2 4 '), start + 'x\n' + rest):
            with self.assertRaises(ValueError):
                trial.ranges(bad, 4096)
        for capacity in (0, 4097, 8192):
            with self.assertRaises(ValueError):
                trial.ranges(self.gpt, capacity)

    def test_only_two_profiles(self):
        layout = b'board 4096\n' + b'8 16\n' * 77
        first = newc({'tinux-layout': layout, 'other': b'unrelated'})
        second = newc({'tinux-gpt': self.gpt.encode()})
        self.assertEqual(profiles(first + second), (layout, self.gpt.encode()))
        for bad in (first, second, first + second * 2,
                    first.replace(b'board', b'other') + second):
            with self.assertRaises(ValueError):
                profiles(bad)

    def test_missing_refclk_ack(self):
        for bad in (b'missing ack of refclk req', b'I/O error, dev sdc'):
            with (patch.object(output, 'read_new', return_value=[b'3,1;' + bad]),
                  self.assertRaises(ValueError)):
                trial.check_log(7)

    def test_power_transitions(self):
        with (patch.object(trial.time, 'sleep'),
              patch.object(trial, 'read') as state):
            state.side_effect = ['auto', 'active', 'suspending', 'suspended']
            trial.suspended()
            for seq in (['on'], ['auto', 'error'], ['auto'] + ['active'] * 100):
                state.side_effect = seq
                with self.assertRaises(ValueError):
                    trial.suspended()
            state.side_effect = ['suspended']
            with self.assertRaises(ValueError):
                trial.active()

    def test_large_offset_and_short_read(self):
        last = (1 << 27) - 1
        rows = trial.ranges(self.gpt.replace('504 3 ', f'{last - 7} 3 ')
                            .replace('511 1 ', f'{last} 1 '), (last + 1) * 8)
        offsets = []
        data = {k: v for k, v in fragments().values()}

        def read(fd, vec, offset):
            page, = vec
            self.assertEqual(fd, 55)
            offsets.append(offset)
            key = {last: 511, last - 7: 504}.get(offset // 4096, offset // 4096)
            page[:] = data[key]
            return len(page)

        with (patch.object(os, 'open', return_value=55) as opened,
              patch.object(os, 'close') as closed,
              patch.object(os, 'O_DIRECT', 0x4000, create=True),
              patch.object(os, 'preadv', side_effect=read, create=True) as io):
            trial.direct('device', rows, lambda: None)
            self.assertIn(last * 4096, offsets)
            opened.assert_called_once_with('device', os.O_RDONLY | os.O_DIRECT
                                           | os.O_NOFOLLOW)
            io.side_effect = None
            io.return_value = 0
            with self.assertRaises(ValueError):
                trial.direct('device', rows, self.fail)
            self.assertEqual(closed.call_count, 2)

    def test_gate_before_and_after(self):
        lab = trial.lab
        with (patch.object(trial, 'step'), patch.object(trial, 'check_log'),
              patch.object(trial, 'read', return_value='suspended'),
              patch.object(trial, 'suspended'), patch.object(lab, 'battery'),
              patch.object(lab, 'parameters'), patch.object(lab, 'unused'),
              patch.object(lab.Trial, 'fsm', return_value=PASSIVE),
              patch.object(lab, 'measured_freeze') as freeze,
              patch.object(trial, 'readback') as proof,
              patch.object(lab, 'active_trial') as active):
            proof.side_effect = ValueError
            with self.assertRaises(ValueError):
                trial.trial(None, {}, 0)
            freeze.assert_not_called()
            proof.reset_mock()
            proof.side_effect = None
            freeze.side_effect = OSError(16, 'refused')
            with self.assertRaises(OSError):
                trial.trial(None, {}, 0)
            self.assertEqual(proof.call_count, 2)
            freeze.assert_called_once_with(True)
            freeze.side_effect = None
            freeze.return_value = ENTRY, IDLE, 9
            proof.side_effect = [None, ValueError]
            with self.assertRaises(ValueError):
                trial.trial(None, {}, 0)
            proof.side_effect = None
            text = trial.trial(None, {}, 0)
            active.assert_not_called()
            freeze.return_value = ENTRY, WAKE, 9
            with self.assertRaises(ValueError):
                trial.trial(None, {}, 0)
        output.validate(text)
        self.assertTrue(text.endswith('TINUX_RAM_OK ufs_idle'))
        for old, new in [('80', '79'), ('5/5', '4/5'), ('idle', 'suspend'),
                         ('lk-owned', 'ready'), ('00 00', '11 00'),
                         ('ufs_idle', 'passive')]:
            with self.assertRaises(ValueError):
                output.validate(text.replace(old, new))

    def test_no_modem_command(self):
        checks = dict.fromkeys(link.STAGES, self.fail)
        for action in (b'LKRTC\n', b'PMCHK\n', b'START\n', b'LATCH\n'):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(action)
                link.ufs_device(a.fileno(), TOKEN, checks, self.fail)

    def test_profile_handshake(self):
        checks = []
        tasks = {key: lambda k=key: checks.append(k) for key in link.STAGES}
        a, b = socket.socketpair()
        history = []
        with ThreadPoolExecutor(1) as worker, a, b:
            future = worker.submit(link.ufs_device, a.fileno(), TOKEN, tasks,
                                   lambda: b'?' * 11)
            link.ufs_host(b.fileno(), TOKEN, history.append)
            self.assertIsNone(future.result(timeout=3))
        self.assertEqual(checks, list(link.STAGES))
        self.assertEqual(history, [b'?' * 11])

    def test_only_matching_profile_can_request_suspend(self):
        arg = 'tinux.ufs_suspend=1'
        self.assertEqual(trial.profile(b'suspend', 'noresume ' + arg),
                         b'suspend')
        self.assertEqual(trial.profile(b'idle', 'noresume'), b'idle')
        for mode, cmd in ((b'idle', arg), (b'', ''), (b'other', arg),
                          (b'suspend', ''), (b'suspend', arg + ' ' + arg),
                          (b'suspend', 'tinux.ufs_suspend=0')):
            with self.assertRaises(ValueError):
                trial.profile(mode, cmd)
        base = installed_menu()
        menu_bytes = menu.config(base, ufs_suspend=True)
        self.assertEqual(menu_bytes.count(b'RAM UFS suspend\n'), 1)
        self.assertEqual(menu_bytes.count(arg.encode()), 1)
        self.assertNotIn(b'RAM MD ready', menu_bytes)
        with self.assertRaises(ValueError):
            menu.config(base, ufs_suspend=True, ufs_idle=True)
        with self.assertRaises(ValueError):
            menu.config(base, ufs_suspend=1)

    def test_default_suspend_source_and_actual_path(self):
        lab = trial.lab
        knob = lab.md.PARAMS / 'suspend_src_all'

        def state(key):
            return {knob: 'Y', trial.STATUS: 'suspended'}[key]

        with (patch.object(trial, 'step'), patch.object(trial, 'check_log'),
              patch.object(trial, 'suspended'), patch.object(lab, 'battery'),
              patch.object(lab, 'parameters'), patch.object(lab, 'unused'),
              patch.object(lab.Trial, 'fsm', return_value=PASSIVE),
              patch.object(lab, 'measured_freeze') as freeze,
              patch.object(trial, 'read', return_value='suspended') as read,
              patch.object(trial, 'readback') as proof,
              patch.object(lab, 'write') as write):
            with self.assertRaises(ValueError):
                trial.trial(None, {}, 0, suspend=True)
            freeze.assert_not_called()
            read.side_effect = state
            freeze.return_value = ENTRY, WAKE, 9
            proof.reset_mock()
            text = trial.trial(None, {}, 0, suspend=True)
            self.assertEqual(proof.call_count, 2)
            freeze.assert_called_once_with(False)
            freeze.return_value = ENTRY, IDLE, 9
            with self.assertRaises(ValueError):
                trial.trial(None, {}, 0, suspend=True)
            freeze.side_effect = OSError(16, 'busy')
            proof.reset_mock()
            with self.assertRaises(OSError):
                trial.trial(None, {}, 0, suspend=True)
            self.assertEqual(proof.call_count, 2)
            write.assert_not_called()
        output.validate(text)
        self.assertTrue(output.UFS_SUSPEND.fullmatch(text))
        for old, new in [('5/5', '0/5'), ('path suspend', 'path idle'),
                         ('ufs_suspend', 'ufs_idle'), ('lk-owned', 'ready'),
                         ('00 00', '00 11')]:
            with self.assertRaises(ValueError):
                output.validate(text.replace(old, new))

    def test_serial_profile_is_explicit(self):
        arg = 'tinux.ufs_serial=1'
        base = installed_menu()
        entry = menu.config(base, ufs_serial=True)
        self.assertIn(b'MENU LABEL RAM UFS serial\n', entry)
        self.assertEqual(entry.count(arg.encode()), 1)
        self.assertEqual(trial.profile(b'serial', arg), b'serial')
        for bad in ('', arg + ' ' + arg, arg + ' tinux.ufs_suspend=1'):
            with self.assertRaises(ValueError):
                trial.profile(b'serial', bad)
        with self.assertRaises(ValueError):
            menu.config(base, ufs_serial=True, ufs_platform=True)
        with self.assertRaises(ValueError):
            link.ufs_greeting(True, serial=True)
        with self.assertRaises(ValueError):
            trial.trial(None, {}, 0, serial=True, suspend=True)
        for message in (b'UFSPL\n', b'UFSID\n', b'UFSSP\n'):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(message)
                b.shutdown(socket.SHUT_WR)
                link.ufs_device(a.fileno(), TOKEN, {}, self.fail, serial=True)

    def test_wired_only_profile(self):
        entry = menu.config(installed_menu(), ufs_handoff=True)
        self.assertIn(b'MENU LABEL RAM UFS handoff\n', entry)
        arg = 'tinux.ufs_handoff=1'
        self.assertIn(arg.encode(), entry)
        self.assertEqual(trial.profile(b'handoff', arg), b'handoff')
        for mode in ('idle', 'platform', 'suspend', 'serial'):
            with self.assertRaises(ValueError):
                menu.config(installed_menu(), ufs_handoff=True,
                            **{'ufs_' + mode: True})
            with self.assertRaises(ValueError):
                trial.profile(mode.encode(), arg)
            with self.assertRaises(ValueError):
                trial.profile(b'handoff', arg + ' tinux.ufs_' + mode + '=1')

    def test_wired_handoff(self):
        for row in (b'221 1f223 11111111 100 00 0001',
                    b'??? ????? ???????? 3?0 ?? ????'):
            ran = []
            tasks = {k: lambda k=k: ran.append(k) for k in link.STAGES}
            a, b = socket.socketpair()
            with a, b, ThreadPoolExecutor(max_workers=1) as worker:
                future = worker.submit(link.handoff_device, a.fileno(), TOKEN,
                                       tasks, lambda: row)
                self.assertEqual(link.handoff_host(b.fileno(), TOKEN), row)
                self.assertIs(future.result(), False)
            self.assertEqual(tuple(ran), link.STAGES)

    def test_wired_handoff_rejects_other_protocols(self):
        tasks = dict.fromkeys(link.STAGES, self.fail)
        for message in (b'UFSSR\n', b'UFSSP\n', b'UFSPL\n', b'UFSID\n',
                        b'MDCHK\n', b'UFSHP\nRTC20\n', b'UFSHP\nSTART\n',
                        b'UFSHP\nSNAPSHOT ' + b'f' * 32 + b'\n'):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(message)
                b.shutdown(socket.SHUT_WR)
                link.handoff_device(a.fileno(), TOKEN, tasks, self.fail)

    def test_handoff_schema(self):
        row = b'221 1f223 11111111 100 00 0001'
        self.assertEqual(len(row), link.HANDOFF_SIZE)
        for old, new in [(b'221', b'229'), (b'1f223', b'1f226'),
                         (b'11111111', b'1111111'), (b'100', b'z00'),
                         (b'0001', b'00??'), (b'0001', b'0001\n')]:
            self.assertFalse(link.HANDOFF.fullmatch(row.replace(old, new)))

    def test_cpu_probe_records(self):
        cpu = (b'6,1,111,-;mtk-lpm 1c001000.syscon:low-power-manager: '
               b'probe, CPU_PM_CTRL: buck mode 2, ARMPLL mode 2, CM notified 1')
        box = (b'6,2,222,-;mtk-mcupm c540000.mcupm: probe, mailbox 3 '
               b'(TF-A CPU power management): ap_ready 1, pwr_ctrl_en 0xf '
               b'(mcusys buck armpll cm), l3_cache_mode 0, buck_mode 2 (off), '
               b'armpll_mode 2 (off), task_sta 3 (waiting), wakeup_cpu? 0\n'
               b' DEVICE=ignored')
        self.assertEqual(trial.cpu_probes([cpu, box]), b'221 1f223')
        self.assertEqual(trial.cpu_probes([box, cpu, cpu]), b'??? 1f223')
        self.assertEqual(trial.cpu_probes([cpu, box, box]), b'221 ?????')
        for bad in (cpu.replace(b'probe', b'suspend entry'),
                    cpu.replace(b'6,1', b'14,1'), cpu + b' extra',
                    box.replace(b'probe', b'resume'), b''):
            self.assertEqual(trial.cpu_probes([bad]), b'??? ?????')

    def test_handoff_limits(self):
        md = trial.md
        with (patch.object(md, 'differences', return_value=['validate']),
              patch.object(trial.os, 'open') as opener,
              self.assertRaises(ValueError)):
            trial.handoff_snapshot()
        opener.assert_not_called()
        with (patch.object(trial, 'read', return_value='invalid')):
            self.assertEqual(trial.status_bit(None, 'Y', 'N'), '?')
        with patch.object(trial, 'read', side_effect=FileNotFoundError):
            self.assertEqual(trial.status_bit(None, 'Y', 'N'), '?')

    def test_gpu_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gpu = root / 'bus/platform/devices/13000000.gpu'
            domain = root / 'kernel/debug/pm_genpd/13c3fd1c.power-controller'
            driver = root / 'panthor'
            driver.mkdir()
            (gpu / 'power').mkdir(parents=True)
            domain.mkdir(parents=True)
            (gpu / 'driver').symlink_to(driver)
            status = gpu / 'power/runtime_status'
            status.write_text('suspended\n')
            (domain / 'current_state').write_text('off-0\n')
            (domain / 'devices').write_text(gpu.name + '\n')
            (domain / 'sub_domains').write_text('')
            with patch.object(trial.lab, 'SYS', root):
                self.assertEqual(trial.lab.gpu_status(), b'1111')
                status.write_text('active\n')
                self.assertEqual(trial.lab.gpu_status(), b'1011')
                (domain / 'current_state').write_text('on\n')
                self.assertEqual(trial.lab.gpu_status(), b'1010')
                (domain / 'devices').write_text('unknown\n')
                self.assertEqual(trial.lab.gpu_status(), b'1000')
                (gpu / 'driver').unlink()
                self.assertEqual(trial.lab.gpu_status(), b'0000')
                status.unlink()
                self.assertEqual(trial.lab.gpu_status(), b'0???')

    def test_timing_selection(self):
        lab = trial.lab
        with self.assertRaises(ValueError):
            menu.config(installed_menu(), timing=True)
        with self.assertRaises(ValueError):
            menu.config(installed_menu(), ready_gpu=True, timing=True,
                        ufs_gpu=True)
        entry = menu.config(installed_menu(), ready_gpu=True, timing=True)
        self.assertIn(b'RAM MD timing\n', entry)
        self.assertIn(b'tinux.md_gpu=1 tinux.md_timing=1\n', entry)
        with self.assertRaises(ValueError):
            lab.Trial(timing=True)
        with (patch.object(lab, 'read', return_value='tinux.md_timing=1') as cmd,
              patch.object(lab, 'gpu_profile', return_value=True) as gpu,
              patch.object(Path, 'is_file', return_value=True) as marker):
            self.assertTrue(lab.timing_profile())
            gpu.return_value = False
            with self.assertRaises(ValueError):
                lab.timing_profile()
            gpu.return_value = True
            marker.return_value = False
            with self.assertRaises(ValueError):
                lab.timing_profile()
            cmd.return_value = ''
            self.assertFalse(lab.timing_profile())
            marker.return_value = True
            with self.assertRaises(ValueError):
                lab.timing_profile()

    def test_tfa_answer(self):
        parse = trial.lab.sleep_answer
        self.assertEqual(parse(SAMPLE), '0')
        self.assertEqual(parse(SAMPLE.replace('0x0 0x0', '0 0x1', 1)), '1')
        for text in (ACTIVE, SAMPLE + ANSWER, 'busy: held\n' + SAMPLE,
                     SAMPLE.replace('0x0 0x0', '0x1 0x1', 1),
                     SAMPLE.replace('0x0 0x0', '0 0x2', 1),
                     SAMPLE.replace('0 ms', '1 ms'),
                     SAMPLE.replace('ready', 'stopped'),
                     SAMPLE.replace('released', 'held'),
                     SAMPLE.replace('0 suspends', '1 suspends')):
            with self.assertRaises(ValueError):
                parse(text)

    def test_timing_schedule(self):
        lab = trial.lab
        t = lab.Trial(ready_gpu=True, timing=True)
        t.attempted = True
        now = [100.0]
        observed = []

        def write(path, value):
            self.assertEqual((path, value), (lab.md.FSM, 'sleep'))
            observed.append(now[0])

        def advance(seconds):
            now[0] += seconds

        with (patch.object(lab.time, 'monotonic', side_effect=lambda: now[0]),
              patch.object(lab.time, 'sleep', side_effect=advance),
              patch.object(lab, 'write', side_effect=write),
              patch.object(lab, 'timing_profile', return_value=True),
              patch.object(lab, 'gpu_profile', return_value=True),
              patch.object(lab, 'gpu_status', return_value=b'1111'),
              patch.object(lab, 'kernel_health'),
              patch.object(lab, 'step'),
              patch.object(lab, 'ufs_clock', return_value='10'),
              patch.object(lab, 'serial_suspend',
                           return_value=(ENTRY, WAKE, 1, 7)) as freeze,
              patch.object(t, 'check_ready') as check,
              patch.object(t, 'fsm', side_effect=[
                  SAMPLE, SAMPLE.replace('0x0 0x0', '0 0x1', 1), SAMPLE])):
            self.assertEqual(t.suspend_once(), (ENTRY, WAKE, 1))
            self.assertEqual(observed, [105, 115, 130])
            self.assertEqual(check.call_count, 4)
            self.assertTrue(t.detail.endswith('md_5_15_30 010'))
            with self.assertRaises(ValueError):
                t.suspend_once()
            freeze.assert_called_once_with()

    def test_timing_refusals(self):
        lab = trial.lab
        for late in (False, True):
            t = lab.Trial(ready_gpu=True, timing=True)
            t.attempted = True
            with (patch.object(lab.time, 'sleep'),
                  patch.object(lab.time, 'monotonic',
                               side_effect=[100, 100, 107 if late else 105]),
                  patch.object(lab, 'timing_profile', return_value=True),
                  patch.object(lab, 'kernel_health'),
                  patch.object(lab, 'write', side_effect=OSError()) as write,
                  patch.object(lab, 'serial_suspend') as suspend,
                  patch.object(t, 'check_ready')):
                with self.assertRaises(ValueError if late else OSError):
                    t.sample_sleep()
                self.assertEqual(write.call_count, int(not late))
                with self.assertRaises(ValueError):
                    t.sample_sleep()
                with self.assertRaises(ValueError):
                    t.suspend_gpu()
                suspend.assert_not_called()

    def test_timing_result(self):
        lab = trial.lab
        sample = lab.ready.Result(
            'md_state ready ccif_request released ccif_wakes 0\n'
            'md_entry awake md_sleep_ms unavailable', 19000, 0, 0, False,
            lab.md.MD_LINES, lab.md.MD_LINES)
        header = 'gpu_pm 1111 s5 ff cpu 6 state 80ff ufs_26m 10 10'
        text = lab.summary(sample, ready_gpu=True, timing=True,
                           detail=header + '\nmd_5_15_30 001')
        output.validate_ready_gpu(text, timing=True)
        for other in (lab.summary(sample, ready_gpu=True, detail=header),
                      text.replace('001', '10'), text.replace('001', '11?'),
                      text.replace('ready_timing', 'ready_gpu')):
            with self.assertRaises(ValueError):
                output.validate_ready_gpu(other, timing=True)
        with self.assertRaises(ValueError):
            output.validate_ready_gpu(text)
        with self.assertRaises(ValueError):
            output.collect(-1, TOKEN, timing=True)

    def test_timing_exchange(self):
        a, b = socket.socketpair()
        tasks = dict.fromkeys(link.STAGES, lambda: None)
        with a, b, ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(link.device, a.fileno(), TOKEN, tasks,
                                 ready_gpu=True, timing=True)
            link.ready_gpu_host(b.fileno(), TOKEN, timing=True)
            seen = []
            link.host(b.fileno(), TOKEN, seen.append, rounds=2, shipment=True)
            self.assertTrue(future.result())
            self.assertEqual(len(seen), 2 * len(link.STAGES))
        for marker, timing in ((b'MDTIM\n', False), (b'MDGPU\n', True)):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(marker)
                link.ready_gpu_device(a.fileno(), TOKEN, timing=timing)

    def test_ready_gpu_isolation(self):
        for opt in ('ufs_serial', 'ufs_gpu', 'ufs_idle', 'ufs_handoff',
                    'ufs_suspend', 'ufs_platform'):
            with self.assertRaises(ValueError):
                menu.config(installed_menu(), ready_gpu=True, **{opt: True})
        entry = menu.config(installed_menu(), ready_gpu=True)
        self.assertIn(b'MENU LABEL RAM MD gpu\n', entry)
        self.assertIn(b'tinux.md_gpu=1', entry)
        self.assertNotIn(b'tinux.ufs=', entry.split(b'LABEL md\n')[1])
        lab = trial.lab
        with self.assertRaises(ValueError):
            lab.Trial(ready_gpu=True, ready_idle=True)
        with (patch.object(lab, 'read', return_value='tinux.md_gpu=1') as read,
              patch.object(Path, 'is_file', return_value=True) as marker,
              patch.object(Path, 'exists', return_value=False) as other):
            self.assertTrue(lab.gpu_profile())
            other.return_value = True
            with self.assertRaises(ValueError):
                lab.gpu_profile()
            other.return_value = False
            read.return_value = 'tinux.md_gpu=1 tinux.md_gpu=1'
            with self.assertRaises(ValueError):
                lab.gpu_profile()
            read.return_value = 'tinux.md_gpu=1'
            marker.return_value = False
            with self.assertRaises(ValueError):
                lab.gpu_profile()

    def test_ready_gpu_after_resume(self):
        lab = trial.lab
        with (patch.object(lab, 'gpu_profile', return_value=True),
              patch.object(lab, 'gpu_status', side_effect=[
                  b'0111', b'1111', b'1110', b'1111', b'1111']),
              patch.object(lab, 'serial_suspend',
                           return_value=(ENTRY, WAKE, 1, 6)) as freeze,
              patch.object(lab, 'ufs_clock', return_value='10')):
            def started():
                device = lab.Trial(ready_gpu=True)
                device.attempted = True
                return device

            with self.assertRaises(ValueError):
                lab.Trial(ready_gpu=True).suspend_gpu()
            with self.assertRaises(ValueError):
                started().suspend_gpu()
            freeze.assert_not_called()
            with self.assertRaises(ValueError):
                started().suspend_gpu()
            self.assertEqual(freeze.call_count, 1)
            t = started()
            self.assertEqual(t.suspend_gpu(), (ENTRY, WAKE, 1))
            self.assertTrue(t.returned)
            with self.assertRaises(ValueError):
                t.suspend_gpu()
            sample = lab.ready.Result(
                'md_state ready ccif_request released ccif_wakes 0\n'
                'md_entry awake md_sleep_ms unavailable', 19000,
                0, 0, False, (), ())
            text = lab.summary(sample, detail=t.detail, ready_gpu=True)
            output.validate(text)
            output.validate_ready_gpu(text)
            self.assertTrue(output.READY_GPU.fullmatch(text))
            with self.assertRaises(ValueError):
                output.validate_ready_gpu(lab.summary(sample))
            with self.assertRaises(ValueError):
                output.collect(-1, TOKEN, ready_gpu=True, ufs_mode='gpu')
            self.assertFalse(output.READY_IDLE.fullmatch(text))
            self.assertFalse(output.SUCCESS.fullmatch(text))
            with self.assertRaises(ValueError):
                output.validate_ufs(text, 'gpu')
            for old, new in [('80ff', '0000'), ('gpu_pm 1111', 'gpu_pm 0111'),
                             ('cpu 6', 'cpu 8'), ('ready_gpu', 'ready')]:
                with self.assertRaises(ValueError):
                    output.validate(text.replace(old, new))

    def test_ready_gpu_two_rounds(self):
        for count in (1, 2):
            seen = []
            tasks = dict.fromkeys(link.STAGES, lambda: None)
            a, b = socket.socketpair()
            with a, b, ThreadPoolExecutor(max_workers=1) as worker:
                result = worker.submit(link.device, a.fileno(), TOKEN, tasks,
                                       ready_gpu=True)
                link.ready_gpu_host(b.fileno(), TOKEN)
                link.host(b.fileno(), TOKEN, seen.append, rounds=count,
                          shipment=True)
                if count == 1:
                    with self.assertRaises(ValueError):
                        result.result()
                else:
                    self.assertIs(result.result(), True)
                self.assertEqual(len(seen), count * len(link.STAGES))

    def test_gpu_prefix_is_separate(self):
        a, b = socket.socketpair()
        with a, b, ThreadPoolExecutor(max_workers=1) as worker:
            future = worker.submit(link.ready_gpu_device, a.fileno(), TOKEN)
            link.ready_gpu_host(b.fileno(), TOKEN)
            future.result()
        for bad in (b'MDCHK\n', b'UFSGP\n', b'START\n'):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(bad)
                link.ready_gpu_device(a.fileno(), TOKEN)

    def test_gpu_profile(self):
        entry = menu.config(installed_menu(), ufs_gpu=True)
        self.assertIn(b'MENU LABEL RAM UFS gpu\n', entry)
        self.assertIn(b'tinux.ufs_gpu=1', entry)
        self.assertEqual(trial.profile(b'gpu', 'tinux.ufs_gpu=1'), b'gpu')
        with self.assertRaises(ValueError):
            menu.config(installed_menu(), ufs_gpu=True, ufs_serial=True)
        with self.assertRaises(ValueError):
            trial.profile(b'gpu', 'tinux.ufs_serial=1')
        with self.assertRaises(ValueError):
            trial.trial(None, {}, 0, gpu=True, serial=True)

    def test_gpu_transport(self):
        for flags in (b'1111', b'1110', b'?111', b'0111', b'1101', b'1011'):
            reports = []
            a, b = socket.socketpair()
            with a, b, ThreadPoolExecutor(max_workers=1) as worker:
                future = worker.submit(link.gpu_device, a.fileno(), TOKEN,
                                       dict.fromkeys(link.STAGES, lambda: None),
                                       lambda: flags)
                result = link.gpu_host(b.fileno(), TOKEN, reports.append)
                self.assertIs(result, flags == b'1111')
                self.assertIs(future.result(), None if result else False)
            self.assertEqual(reports, [flags])

    def test_gpu_no_override(self):
        for greeting in (b'UFSSR\n', b'UFSHP\n', b'MDCHK\n',
                         b'UFSGP\nGPU-PM ' + TOKEN + b'\nRTC20\n'):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(greeting)
                b.shutdown(socket.SHUT_WR)
                link.gpu_device(a.fileno(), TOKEN,
                                dict.fromkeys(link.STAGES, lambda: None),
                                lambda: b'1110')

    def test_serial_handoff(self):
        first = {(n, 5): (2, 0) for n in range(8)}
        last = {(n, 5): (3, 0) for n in range(8)}
        wake = WAKE + 'bl31_entry 0x580ff001\n'
        self.assertEqual(trial.lab.handoff_cpu(wake, first, last), 5)
        for bad in (WAKE, wake + wake, wake.replace('suspend', 'idle'),
                    wake.replace('80ff', '00ff'), wake.replace('58', '88')):
            with self.assertRaises(ValueError):
                trial.lab.handoff_cpu(bad, first, last)
        with self.assertRaises(ValueError):
            trial.lab.handoff_cpu(wake, first, {**last, (7, 5): (2, 0)})

    def test_serial_restores_after_failure(self):
        lab = trial.lab
        with (patch.object(lab, 'read', return_value='1') as read,
              patch.object(lab, 'write') as write):
            with self.assertRaises(ValueError), trial.lab.serial_callbacks():
                self.fail('failed write was ignored')
            self.assertEqual([c.args[1] for c in write.call_args_list], [0, 1])
            write.reset_mock()
            read.return_value = '0'
            with self.assertRaises(ValueError), trial.lab.serial_callbacks():
                self.fail('not an async baseline')
            write.assert_not_called()

    def test_serial_state_write_and_alarm_cleanup(self):
        lab = trial.lab
        alarm = lab.RTC / 'wakealarm'
        pm = lab.PM
        state = pm / 'state'
        settings = {pm / 'pm_test': '[none] platform',
                    pm / 'wakeup_count': '7', pm / 'pm_async': '0',
                    pm / 'mem_sleep': '[s2idle]',
                    lab.RTC / 'since_epoch': '200', alarm: ''}
        requests = []

        def record(path, value):
            if path == state:
                requests.append(value)
                raise OSError(16, 'busy')
            settings[path] = str(value) if value else ''

        with (patch.object(lab, 'step'), patch.object(lab, 'write', record),
              patch.object(lab, 'read', side_effect=settings.__getitem__),
              patch.object(Path, 'is_file', return_value=False)):
            with self.assertRaises(OSError):
                lab.timed_freeze(serial=True)
            self.assertEqual(settings[alarm], '')
            self.assertEqual(requests, ['mem'])
            for key, wrong in [('pm_async', '1'), ('mem_sleep', 's2idle [deep]')]:
                with (patch.dict(settings, {pm / key: wrong}),
                      self.assertRaises(ValueError)):
                    lab.timed_freeze(serial=True)
                self.assertEqual(settings[alarm], '')
            with self.assertRaises(OSError):
                lab.timed_freeze()
            self.assertEqual(requests, ['mem', 'freeze'])

    def test_serial_trial_and_result(self):
        lab = trial.lab
        md = lab.md
        knob = lab.PM / 'pm_async'
        settings = {knob: '1', trial.STATUS: 'suspended',
                    lab.PM / 'state': 'freeze mem',
                    md.PARAMS / 'suspend_src_all': 'Y'}
        history = []

        def set_value(path, value):
            self.assertEqual(path, knob)
            history.append(value)
            settings[path] = str(value)

        def sleep(*, serial):
            self.assertTrue(serial)
            self.assertEqual(settings[knob], '0')
            return ENTRY, WAKE + 'bl31_entry 0x780ff002\n', 9

        first = {(n, 5): (0, 0) for n in range(8)}
        last = {(n, 5): (1, 0) for n in range(8)}
        with (patch.object(trial, 'step'), patch.object(trial, 'check_log'),
              patch.object(trial, 'suspended'), patch.object(lab, 'battery'),
              patch.object(lab, 'parameters'), patch.object(lab, 'unused'),
              patch.object(lab.Trial, 'fsm', return_value=PASSIVE),
              patch.object(lab, 'kernel_health'),
              patch.object(lab, 'timed_freeze', side_effect=sleep) as freeze,
              patch.object(md, 'cpu_sample', side_effect=[
                  first, last, first, last, first, last, first]),
              patch.object(md, 'differences', return_value=[]),
              patch.object(trial, 'read', side_effect=settings.__getitem__),
              patch.object(lab, 'read', side_effect=settings.__getitem__),
              patch.object(trial, 'readback') as proof,
              patch.object(lab, 'write', side_effect=set_value)):
            text = trial.trial(None, {}, 0, serial=True)
            self.assertEqual(proof.call_count, 2)
            self.assertEqual(history, [0, 1])
            with patch.object(lab, 'gpu_status', side_effect=[
                    b'1110', b'1111', b'1110', b'1111', b'1111']):
                with self.assertRaises(ValueError):
                    trial.trial(None, {}, 0, gpu=True)
                self.assertEqual(freeze.call_count, 1)
                with self.assertRaises(ValueError):
                    trial.trial(None, {}, 0, gpu=True)
                self.assertEqual(freeze.call_count, 2)
                gpu = trial.trial(None, {}, 0, gpu=True)
                output.validate_ufs(gpu, 'gpu')
                with self.assertRaises(ValueError):
                    output.validate_ufs(gpu, 'serial')
                with self.assertRaises(ValueError):
                    output.validate_ufs(text, 'gpu')
            freeze.side_effect = OSError(16, 'refused')
            with self.assertRaises(OSError):
                trial.trial(None, {}, 0, serial=True)
            self.assertEqual(proof.call_count, 10)
            self.assertEqual(history, [0, 1] * 4)
        output.validate_ufs(text, 'serial')
        self.assertIn('last_cpu 7 state 80ff', text)
        for mode in ('idle', 'platform', 'suspend'):
            with self.assertRaises(ValueError):
                output.validate_ufs(text, mode)
        for old, new in [('11111111', '11101111'), ('80ff', '00ff'),
                         ('1>0>1', '1>0>0'), ('cpu 7', 'cpu 8')]:
            with self.assertRaises(ValueError):
                output.validate_ufs(text.replace(old, new), 'serial')

    def test_usb_paths_are_disjoint(self):
        for suspend, bad in [(False, b'UFSSP\n'), (True, b'UFSID\n'),
                             (True, b'LKRTC\n'), (True, b'START\n')]:
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(bad)
                link.ufs_device(a.fileno(), TOKEN, {}, self.fail,
                                suspend=suspend)
        with self.assertRaises(ValueError):
            link.ufs_greeting(1)

    def test_ufs_diagnostics_never_arm_sleep(self):
        for diagnose in (True, False):
            calls = []
            tasks = {key: lambda k=key: calls.append(k) for key in link.STAGES}
            history = self.fail if diagnose else lambda: b'0' * 11
            probe = (lambda: b'0102') if diagnose else self.fail
            a, b = socket.socketpair()
            with ThreadPoolExecutor(1) as worker, a, b:
                future = worker.submit(link.ufs_device, a.fileno(), TOKEN,
                                       tasks, history, suspend=True, latch=probe)
                if diagnose:
                    self.assertEqual(link.ufs_latch_host(b.fileno(), TOKEN),
                                     (1, 2))
                    self.assertIs(future.result(timeout=3), False)
                    self.assertEqual(calls, [b'APU', b'HEALTH'])
                else:
                    link.ufs_host(b.fileno(), TOKEN, lambda row: None,
                                  suspend=True)
                    self.assertIsNone(future.result(timeout=3))
                    self.assertEqual(calls, list(link.STAGES))

    def test_platform_selection(self):
        args = 'tinux.ufs_platform=1'
        menu_data = menu.config(installed_menu(), ufs_platform=True)
        self.assertIn(b'RAM UFS platform\n', menu_data)
        self.assertEqual(trial.profile(b'platform', menu_data.decode()),
                         b'platform')
        for mode, cmd in ((b'idle', args), (b'platform', ''),
                          (b'platform', args + ' tinux.ufs_suspend=1'),
                          (b'platform', args + ' ' + args),
                          (b'suspend', args)):
            with self.assertRaises(ValueError):
                trial.profile(mode, cmd)
        with self.assertRaises(ValueError):
            menu.config(installed_menu(), ufs_platform=True, ufs_suspend=True)
        with self.assertRaises(ValueError):
            trial.trial(None, {}, 0, platform=True, suspend=True)
        with self.assertRaises(ValueError):
            link.ufs_greeting(True, True)

    def test_platform_usb_excludes_rtc_and_probe(self):
        tasks = dict.fromkeys(link.STAGES, lambda: None)
        for action in (b'UFSID\n', b'UFSSP\n', b'UFSPL\nLKRTC\n',
                       b'UFSPL\nLATCH\n'):
            a, b = socket.socketpair()
            with a, b, self.assertRaises(ValueError):
                b.sendall(action)
                link.ufs_device(a.fileno(), TOKEN, tasks, self.fail,
                                platform=True)
        flags = []
        a, b = socket.socketpair()
        with ThreadPoolExecutor(1) as worker, a, b:
            future = worker.submit(link.ufs_device, a.fileno(), TOKEN, tasks,
                                   lambda: b'0' * 11, platform=True)
            link.ufs_host(b.fileno(), TOKEN, flags.append, platform=True)
            self.assertIsNone(future.result(timeout=2))
        self.assertEqual(flags, [b'0' * 11])

    def entry(self):
        history = fixtures.LastPlatformTest().handoff_history()
        lines = list(reversed(history[7:14]))
        lines.insert(-1, trial.md.DEVICE + trial.SOURCE
                     + 'for all CPUs (system-suspend program)')
        messages = [f'6,{n},99,-;{line}\n'.encode()
                    for n, line in enumerate(lines)]
        return fixtures.ENTRY.replace('seq 3', 'seq 1'), messages

    def test_noirq_entry_is_not_a_sleep_report(self):
        entry, messages = self.entry()
        report = trial.platform_report(entry, messages)
        self.assertIn('ufs_26m 00 md_26m 0 md_vcore 1', report)
        self.assertIn('primary 10000000 secondary 10000000 ack_diff 00000000',
                      report)
        self.assertIn('mdsrc 110 apu 00011', report)
        self.assertTrue(output.UFS_PLATFORM.fullmatch(report))
        output.validate(report)
        for field in ('timer', 'deepest', 'bl31', 'slept_ms', '0x', 'mtk-lpm'):
            self.assertNotIn(field, report)
        for old, new in (('mdsrc 110', 'mdsrc 1111'),
                         ('ufs_26m 00', 'ufs_26m 11'),
                         ('5/5', '0/5'), ('no_cpu_sleep', 'suspend')):
            with self.assertRaises(ValueError):
                output.validate(report.replace(old, new))
        messages[3] = messages[3].replace(
            b'2nd 0000020200000015', b'2nd 0000020200000005')
        messages[3] = messages[3].rstrip() + b'; PWR_ACK differs for: ufs0\n'
        self.assertIn('secondary 00000000 ack_diff 10000000',
                      trial.platform_report(entry, messages))

    def test_platform_domain_readback(self):
        report = trial.platform_report(*self.entry())
        states = output.platform_domains(report)
        self.assertEqual(list(states), [
            'ufs0', 'ufs0-phy', 'audio', 'vde0', 'ven0', 'disp',
            'mm-infra', 'mm-proc'])
        self.assertEqual(states['ufs0'], 'on')
        self.assertEqual(list(states.values()).count('off'), 7)
        report = report.replace('10000000', '00000000')
        self.assertEqual(set(output.platform_domains(report).values()), {'off'})
        for column in ('primary', 'secondary', 'ack_diff'):
            bad = report.replace(column + ' 00000000', column + ' 00000010')
            self.assertEqual(output.platform_domains(bad)['mm-infra'], 'unknown')
        with self.assertRaises(ValueError):
            output.platform_domains('TINUX_PLATFORM_OK no_cpu_sleep')

    def test_ufs_result_bound_before_usb_ack(self):
        report = trial.platform_report(*self.entry()).encode('ascii')
        for mode in ('platform', 'idle', 'suspend'):
            a, b = socket.socketpair()
            with a, b:
                a.sendall(output.greeting(TOKEN)
                          + len(report).to_bytes(2, 'big') + report)
                if mode == 'platform':
                    text = output.collect(b.fileno(), TOKEN, ufs_mode=mode)
                    self.assertEqual(text, report.decode('ascii'))
                else:
                    with self.assertRaises(ValueError):
                        output.collect(b.fileno(), TOKEN, ufs_mode=mode)
                b.shutdown(socket.SHUT_WR)
                expected = output.REQUEST + b'READ ' + TOKEN + b'\n'
                if mode == 'platform':
                    expected += b'ACK\n'
                with a.makefile('rb') as stream:
                    self.assertEqual(stream.read(), expected)
        with self.assertRaises(ValueError):
            output.collect(-1, TOKEN, ufs_mode='unknown')

    def test_ufs_refusal_is_scoped(self):
        for mode in ('platform', 'idle', 'suspend'):
            for stage in ('UFS_PM', 'UFS_BEFORE', 'UFS_AFTER'):
                text = f'TINUX_REJECT {stage} line 38 errno 0'
                output.validate_ufs(text, mode)
            for stage in ('PM_TEST', 'SLEEP_20s', 'alarm', 'RESUMED', 'start'):
                text = f'TINUX_REJECT {stage} line 26 errno 16'
                if stage == 'start' or (mode == 'platform') != (stage == 'PM_TEST'):
                    with self.assertRaises(ValueError):
                        output.validate_ufs(text, mode)
                else:
                    output.validate_ufs(text, mode)

    def test_reject_ambiguous_entry(self):
        entry, lines = self.entry()
        for old, new in [('seq 1', 'seq 2'), ('vcore,vrf18', 'vcore')]:
            with self.assertRaises(ValueError):
                trial.platform_report(entry.replace(old, new), lines)
        for index, old, new in ((0, b'6,0,', b'14,0,'), (1, b',1,', b',7,'),
                                (2, b'counted 00000002', b'counted 00000000'),
                                (3, b'on: md1', b'on: md2'),
                                (5, b'voter:', b'invalid:'),
                                (6, b'for all CPUs', b'from the cpuidle hook'),
                                (7, b'ack 1', b'ack 0')):
            bad = lines.copy()
            bad[index] = lines[index].replace(old, new)
            self.assertNotEqual(bad, lines)
            with self.assertRaises(ValueError):
                trial.platform_report(entry, bad)
        for bad in (lines[:-1], lines[1:], [*lines, lines[-1].replace(
                b',7,', b',8,')], [lines[1], lines[0], *lines[2:]]):
            with self.assertRaises(ValueError):
                trial.platform_report(entry, bad)

    def test_fresh_platform_capture(self):
        lab = trial.lab
        entry, messages = self.entry()
        with (patch.object(trial, 'step'),
              patch.object(trial, 'read') as read,
              patch.object(trial.md, 'differences', return_value=[]),
              patch.object(trial.os, 'open', return_value=77),
              patch.object(trial.os, 'lseek') as seek,
              patch.object(trial.os, 'close') as close,
              patch.object(lab, 'platform_freeze') as platform,
              patch.object(output, 'read_new', return_value=messages)):
            read.side_effect = [lab.IDLE, entry]
            with self.assertRaises(ValueError):
                trial.platform_probe()
            platform.assert_not_called()
            read.side_effect = [lab.IDLE, 'seq 0', entry]
            text = trial.platform_probe()
            self.assertIn('entry_cg 26m 0 vcore 0 sspm_26m 0', text)
            seek.assert_called_once_with(77, 0, os.SEEK_END)
            platform.assert_called_once()
            close.assert_called_once_with(77)
            read.side_effect = [lab.IDLE, 'seq 0', 'seq 0']
            with self.assertRaises(ValueError):
                trial.platform_probe()
            self.assertEqual(close.call_count, 2)

    def test_warn_on_entry_apu_ack(self):
        entry, lines = self.entry()
        lines[-1] = (lines[-1].rstrip().replace(b'6,7,', b'4,7,')
                     .replace(b'0x00000003', b'0x00000103')
                     .replace(b'ARE_ACK 0', b'ARE_ACK 1')
                     + trial.md.APU_WARNING.encode() + b'\n')
        self.assertIn('apu 01011', trial.platform_report(entry, lines))

    def test_platform_post_read_on_failure(self):
        lab = trial.lab
        with (patch.object(trial, 'step'), patch.object(trial, 'check_log'),
              patch.object(trial, 'read', return_value='suspended'),
              patch.object(trial, 'suspended'), patch.object(lab, 'battery'),
              patch.object(lab, 'parameters'), patch.object(lab, 'unused'),
              patch.object(lab.Trial, 'fsm', return_value=PASSIVE),
              patch.object(lab, 'measured_freeze') as timed,
              patch.object(trial, 'health') as health,
              patch.object(trial, 'readback') as proof,
              patch.object(trial, 'platform_probe') as probe):
            probe.side_effect = OSError(16, 'busy')
            with self.assertRaises(OSError):
                trial.trial(None, {}, 0, platform=True)
            self.assertEqual(proof.call_count, 2)
            probe.side_effect = None
            probe.return_value = trial.platform_report(*self.entry())
            text = trial.trial(None, {}, 0, platform=True)
            self.assertTrue(output.UFS_PLATFORM.fullmatch(text))
            self.assertEqual(proof.call_count, 4)
            health.assert_called_once()
            timed.assert_not_called()

    def test_explicit_menu(self):
        base = installed_menu()
        normal = menu.config(base)
        ufs = menu.config(base, ufs_idle=True)
        self.assertEqual(ufs.partition(b'LABEL md\n')[0],
                         normal.partition(b'LABEL md\n')[0])
        self.assertIn(b'RAM UFS idle\n', ufs)
        self.assertNotIn(b'RAM MD ready', ufs)
        self.assertEqual(ufs.split(b'LABEL md\n')[1].count(b'tinux.ufs=board'), 1)
        with self.assertRaises(ValueError):
            menu.config(base, ufs_idle=1)


if __name__ == '__main__':
    unittest.main()
