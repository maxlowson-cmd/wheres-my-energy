"""Numbers are said as words (Max, 17 Dec: the voice read 164 as 'one six four'), while captions keep the digits."""
import pathlib, sys, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'social'))
import voice  # noqa: E402


class Numbers(unittest.TestCase):
    def test_said_as_words(self):
        for text, said in (('164 projects', 'one hundred and sixty-four projects'), ('2,800 megawatts', 'two thousand eight hundred megawatts'),
                           ('about 8.3 pence.', 'about eight point three pence.'), ('In 1956,', 'In nineteen fifty-six,'),
                           ('in 2003', 'in two thousand and three'), ('45%', 'forty-five percent'), ('the 1990s', 'the nineteen nineties'),
                           ('at 10:30 pm', 'at 10:30 pm'), ('22nd December', '22nd December')):
            self.assertEqual(voice.spell(text)[0], text if said is None else said)

    def test_wind_is_never_whined(self):  # Max, 2 Jan 2027: "you called it whined not wind"
        said, parts = voice.spell("So wind farms do best on the windiest days. Wind's down to 2%, and wind, like windows, is see-through.")
        self.assertEqual(said, "So winnd farms do best on the winndiest days. Winnd's down to two percent, and winnd, like windows, is see-through.")
        timed = [[n, n + 1, w] for n, w in enumerate(said.split())]
        self.assertIn('windiest', [w for _, _, w in voice.unspell(timed, parts)], 'the captions still spell it properly')

    def test_captions_keep_digits(self):
        timed = [[0, .1, 'one'], [.1, .2, 'hundred'], [.2, .3, 'and'], [.3, .5, 'sixty-four'], [.5, .7, 'projects']]
        self.assertEqual(voice.unspell(timed, voice.spell('164 projects')[1]), [[0, .5, '164'], [.5, .7, 'projects']])


class Voices(unittest.TestCase):  # Max, 22 Dec: "play around with different voices"
    def setUp(self):
        import os
        from unittest import mock
        self.env = mock.patch.dict(os.environ, {'ELEVENLABS_VOICE': '', 'SOCIAL_KEY': os.environ.get('SOCIAL_KEY', 'test')})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(voice.use, 'george')

    def test_new_voices_first_then_the_one_used_longest_ago(self):
        import agent
        self.assertEqual(agent.voice_turn([]), 'daniel', 'George read every Reel to 22 Dec, so new voices go first')
        rows = [{'type': 'reel|news|voice:daniel', 'posted': 3}, {'type': 'reel|footage|voice:alice', 'posted': 2}]
        self.assertEqual(agent.voice_turn(rows), 'lily')
        rows += [{'type': 'reel|x|voice:lily', 'posted': 4}, {'type': 'reel|x|voice:george', 'posted': 5}]
        self.assertEqual(agent.voice_turn(rows), 'alice')

    def test_every_voice_is_british(self):
        """Max, 24 Dec: "Make sure all reels have a British voice" (Charlie, an Australian voice, read one). These four are
        British in ElevenLabs' list of default voices, and the free fallback voice is British too."""
        import agent
        self.assertEqual(voice.VOICES, {'daniel': 'onwK4e9ZLuTAKqWW03F9', 'alice': 'Xb7hH8MSUJpSbSDYk0k2',
                                        'lily': 'pFZP5JQG7iQjIQuC4Bku', 'george': 'JBFqnCBsd6RMkjVDRZzb'})
        self.assertTrue(voice.PIPER_VOICE.startswith('en_GB-'))
        old = [{'type': 'reel|x|voice:charlie', 'posted': 1}] + [{'type': f'reel|x|voice:{n}', 'posted': 2 + i} for i, n in enumerate(voice.VOICES)]
        self.assertEqual(agent.voice_turn(old), 'daniel', 'a Reel Charlie read long ago never brings him back')

    def test_says_which_voice_read_the_reel(self):
        voice.use('alice')
        self.assertIsNone(voice.spoken_by())
        voice.SPOKE += ['eleven', 'piper']
        self.assertEqual(voice.spoken_by(), 'alice')
        voice.use('daniel')
        voice.SPOKE.append('piper')
        self.assertEqual(voice.spoken_by(), 'piper', 'every line fell back to the free voice')


if __name__ == '__main__':
    unittest.main()
