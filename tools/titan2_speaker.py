"""Build private Titan 2 media profiles from Serlk's pinned UCM files."""

import argparse
from hashlib import sha256
from pathlib import Path

# Serlk/titan2-tools d3f83853, tools/ucm/Titan2. Keep GPL notices on
# the adapted files. No input firmware, device probe or installation.
SOURCES = {
    'Titan2.conf':
        'a046d654728c13dcfada9706bacc2ac127ead324bd27bc3668c57bdec320bcd0',
    'HiFi.conf':
        '164c167e5a8bbb9e50aa91e2859d021715a9b17d411bd74a6d5d1807f5fc2d1b',
}
LEVELS = (0, 768, 896, 1023)
INPUT_MODES = ('off', 'probe', 'internal')


def microphone(media: list[str], mode: str) -> tuple[str, str, str]:
    """Expose the stereo UL0 path only when explicitly requested."""
    if mode == 'off':
        return '', '', ''
    if mode not in INPUT_MODES:
        raise ValueError('unknown input mode')

    section = media[media.index('SectionDevice."Mic" {'):]
    mic = [s.strip() for s in section[:section.index('}')]]
    pcm, = (line for line in mic if line.startswith('CapturePCM '))
    if pcm != 'CapturePCM "hw:${CardId},2"':
        raise ValueError('unexpected capture PCM')

    def sequence(name: str) -> str:
        start = mic.index(name + 'Sequence [') + 1
        lines = mic[start:mic.index(']', start)]
        if not lines or not all(s.startswith('cset ') for s in lines):
            raise ValueError('unexpected microphone sequence')
        return '\n        '.join(lines)

    # PipeWire can open the DPCM front end before activating a device.
    # Keep digital links in the verb, analog routing in the Mic device.
    on = '''
        cset "name='UL_SRC_MUX' 'AMIC'"
        cset "name='MISO0_MUX' 'UL1_CH1'"
        cset "name='MISO1_MUX' 'UL1_CH2'"
        cset "name='UL0_CH1 ADDA_UL_CH1' 1"
        cset "name='UL0_CH2 ADDA_UL_CH2' 1"'''
    off = '''
        cset "name='UL0_CH2 ADDA_UL_CH2' 0"
        cset "name='UL0_CH1 ADDA_UL_CH1' 0"'''
    disable = sequence('Disable')
    enable = disable if mode == 'probe' else sequence('Enable')
    device = f'''
SectionDevice."Mic" {{
    Comment "Internal microphones"
    EnableSequence [
        {enable}
    ]
    DisableSequence [
        {disable}
    ]
    Value {{
        {pcm}
        CaptureChannels 2
        CapturePriority 100
    }}
}}
'''
    return on, off, device


def pinned(source: Path, name: str) -> list[str]:
    path = source / name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'expected a regular file for {name}')
    data = path.read_bytes()
    if sha256(data).hexdigest() != SOURCES[name]:
        raise ValueError(f'unexpected upstream revision for {name}')
    return data.decode('utf-8').splitlines()


def render(source: Path, level: int, *,
           input_mode: str = 'off') -> dict[str, str]:
    """Preserve the speaker profile unless stereo UL0 was requested."""
    if level not in LEVELS:
        raise ValueError('unknown speaker profile')
    master = pinned(source, 'Titan2.conf')
    media = pinned(source, 'HiFi.conf')
    notice = '\n'.join(master[:2]) + '\n'
    notice += '# Tinux speaker-only adaptation of titan2-tools d3f83853.\n'
    off = [line.strip() for line in master if 'I2SOUT4_CH' in line
           and 'DL1_CH' in line]
    on = [line.strip() for line in media if 'I2SOUT4_CH' in line
          and 'DL1_CH' in line and line.endswith(' 1"')]
    speaker = media[media.index('SectionDevice."Speaker" {'):]
    pcm, = (s.strip() for s in speaker[:speaker.index('}')]
            if s.strip().startswith('PlaybackPCM '))
    if len(off) != 2 or len(on) != 2:
        raise ValueError('expected two DL1 routes')
    capture_on, capture_off, device = microphone(media, input_mode)
    switch = 'on' if level else 'off'
    description = 'Media playback'
    direction = 'output only'
    if device:
        direction = 'output and input'
        notice = notice.replace('speaker-only', 'media')
        description = 'Media playback and capture'
    return {
        'Titan2.conf': notice + f'''# Titan 2 media {direction}. Debian 13 ALSA card driver Titan2.
Syntax 6

SectionUseCase."HiFi" {{
    File "/Titan2/HiFi.conf"
    Comment "{description}"
}}

BootSequence [
    cset "name='Speaker Switch' off"
    {off[0]}
    {off[1]}
    cset "name='Speaker Volume' 0"
]
''',
        'HiFi.conf': notice + f'''# Open both I2S routes before the session manager opens the PCM.
SectionVerb {{
    EnableSequence [
        {on[0]}
        {on[1]}{capture_on}
    ]
    DisableSequence [
        {off[1]}{capture_off}
        {off[0]}
    ]
    Value {{
        TQ "HiFi"
    }}
}}

SectionDevice."Speaker" {{
    Comment "Internal speaker"
    EnableSequence [
        cset "name='Speaker Volume' {level}"
        cset "name='Speaker Switch' {switch}"
    ]
    DisableSequence [
        cset "name='Speaker Switch' off"
        cset "name='Speaker Volume' 0"
    ]
    Value {{
        {pcm}
        PlaybackChannels 2
        PlaybackPriority 100
    }}
}}
{device}''',
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--level', type=int, choices=LEVELS, default=0,
                        help='0 for discovery (default), 1023 is full gain')
    parser.add_argument('--input', choices=INPUT_MODES, default='off',
                        help='probe exposes UL0 with analog paths disconnected')
    args = parser.parse_args()
    profiles = render(args.source, args.level, input_mode=args.input)
    args.output.mkdir(mode=0o700)
    for name, text in profiles.items():
        with (args.output / name).open('x', encoding='utf-8') as f:
            f.write(text)


if __name__ == '__main__':
    main()
