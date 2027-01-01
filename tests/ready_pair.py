"""Exercise real FS/RPC servers during the simulated firmware's HS2 wait."""

from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import pty
import runpy
import select
import subprocess
import sys
import tty

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'tools')]

from modem_ready import exchange, require  # noqa: E402
import titan2_ready as ready  # noqa: E402


@contextmanager
def port():
    master, slave = pty.openpty()
    try:
        tty.setraw(slave)
        yield master, os.ttyname(slave)
    finally:
        os.close(master)
        os.close(slave)


def transfers(left, right, root, reference):
    fs = runpy.run_path('tools/ccci-fsd/tests/test_replay.py')
    rpc = runpy.run_path('tools/ccci-rpcd/tests/test_replay.py')
    item = 'NVRAM/NVD_DATA/D2A0_007'
    target = (root / 'ro/nvdata/md' / item).read_bytes()
    require(len(target) == 2432 and len(reference) == 256, 'fixture sizes')
    for name, args, result in (
        ('GET_DRIVE', (4, 1, 0), (ord('Z'),)),
        ('OPEN', (fs['path']('Z:/' + item), fs['O_RDONLY']), (1,)),
        ('READ', (1, len(target)), (0, len(target), target)),
        ('CLOSE', (1,), (0,)),
    ):
        exchange(left, fs['req'](fs[name], *args), fs['stream'](*result))
    for seq, operation, code in (
        (1, rpc['drdi_init'](1, [(0, 256)]), 3),
        (2, rpc['drdi_copy'](2, [(0, 0, 256)]), 255),
    ):
        exchange(right, rpc['req'](rpc['OP_DRDI'], operation),
                 rpc['stream'](0, rpc['status'](0, seq, code)))
    require(Path('window').read_bytes() == reference + bytes(65536 - 256),
            'DRDI payload or bounds')


class Replay:
    """Only transitions from the C fixture drive this synthetic debugfs."""

    def __init__(self, proc, handle):
        self.proc = proc
        self.checked = Path(proc.args[0]).name == 'checked'
        self.handle = handle
        self.commands = []
        self.exchanged = False
        self.step('lk-owned')

    def receive(self):
        pipe = self.proc.stdout
        require(select.select([pipe], [], [], 5)[0], 'FSM timeout')
        return pipe.readline(64).strip()

    def step(self, expected):
        require(self.receive() == expected.encode(), 'unexpected FSM step')
        self.phase = expected

    def send(self, command):
        self.commands.append(command)
        self.proc.stdin.write(command.encode() + b'\n')
        self.proc.stdin.flush()

    def start_guarded(self):
        self.send('start')
        event = self.receive()
        if event == b'wait-hs2':
            self.handle()
            self.exchanged = True
            self.send('helpers-ok')
            event = self.receive()
        if event == b'start-failed':
            raise ValueError('start failed')
        require(event == b'ready' and self.exchanged, 'unguarded ready')
        self.phase = 'ready'

    def suspend_once(self):
        self.send('suspend')
        event = self.receive()
        if event == b'suspend-failed':
            raise ValueError('suspend failed')
        require(event == b'resumed 1', 'suspend count')
        self.phase = 'resumed'
        empty = ' 0x00000000' * 13
        tags = (f'seq 1\nreq_sta{empty}\nsrc_mask{empty}\n'
                'spm_honours none\nspm_masked none\n')
        return (tags, tags + 'bl31_path suspend\nabort_reason 0\n'
                'timer_out 655360\nslept_ms 20000\n26m_off_ticks 0\n'
                'vcore_off_ticks 0\ndeepest 0', 1)

    def fsm(self):
        initial = self.phase == 'lk-owned'
        count = int(self.phase == 'resumed')
        fields = ('state: lk-owned\n' if initial else
                  'state: ready\nhs1 features: 0:0x1\n'
                  'runtime answer: 0:0x1\nruntime data: 512 bytes\n')
        if initial:
            fields += ''.join('[ok]   ' + key + '\n' for key in ready.NEEDS)
        policy = ('terminal on exception: yes' if self.checked
                  else 'power off on exception: no')
        return (fields + f'exceptions while running: 0, {policy}\n'
                f'sleep: {count} suspends with the modem up, '
                '0 woken by CCIF0 (channels 0), wakeup enabled\n'
                'sleep: 0 CCIF0 raised at resume without TF-A naming it; '
                'modem at the last suspend: unknown; slept in the last AP '
                'sleep: unknown (0 ms); CCIF clock request released\n')

    def queues(self):
        hif = 'hif off\n' if self.phase == 'lk-owned' else 'hif on\n'
        return (hif if self.checked else '') + ''.join(
            f'/dev/ccci_{name}: open, rx {n} (queued 0, full 0) tx {n}\n'
            for name, n in (('fs', 4 * int(self.exchanged)),
                            ('rpc', 2 * int(self.exchanged))))


