"""Build private speaker-only profiles from Serlk's pinned UCM files."""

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


def pinned(source: Path, name: str) -> list[str]:
    path = source / name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'expected a regular file for {name}')
    data = path.read_bytes()
    if sha256(data).hexdigest() != SOURCES[name]:
        raise ValueError(f'unexpected upstream revision for {name}')
    return data.decode('utf-8').splitlines()


def render(source: Path, level: int) -> dict[str, str]:
    """Keep only stereo media DL1 and leave the amplifier off by default."""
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
    switch = 'on' if level else 'off'
    return {
        'Titan2.conf': notice + f'''# Titan 2 media output only. Debian 13 ALSA card driver Titan2.
Syntax 6

SectionUseCase."HiFi" {{
    File "/Titan2/HiFi.conf"
    Comment "Media playback"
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
        {on[1]}
    ]
    DisableSequence [
        {off[1]}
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
''',
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--level', type=int, choices=LEVELS, default=0,
                        help='0 for discovery (default), 1023 is full gain')
    args = parser.parse_args()
    profiles = render(args.source, args.level)
    args.output.mkdir(mode=0o700)
    for name, text in profiles.items():
        with (args.output / name).open('x', encoding='utf-8') as f:
            f.write(text)


if __name__ == '__main__':
    main()
