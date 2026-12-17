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

    def test_captions_keep_digits(self):
        timed = [[0, .1, 'one'], [.1, .2, 'hundred'], [.2, .3, 'and'], [.3, .5, 'sixty-four'], [.5, .7, 'projects']]
        self.assertEqual(voice.unspell(timed, voice.spell('164 projects')[1]), [[0, .5, '164'], [.5, .7, 'projects']])


if __name__ == '__main__':
    unittest.main()