def run(exe, fault, root, image, reference):
    start = ['start']
    full = start + ['helpers-ok', 'suspend']
    expected = {
        'clean': (None, full),
        'rom': ('start failed', start),
        'hs1': ('start failed', start),
        'hs2': ('start failed', start),
        'release': ('start failed', full[:2]),
        'wake': ('suspend failed', full),
        'disarm': ('suspend failed', full),
        'lost': ('helper exited', full[:2]),
    }
    error, commands = expected[fault]
    Path('window').write_bytes(bytes(65536))
    with ExitStack() as stack:
        left, fs = stack.enter_context(port())
        right, rpc = stack.enter_context(port())
        pair = stack.enter_context(ready.services(
            root, image, fsd=Path('tools/ccci-fsd/t2-ccci-fsd'),
            rpcd=Path('rpc-test').resolve(), fs=fs, rpc=rpc))

        def handle():
            transfers(left, right, root, reference)
            if fault == 'lost':
                pair.rpc.terminate()
                pair.rpc.wait(timeout=3)

        with subprocess.Popen(
                [exe, 'clean' if fault == 'lost' else fault],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                bufsize=0) as proc:
            try:
                board = Replay(proc, handle)
                try:
                    report = ready.trial(board, pair)
                except ValueError as exc:
                    require(str(exc) == error, 'unexpected rejection')
                else:
                    require(not error and not report.deepest
                            and report.slept_ms == 20000, 'interval')
                require(board.commands == commands, 'command trace')
                if fault == 'lost':
                    proc.terminate()
                    # The other service must be reaped on a failed trial.
                    raise ValueError('intentional helper exit')
                require(proc.wait(timeout=5) == 0, 'C replay')
            finally:
                if proc.poll() is None:
                    proc.kill()


def build(kernel, strict, *, sanitize=True):
    import ccci_standby
    flags = (['-fsanitize=address,undefined', '-fno-sanitize-recover=all']
             if sanitize else [])
    exe = Path.cwd() / ('checked' if strict else 'upstream')
    source = ccci_standby.source(kernel, strict)
    subprocess.run([
        'cc', f'-DSTRICT={int(strict)}', '-DTINUX_PAIRED', '-std=gnu11',
        '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
        *flags,
        '-fno-omit-frame-pointer', '-x', 'c', '-o', exe, '-',
    ], input=(source + '\n' + (HERE / 'ready_pair.c').read_text()).encode(),
        check=True, timeout=45)
    return exe


def isolated():
    require(os.getuid() and os.uname().machine == 'aarch64'
            and os.listdir('/sys/class/net') == ['lo']
            and not list(Path('/dev').glob('ccci*')), 'offline guest only')


def replay(binary, checked):
    isolated()
    data = runpy.run_path('tools/ccci-rpcd/tests/test_replay.py')['DRDI']
    faults = ['clean']
    if checked:
        faults += ['rom', 'hs1', 'hs2', 'release', 'wake', 'disarm',
                   'lost']
    for failure in faults:
        try:
            run(binary, failure, Path('sandbox'), Path('container'),
                data[:256])
        except ValueError as exc:
            if failure != 'lost' or str(exc) != 'intentional helper exit':
                raise
        else:
            require(failure != 'lost', 'survived helper loss')
    print(binary.name, len(faults), 'paired FSM cases passed')


if __name__ == '__main__':
    isolated()
    for strict in (False, True):
        replay(build(Path(sys.argv[1]), strict), strict)
