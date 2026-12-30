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
