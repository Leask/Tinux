"""Synthetic Serlk CCCI FSM snapshots. No device input or suspend."""

from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import titan2_md_sleep as md  # noqa: E402

READY = """state: ready
exceptions while running: 0, power off on exception: yes
sleep: 5 suspends with the modem up, 2 woken by CCIF0 (channels 0), last resume channels 0, wakeup enabled
sleep: 1 CCIF0 raised at resume without TF-A naming it; \
modem at the last suspend: awake; slept in the last AP sleep: \
yes (16789 ms); CCIF clock request released
last wake-up packet: private
"""


def snapshot(requests, mask, active, ignored, *, extra=()):
    def registers(bits, column):
        values = [0] * 13
        values[9] = (bits & 255) << 24
        values[10] = bits >> 8
        for word, req, enabled in extra:
            values[word] |= (req, enabled)[column]
        return ' '.join(f'0x{value:08x}' for value in values)

    return (f'seq 3\nreq_sta {registers(requests, 0)}\n'
            f'src_mask {registers(mask, 1)}\n'
            f'spm_honours {active}\nspm_masked {ignored}\n')


ENTRY = (snapshot(0x1ef, 0x180, 'md(vcore,vrf18)',
                  'md(apsrc,ddren,emi,infra,26m,26m1)')
         + 'requests md(apsrc,ddren,emi,infra,26m,26m1,vcore,vrf18)\n'
         + 'sw_requests none\n'
         + 'vcore sw=1 fw=1 forced=0 check=0x7 block=0x1 cg0\n'
         + 'bus26m sw=1 fw=1 forced=0 check=0x0 block=0x0 -\n'
         + 'syspll sw=1 fw=1 forced=0 check=0x0 block=0x0 -\n')
WAKE = (snapshot(0x20, 0x1ff, 'md(26m)', 'none')
        + 'timer_out 655360\nslept_ms 20000\nabort_reason 0\n'
        + '26m_off_ticks 327680\nvcore_off_ticks 0\ndeepest 0\n'
        + 'bl31_path suspend\nsources EINT_EVENT_B\nrequests md(26m)\n'
        + 'rc_vcore entered 0 residency_ms 0\n'
        + 'rc_bus26m entered 1 residency_ms 10000\n'
        + 'rc_syspll entered 0 residency_ms 0\n')
STAT = 'mcusys 2 16.301\n26m 1 1.092\nvcore 0 0.000\n'


class ProfileTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for target in ('CPUS', 'PARAMS'):
            context = patch.object(md, target, self.root)
            context.start()
            self.addCleanup(context.stop)
        for key, value in md.DEFAULTS.items():
            (self.root / key).write_text(value + '\n')
        (self.root / 'online').write_text('0-7\n')
        for cpu in range(8):
            path = self.root / f'cpu{cpu}/cpuidle/state2/s2idle'
            path.mkdir(parents=True)
            (path / 'usage').write_text('5\n')
            (path / 'time').write_text('1234\n')

    def test_differences(self):
        self.assertFalse(md.differences())
        (self.root / 'sleep_pll_abort').write_text('N\n')
        (self.root / 'sleep_gate_exclude').write_text('private\n')
        self.assertEqual(md.differences(),
                         ['sleep_gate_exclude', 'sleep_pll_abort'])
        with patch.object(md, 'counts', return_value=(0, 0, 0)), \
                self.assertRaisesRegex(ValueError, 'settings differ'):
            md.observe(profile=True)

    def test_each_cpu(self):
        before = md.cpu_sample()
        self.assertEqual(len(before), 8)
        path = self.root / 'cpu3/cpuidle/state2/s2idle'
        (path / 'time').write_text('1001234')
        (path / 'usage').write_text('7')
        report = md.cpu_deltas(before, md.cpu_sample())
        self.assertIn('cpu3 state2 entries 2 time_us 1000000', report)
        self.assertIn('cpu0 state2 entries 0 time_us 0', report)

    def test_incomplete(self):
        path = self.root / 'cpu2/cpuidle/state2/s2idle'
        (path / 'usage').write_text('-1')
        with self.assertRaises(ValueError):
            md.cpu_sample()
        (path / 'usage').write_text('5')
        path.rename(path.with_name('off'))
        with self.assertRaisesRegex(ValueError, 'missing s2idle'):
            md.cpu_sample()
        (self.root / 'online').write_text('0-6')
        with self.assertRaisesRegex(ValueError, 'topology'):
            md.cpu_sample()

    def test_inconsistent(self):
        before = md.cpu_sample()
        for invalid in ((4, 1234), (6, 0), (5, 3333), None):
            after = dict(before)
            if invalid:
                after[2, 2] = invalid
            else:
                del after[2, 2]
            with self.assertRaises(ValueError):
                md.cpu_deltas(before, after)

    def test_profile_pair(self):
        for changed in ([], ['sleep_pll_force']):
            end = (3, 0, 3)
            with patch.object(md, 'counts', side_effect=[
                    (2, 0, 2), (2, 0, 2), end, end, end]), \
                    patch.object(md, 'differences', side_effect=[[], changed]), \
                    patch.object(md, 'LPM') as lpm, \
                    patch.object(md, 'FSM') as fsm, \
                    patch.object(md.subprocess, 'run') as reader:
                lpm.__truediv__.return_value.read_text.side_effect = [
                    STAT, ENTRY, WAKE, STAT]
                fsm.read_text.side_effect = [READY, READY.replace(
                    '5 suspends', '6 suspends')]
                reader.return_value.stdout = 'seq 3 bl31_path suspend\n'
                if changed:
                    with self.assertRaisesRegex(ValueError, 'settings changed'):
                        md.observe(profile=True)
                else:
                    result = md.observe(profile=True)
                    self.assertIn('cpu7 state2 entries 0 time_us 0', result)
                    self.assertIn('matched_at_both_samples', result)
                    self.assertNotIn('private', result)


class ResumeCounterTest(unittest.TestCase):
    start = (2, 0, 2)
    pending = (2, 0, 3)
    end = (3, 0, 3)

    def test_delayed_success(self):
        samples = [self.start, self.pending, self.pending, self.end, self.end]
        with patch.object(md, 'counts', side_effect=samples), \
                patch.object(md.time, 'sleep') as delay:
            self.assertEqual(md.wait_for_resume(self.start), self.end)
        self.assertEqual([call.args[0] for call in delay.call_args_list],
                         [1, 0.05, 0.05])

    def test_timeout(self):
        for value, message, times in (
                (self.start, 'no new sleep', [0, 59, 60]),
                (self.pending, 'unsettled', [0, 10, 11.95, 12])):
            with patch.object(md, 'counts', return_value=value), \
                    patch.object(md.time, 'monotonic', side_effect=times), \
                    patch.object(md.time, 'sleep') as delay, \
                    self.assertRaisesRegex(ValueError, message):
                md.wait_for_resume(self.start)
            delay.assert_called_once()

    def test_never_wait_out_a_failure(self):
        for bad in [(2, 1, 3), (3, 0, 4), (3, 0, 2), (1, 0, 1)]:
            for prefix in ([], [self.pending], [self.end]):
                with patch.object(md, 'counts', side_effect=prefix + [bad]), \
                        patch.object(md.time, 'sleep'), \
                        self.assertRaisesRegex(ValueError, 'interrupted'):
                    md.wait_for_resume(self.start)
        with patch.object(md, 'counts', side_effect=[self.pending, self.start]), \
                patch.object(md.time, 'sleep'), self.assertRaises(ValueError):
            md.wait_for_resume(self.start)

    def test_fixed_failure_stage(self):
        with patch.object(md, 'counts', side_effect=OSError('private')), \
                self.assertRaises(md.Incomplete) as error:
            md.observe()
        self.assertEqual(str(error.exception), 'baseline counters')


class LastPlatformTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        context = patch.object(md, 'LPM', self.root)
        context.start()
        self.addCleanup(context.stop)
        (self.root / 'last_entry').write_text(ENTRY)
        (self.root / 'last_wake').write_text(WAKE)

    def test_platform_only(self):
        # Reproduce the timer relationship without a saved handset dump.
        wake = WAKE.replace('timer_out 655360', 'timer_out 589239')
        wake = wake.replace('slept_ms 20000', 'slept_ms 17982')
        wake = wake.replace('26m_off_ticks 327680', '26m_off_ticks 0')
        wake = wake.replace(
            'entered 1 residency_ms 10000', 'entered 0 residency_ms 0')
        (self.root / 'last_wake').write_text(wake)
        with patch.object(md, 'counts', return_value=(3, 0, 3)):
            result = md.last_platform(3)
        self.assertTrue(result.startswith('platform_only no_interval_deltas\n'))
        self.assertIn('timer_out 589239 slept_ms 17982', result)
        self.assertIn('26m_off_ticks 0 (0.00%)', result)
        self.assertIn('entry_spm_honours md(vcore,vrf18)', result)
        for field in ['md_state', 'count_delta', 'cpu0', 'req_sta', 'src_mask']:
            self.assertNotIn(field, result)

    def test_current_sequence_only(self):
        with patch.object(md, 'counts', return_value=(3, 0, 3)):
            for seq in [-1, 0, 2, 4]:
                with self.assertRaisesRegex(md.Incomplete, '^last sequence$'):
                    md.last_platform(seq)
        for end in [(4, 0, 4), (3, 1, 3), (4, 0, 3)]:
            with patch.object(md, 'counts', side_effect=[(3, 0, 3), end]), \
                    self.assertRaisesRegex(md.Incomplete, 'sequence changed'):
                md.last_platform(3)

    def test_invalid_record(self):
        for bad in (WAKE.replace('seq 3', 'seq 2'), WAKE + 'seq 3\n',
                    WAKE.replace('abort_reason 0', 'abort_reason 1'),
                    WAKE.replace('path suspend', 'path idle'),
                    WAKE.replace('slept_ms 20000', 'slept_ms 20001')):
            (self.root / 'last_wake').write_text(bad)
            with patch.object(md, 'counts', return_value=(3, 0, 3)), \
                    self.assertRaisesRegex(md.Incomplete, '^platform records$'):
                md.last_platform(3)

    @staticmethod
    def gate_history():
        # cg0.1 has no driver label. cg1.12 is CCIF1 AP.
        banks = []
        for i, value in enumerate((2, 0x1000, 0, 0)):
            banks.append(
                f'cg{i} open {value:08x} 26m-mask 00000000 '
                f'counted {value:08x}, ddren ffffffff counted 00000000')
        gates = ('; '.join(banks) + '; pwr-status 26m-mask '
                 '00000000 00000000, busy 26m-mask 00000000')
        lines = [
            'entry, all request lines the SPM honours: md(vcore,vrf18); '
            'masked: md(apsrc,ddren,emi,infra,26m,26m1)',
            'entry, cg_check: ' + gates,
            'wake up by EINT_EVENT_B, slept 20.000 s, 26M off 50%, '
            'vcore off 0%, deepest no, requests: md(26m)',
            'wake up, all request lines the SPM honours: md(26m); masked: none',
            'wake up, cg_check: ' + gates.replace('00001000', '00000000'),
        ]
        return ['mtk-lpm 1c001000.syscon:low-power-manager: suspend ' + line
                for line in reversed(lines)] * 3

    def test_filtered_gate_history(self):
        lines = self.gate_history()
        run = md.subprocess.run

        def read(cmd, **kwargs):
            if cmd[0] == '/bin/sh':
                return run(cmd, **kwargs)
            self.assertEqual(cmd[0], '/usr/bin/journalctl')
            self.assertIn('--boot=0', cmd)
            self.assertIn('--dmesg', cmd)
            self.assertIn('--lines=16', cmd)
            self.assertIn('--reverse', cmd)
            pattern = cmd[-1].removeprefix('--grep=')
            for line in lines:
                self.assertRegex(line, pattern)
            self.assertNotRegex('unrelated message', pattern)
            return md.subprocess.CompletedProcess(cmd, 0, '\n'.join(lines))

        with patch.object(md, 'counts', return_value=(3, 0, 3)), \
                patch.object(md.subprocess, 'run', side_effect=read) as calls:
            result = md.last_platform(3, gates=True)
            self.assertEqual(calls.call_count, 2)
        self.assertIn('entry_counted_26m ifrao_ccif1_ap unnamed_bits 1\n',
                      result)
        self.assertIn('wake_counted_26m none unnamed_bits 1\n', result)
        self.assertIn('entry_counted_ddren none', result)
        self.assertNotIn('00001000', result)
        self.assertNotIn('mtk-lpm', result)

    def test_dense_clock_report(self):
        # Spare gate positions must not crowd out every named clock.
        banks = [f'cg{i} open ffffffff 26m-mask 00000000 counted ffffffff, '
                 'ddren ffffffff counted 00000000' for i in range(4)]
        text = ('; '.join(banks) + '; pwr-status 26m-mask '
                '00000000 00000000, busy 26m-mask 00000000')
        clock, ddr = md.gate_names(text, 'entry')
        self.assertLess(len(clock), 300)
        self.assertTrue(clock.endswith(' unnamed_bits 116'))
        self.assertEqual(clock.split()[1].split(','),
                         list(md.INFRA_GATES.values()))
        self.assertEqual(ddr, 'entry_counted_ddren none unnamed_bits 0')

    def power_history(self):
        target = 'mtk-lpm 1c001000.syscon:low-power-manager: suspend '
        domains = (', power domains: status 0000020200000015 '
                   '(2nd 0000020200000015), on: md1,lsb2,ufs0,msb1,sspm; '
                   'on, ignored (26m-mask 1): lsb2,sspm; '
                   'on, counted for 26M (26m-mask 0): md1,ufs0,msb1')
        logs = [line.replace('pwr-status 26m-mask 00000000 00000000',
                             'pwr-status 26m-mask 00000004 00000200')
                for line in self.gate_history()[:5]]
        hw = ('entry, PERI request / HW clock gates blocking (BL31 view): '
              'peri_req: not supported; hw_cg: nothing blocking '
              '(emi0 on: the SPM powers it down itself)')
        return [target + 'wake up' + domains, *logs[:3], target + hw,
                target + 'entry' + domains, *logs[3:]] * 3

    def handoff_history(self):
        target = 'mtk-lpm 1c001000.syscon:low-power-manager: suspend '
        handshake = (', MD source / APU handshake: AP_MDSRC_REQ 0x00000011 '
                     '(req 1 ack 1 wait 0), SPM2MD_SWITCH_CTRL 0x12345678, '
                     'RC_SPM_CTRL 0xabcdef12, SPM2APU_CON 0x00000003 '
                     '(ARE_REQ 0 ARE_ACK 0 ACTIVE 0 VCORE_OFF_ISO 1 SRAM_MUX 1)')
        rc = (', SRCLKEN_RC: fsm 0x00000008 (DCXO request yes), '
              'cmd 0xfedcba98, latched 0x0000; FPM requests: md1,mdrf,wf; '
              'software FPM: none; software mode: mcu')
        pll = (', APMIXED: PLL_EN 0x3c0 RSTB 0x4, CON0 bit 0: univpll 0 '
               'mmpll 0 msdcpll 0 ufspll 0; voter: not mapped')
        restored = pll.replace('0x3c0', '0x3e8').replace(
            'not mapped', 'AP enable votes 0x001, reset-bar votes 0x2, '
            'done 0x004 0x5')
        lines = self.power_history()[:8]
        return [target + 'wake up' + restored, target + 'wake up' + handshake,
                *lines[:2], target + 'wake up' + rc, *lines[2:4],
                target + 'entry' + handshake, target + 'entry' + pll,
                *lines[4:7], target + 'entry' + rc, lines[7]] * 3

    def test_handoff_history(self):
        lines = self.handoff_history()
        with patch.object(md.subprocess, 'run') as journal:
            journal.return_value.stdout = '\n'.join(lines)
            report = md.clock_gates(ENTRY, WAKE, 3, handoff=True)
            cmd = journal.call_args.args[0]
            self.assertIn('--lines=43', cmd)
            for line in lines:
                self.assertRegex(line, cmd[-1].removeprefix('--grep='))
        self.assertIn('entry_pll enabled none con0 none sleep_pattern 1', report)
        self.assertIn('wake_pll enabled univpll,mmpll con0 none '
                      'sleep_pattern 0', report)
        self.assertIn('entry_dcxo yes fpm md1,mdrf total 3 sw_fpm none '
                      'total 0 sw_mode none total 1', report)
        self.assertIn('wake_mdsrc req 1 ack 1 wait 0 apu_req 0 apu_ack 0 '
                      'active 0 vcore_iso 1 sram_mux 1', report)
        for token in ('abcdef12', '12345678', 'fedcba98', '0x', 'wf'):
            self.assertNotIn(token, ' '.join(report))

    def test_handoff_anomalies(self):
        lines = self.handoff_history()
        msg = lines[7].split(md.HANDSHAKE)[1]
        held = msg.replace('00000003', '00000103').replace(
            'ARE_ACK 0', 'ARE_ACK 1')
        self.assertIn('apu_ack 1', md.handshake_report(
            held + md.APU_WARNING, 'entry'))
        self.assertIn('apu_ack 1', md.handshake_report(held, 'wake'))
        with self.assertRaises(ValueError):
            md.handshake_report(held, 'entry')
        pll = lines[8].split(md.PLL)[1].replace(
            'ufspll 0;', 'ufspll 1 (set: counted by TF-A as a running PLL);')
        self.assertIn('con0 ufspll', md.pll_report(pll, 'entry'))

    def test_reject_inconsistent_handoff(self):
        lines = self.handoff_history()
        log = '\n'.join(lines)
        for bad in ('\n'.join(lines[1:]), '\n'.join(lines + lines[:1]),
                    '\n'.join(lines[1::-1] + lines[2:]),
                    log.replace('ack 1', 'ack 0', 1),
                    log.replace('ARE_REQ 0', 'ARE_REQ 1', 1),
                    log.replace('DCXO request yes', 'DCXO request no', 1),
                    log.replace('md1,mdrf,wf', 'md1,private', 1),
                    log.replace('md1,mdrf,wf', 'mdrf,md1', 1),
                    log.replace('md1,mdrf,wf', 'md1,md1', 1),
                    log.replace('univpll 0', 'univpll 1', 1),
                    log.replace('voter: not mapped', 'voter: unknown', 1)):
            with patch.object(md.subprocess, 'run') as journal, \
                    self.assertRaises(ValueError):
                journal.return_value.stdout = bad
                md.clock_gates(ENTRY, WAKE, 3, handoff=True)

    def test_power_path_pair(self):
        lines = self.power_history()
        with patch.object(md.subprocess, 'run') as journal:
            journal.return_value.stdout = '\n'.join(lines)
            report = md.clock_gates(ENTRY, WAKE, 3, power=True)
            cmd = journal.call_args.args[0]
            self.assertIn('--lines=25', cmd)
            for line in lines:
                self.assertRegex(line, cmd[-1].removeprefix('--grep='))
        for phase in ('entry', 'wake'):
            self.assertIn(f'{phase}_domains_26m md1,ufs0,msb1', report)
            self.assertIn(f'{phase}_domain_mismatch status2 0 ack 0', report)
        self.assertIn('entry_peri_req unsupported', report)
        self.assertIn('entry_hw_cg clear', report)
        self.assertIn('entry_emi0_note present', report)
        self.assertNotIn('00000202', ' '.join(report))

    def test_full_domain_buffer_is_ambiguous(self):
        with self.assertRaisesRegex(ValueError, 'truncated'):
            md.domain_report('x' * 639, '', 'entry')

    def test_domain_disagreement(self):
        lines = self.power_history()
        lines[0] += '; PWR_ACK differs for: conn,sspm'
        lines[5] = lines[5].replace('2nd 00000202', '2nd 00000200')
        with patch.object(md.subprocess, 'run') as journal:
            journal.return_value.stdout = '\n'.join(lines)
            report = md.clock_gates(ENTRY, WAKE, 3, power=True)
        self.assertIn('entry_domains_26m unconfirmed', report)
        self.assertIn('entry_domain_mismatch status2 1 ack 0', report)
        self.assertIn('wake_domains_26m unconfirmed', report)
        self.assertIn('wake_domain_mismatch status2 0 ack 2', report)
        self.assertIn('entry_domain_detail primary_only msb1 '
                      'secondary_only none ack_diff none primary_26m '
                      'md1,ufs0,msb1', report)
        self.assertIn('wake_domain_detail primary_only none '
                      'secondary_only none ack_diff conn,sspm primary_26m '
                      'md1,ufs0,msb1', report)

    def test_broken_power_path(self):
        lines = self.power_history()
        log = '\n'.join(lines)
        for bad in ('\n'.join(lines[1:]), log + '\nextra',
                    '\n'.join(lines[1::-1] + lines[2:]),
                    log.replace('00000004 00000200', '00000004 00000000', 1),
                    log.replace('md1,ufs0,msb1', 'md1,msb1', 1),
                    log.replace('msb1,sspm', 'msb1,sspm,conn', 1),
                    log.replace('ufs0,msb1\n', 'ufs0,msb1; PWR_ACK differs '
                                'for: lsb2\n', 1),
                    log.replace('slept 20.000', 'slept 19.999', 1)):
            with patch.object(md.subprocess, 'run') as journal, \
                    self.assertRaises(ValueError):
                journal.return_value.stdout = bad
                md.clock_gates(ENTRY, WAKE, 3, power=True)

    def test_bl31_reports(self):
        report = md.firmware_report(
            'peri_req: 26m[0] 0x00000001 (private); hw_cg: '
            'vcore[0] 0x00000010 (ufs0), vcore[1] 0x00000200 (sspm), '
            '26m[2] 0x00000004 (ufspll)')
        self.assertEqual(report, ['entry_peri_req reported 26m',
                                  'entry_hw_cg reported vcore,26m',
                                  'entry_emi0_note absent'])
        for item in ('not supported' + md.EMI_NOTE,
                     'vcore[1] 0x00000020 (emi0)',
                     'vcore[0] 0x00000010 (md1)', '26m[2] 0x00000004 (mmpll)',
                     'vcore[0] 0x00000000 ()', 'unrecognized'):
            with self.assertRaises(ValueError):
                md.firmware_report('peri_req: nothing blocking; hw_cg: ' + item)

    def test_unpaired_or_corrupt_gate_logs(self):
        lines = self.gate_history()
        log = '\n'.join(lines)
        for bad in ('', log + '\nextra', '\n'.join(lines[:-1]),
                    '\n'.join(lines[1::-1] + lines[2:]),
                    log.replace('20.000', '20.001', 1),
                    log.replace('50%', '51%', 1),
                    log.replace('md(26m)', 'none', 1),
                    log.replace('vcore,vrf18', 'vcore', 1),
                    log.replace('ddren ffffffff', 'ddren 00000000', 1),
                    log.replace('cg2 open', 'cg1 open', 1),
                    log.replace('counted 00001000', 'counted 00000000', 1),
                    log.replace('busy 26m-mask', 'truncated', 1)):
            with patch.object(md.subprocess, 'run') as read, \
                    self.assertRaises(ValueError):
                read.return_value.stdout = bad
                md.clock_gates(ENTRY, WAKE, 3)

    def test_unavailable_gate_history(self):
        report = md.subprocess.CompletedProcess([], 0, 'seq 3')
        failure = OSError('private details')
        with patch.object(md, 'counts', return_value=(3, 0, 3)), \
                patch.object(md.subprocess, 'run',
                             side_effect=[report, failure]), \
                self.assertRaisesRegex(md.Incomplete, '^clock gate history$'):
            md.last_platform(3, gates=True)


