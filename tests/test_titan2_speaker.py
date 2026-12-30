"""The private UCM source and physical handset are unnecessary here."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import titan2_speaker as speaker  # noqa: E402


class SpeakerTests(unittest.TestCase):
    def test_unknown_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            (source / 'Titan2.conf').write_bytes(b'unreviewed')
            with self.assertRaisesRegex(ValueError, 'revision'):
                speaker.render(source, 0)

    def test_unknown_level(self):
        for level in (-1, 1, 959, 1024, 2023):
            with self.subTest(level=level), self.assertRaisesRegex(
                    ValueError, 'profile'):
                speaker.render(Path('.'), level)

    def test_speaker_only(self):
        def links(value):
            return [f'''cset "name='I2SOUT4_CH{i} DL1_CH{i}' {value}"'''
                    for i in (1, 2)]

        master = ['# License', '# Credit', *links(0)]
        media = [*links(1), 'SectionDevice."Speaker" {',
                 'PlaybackPCM "hw:test,1"', '}',
                 'SectionDevice."Mic" {', 'CapturePCM "hw:test,2"', '}']
        for level in (0, 768, 896, 1023):
            with self.subTest(level=level), patch.object(
                    speaker, 'pinned', side_effect=[master, media]):
                files = speaker.render(Path('.'), level)
                self.assertEqual(set(files), set(speaker.SOURCES))
                self.assertTrue(all(t.startswith('# License\n# Credit\n')
                                    for t in files.values()))
                profile = files['HiFi.conf']
                self.assertEqual(profile.count('SectionDevice.'), 1)
                self.assertIn('PlaybackPCM "hw:test,1"', profile)
                self.assertNotIn('Capture', profile)
                self.assertNotIn('PlaybackVolume', profile)
                self.assertIn(f"Speaker Volume' {level}", profile)
                self.assertEqual("Speaker Switch' on" in profile, level > 0)
                for route in links(1):
                    self.assertLess(profile.index(route),
                                    profile.index('SectionDevice.'))
                for route in links(0):
                    self.assertIn(route, files['Titan2.conf'])
                    self.assertIn(route, profile)

    @staticmethod
    def microphones(mode, port=2):
        master = ['# License', '# Credit']
        media = []
        for channel in (1, 2):
            route = f"I2SOUT4_CH{channel} DL1_CH{channel}"
            master.append(f'''cset "name='{route}' 0"''')
            media.append(f'''cset "name='{route}' 1"''')
        media.extend([
            'SectionDevice."Speaker" {', 'PlaybackPCM "hw:test,1"', '}',
            'SectionDevice."Mic" {', 'EnableSequence [',
            '''cset "name='Main Mic Switch' on"''',
            ']', 'DisableSequence [',
            '''cset "name='Main Mic Switch' off"''',
            ']', 'Value {', f'CapturePCM "hw:${{CardId}},{port}"',
            'CaptureVolume "PGA1 Volume"', '}', '}',
            'SectionDevice."Headset" {', 'CapturePCM "hw:test,3"', '}',
        ])
        with patch.object(speaker, 'pinned', side_effect=[master, media]):
            return speaker.render(Path('.'), 768, input_mode=mode)['HiFi.conf']

    def test_probe_and_internal(self):
        plain = self.microphones('off')
        probe = self.microphones('probe')
        internal = self.microphones('internal')
        self.assertNotIn('UL0_', plain)
        self.assertNotIn("Mic Switch' on", probe)
        self.assertEqual(probe.count("Mic Switch' off"), 2)
        self.assertEqual(internal.count("Mic Switch' on"), 1)
        self.assertEqual(internal.count("Mic Switch' off"), 1)
        for profile in (probe, internal):
            self.assertEqual(profile.count('SectionDevice.'), 2)
            self.assertNotIn('Headset', profile)
            self.assertNotIn('CaptureVolume', profile)
            self.assertIn('CaptureChannels 2', profile)
            self.assertIn('CapturePCM "hw:${CardId},2"', profile)
            verb, output, _ = profile.split('SectionDevice.')
            self.assertNotIn("Mic Switch' on", verb)
            for channel in (1, 2):
                key = f"UL0_CH{channel} ADDA_UL_CH{channel}'"
                self.assertLess(profile.index(key + ' 1'),
                                profile.index('SectionDevice.'))
                self.assertIn(key + ' 0', profile)
            expected = plain.split('SectionDevice.')[1].rstrip()
            self.assertEqual(output.rstrip(), expected)

    def test_bad_capture_request(self):
        with self.assertRaisesRegex(ValueError, 'input mode'):
            self.microphones('invalid')
        with self.assertRaisesRegex(ValueError, 'capture PCM'):
            self.microphones('internal', 4)