class PowerReportTest(unittest.TestCase):
    def test_split_md_votes(self):
        report = '\n'.join(md.constraints(ENTRY, WAKE, 3))
        self.assertIn('entry_spm_honours md(vcore,vrf18)\n', report)
        self.assertIn('entry_spm_masked md(apsrc,ddren,emi,infra,26m,26m1)',
                      report)
        self.assertIn('wake_spm_honours md(26m)\n', report)
        self.assertIn('block=0x1 cg0 entered 0', report)
        self.assertNotIn('0x00000000', report)
        votes = md.votes(snapshot(0, 0, 'ccif(apsrc)', 'ccif(apsrc)'), 'wake')
        self.assertEqual(votes, ['wake_spm_honours ccif(apsrc)',
                                 'wake_spm_masked ccif(apsrc)'])

    def test_honoured_clients_at_each_boundary(self):
        extra = [(4, 0x30, 0x30), (11, 1 << 18, 1 << 18)]
        text = 'cg_check(26m,vcore) md(26m,26m1,vcore) sspm(26m)'
        entry = snapshot(0xe0, 0xe0, text, 'none', extra=extra)
        entry += ENTRY[ENTRY.index('requests md'):]
        report = md.constraints(entry, WAKE, 3)
        self.assertIn('entry_clients_26m cg_check,md,sspm', report)
        self.assertIn('entry_clients_26m1 md', report)
        self.assertIn('entry_clients_vcore cg_check,md', report)
        self.assertIn('wake_clients_26m md', report)
        self.assertIn('wake_clients_vcore none', report)
        self.assertIn('wake_clients_26m1 none', report)
        for bad in (entry.replace(' sspm(26m)', ''),
                    entry.replace('sspm(26m)', 'ufs(26m)'),
                    entry.replace('cg_check(26m,vcore)', 'cg_check(26m)'),
                    entry.replace('sspm(26m)', 'sspm(26m,26m)')):
            with self.assertRaises(ValueError):
                md.constraints(bad, WAKE, 3)

    def test_multi_channel_masks_do_not_cancel_whole_requesters(self):
        # Two CCIF channels and two DPM channels disagree on their masks.
        extra = [(3, 0x801, 0x800), (6, 0x9, 0x1)]
        text = 'ccif(26m) dpm(vcore)'
        record = snapshot(0, 0, text, text, extra=extra)
        self.assertEqual(len(md.votes(record, 'entry')), 2)
        for label in ('spm_masked', 'spm_honours'):
            bad = record.replace(label + ' ' + text, label + ' none')
            with self.assertRaises(ValueError):
                md.votes(bad, 'entry')

    def test_separate_clock_signals_and_masked_ufs(self):
        extra = [(4, 1 << 13, 1 << 13), (12, 1, 0)]
        entry = snapshot(0x40, 0x40, 'conn(26mb) md(26m1)', 'ufs(26m)',
                         extra=extra)
        entry += ENTRY[ENTRY.index('requests md'):]
        report = md.constraints(entry, WAKE, 3)
        self.assertIn('entry_clients_26m none', report)
        self.assertIn('entry_clients_26m1 md', report)
        self.assertIn('entry_clients_26mb conn', report)
        with self.assertRaises(ValueError):
            md.constraints(entry.replace('conn(26mb)', 'conn(26m)'), WAKE, 3)

    def test_invalid_evidence(self):
        for bad in (
            ENTRY.replace('seq 3', 'seq 4'),
            ENTRY.replace('sw=1', 'sw=2'),
            ENTRY.replace('md(vcore,vrf18)', 'md(vcore)'),
            ENTRY.replace('emi,infra,26m,26m1)', 'emi,infra)'),
            ENTRY.replace('0x00000000 ', '', 1),
            ENTRY.replace('0xef000000', '0x00000000'),
            ENTRY.replace('0x80000000', '0xff000000'),
            ENTRY + 'spm_masked none\n',
            ENTRY + 'vcore\n',
        ):
            with self.assertRaises(ValueError):
                md.constraints(bad, WAKE, 3)
        for bad in (WAKE.replace('seq 3', 'seq 4'),
                    WAKE.replace('entered 1', 'entered -1')):
            with self.assertRaises(ValueError):
                md.constraints(ENTRY, bad, 3)

    def test_firmware_stats(self):
        with patch.object(md, 'LPM') as lpm:
            lpm.__truediv__.return_value.read_text.side_effect = [
                STAT, STAT.replace('1 1.092', '2 11.092'),
                STAT.replace('16.301', '16.3'), STAT + '26m 2 4.200\n']
            start, end = md.statistics(), md.statistics()
            self.assertIn('suspend_26m count_delta 1 ms_delta 10000',
                          md.deltas(start, end))
            with self.assertRaises(ValueError):
                md.deltas(end, start)
            for _ in range(2):
                with self.assertRaises(ValueError):
                    md.statistics()

    def test_passive_interval(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for key, data in [('last_entry', ENTRY), ('last_wake', WAKE),
                              ('suspend_stat', STAT),
                              ('fsm', READY.replace('ready', 'lk-owned'))]:
                (root / key).write_text(data)
            end = (3, 0, 3)
            with patch.object(md, 'LPM', root), \
                    patch.object(md, 'FSM', root / 'fsm'), \
                    patch.object(md, 'counts', side_effect=[(2, 0, 2)] * 2
                                 + [end] * 3):
                report = md.observe()
            self.assertIn('md_state lk-owned md_sleep_ms unavailable', report)
            self.assertIn('26m_off_ticks 327680 (50.00%)', report)
            self.assertNotIn('private', report)


class SleepTest(unittest.TestCase):
    def setUp(self):
        self.after = md.parse(READY)
        self.before = replace(self.after, suspends=4, wakes=1)

    def test_data_minimization(self):
        text = md.compare(self.before, self.after)
        self.assertIn('md_sleep_ms 16789', text)
        self.assertIn('ccif_wakes 1', text)
        self.assertIn('ccif_request released', text)
        self.assertNotIn('ccif_clock', text)
        self.assertNotIn('private', text)

    def test_inactive_does_not_repeat_stale_results(self):
        for state in ('lk-owned', 'stopped'):
            snap = replace(self.after, state=state)
            self.assertEqual(md.compare(snap, snap),
                             f'md_state {state} md_sleep_ms unavailable')

    def test_held_request_invalidates_inactive_pair(self):
        for state in ('lk-owned', 'stopped'):
            snap = replace(self.after, state=state, request='held')
            with self.assertRaisesRegex(ValueError, 'request held'):
                md.compare(snap, snap)

    def test_missing_update(self):
        for status in ('yes', 'no', 'unknown'):
            snap = replace(self.after, slept=status, elapsed=0)
            self.assertIn('md_sleep_ms unavailable',
                          md.compare(self.before, snap))

    def test_unreliable_input(self):
        for data in (READY + READY, READY + 'busy: incomplete\n',
                     READY.replace('wakeup enabled', 'wakeup DISABLED'),
                     READY.replace('ready', 'failed')):
            with self.assertRaises(ValueError):
                md.parse(data)
        for changes in (dict(state='stopped'), dict(exceptions=1),
                        dict(wakes=3), dict(wakes=0), dict(suspends=6)):
            with self.assertRaises(ValueError):
                md.compare(self.before, replace(self.after, **changes))
        with self.assertRaises(ValueError):
            md.compare(replace(self.before, request='held'),
                       replace(self.after, request='held'))

    def test_pairing(self):
        start, end = (2, 0, 2), (3, 0, 3)
        for final in (end, (4, 0, 4)):
            with patch.object(md, 'counts', side_effect=[
                    start, start, end, end, final]), \
                    patch.object(md, 'LPM') as lpm, \
                    patch.object(md, 'FSM') as fsm, \
                    patch.object(md.subprocess, 'run') as reader:
                lpm.__truediv__.return_value.read_text.side_effect = [
                    STAT, ENTRY, WAKE, STAT]
                fsm.read_text.side_effect = [
                    READY.replace('5 suspends', '4 suspends'), READY]
                reader.return_value.stdout = 'seq 3 bl31_path suspend\n'
                if final == end:
                    self.assertIn('md_sleep_ms 16789', md.observe())
                else:
                    with self.assertRaises(ValueError):
                        md.observe()
                self.assertEqual(reader.call_args.args[0][-1], '3')


if __name__ == '__main__':
    unittest.main()
