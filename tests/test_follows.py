"""follow_check.py on a made-up Instagram download, in both list shapes Instagram has used."""
import json, pathlib, sys, tempfile, unittest, zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'tools'))
import follow_check

DAY = 86400
STOP = 1796515200  # 2026-12-06 00:00 UTC


def entry(name, when, title=False):
    data = {'href': f'https://www.instagram.com/{name}', 'timestamp': when}
    return {'title': name, 'string_list_data': [data]} if title else {'string_list_data': [{**data, 'value': name}]}


class FollowCheck(unittest.TestCase):
    def download(self, folder):
        base = pathlib.Path(folder) / 'connections' / 'followers_and_following'
        base.mkdir(parents=True)
        followers = [entry('amy', STOP - 9 * DAY), entry('bob', STOP - 3 * DAY), entry('cat', STOP + DAY), entry('Dan', STOP + 2 * DAY)]
        following = {'relationships_following': [entry('amy', STOP - 10 * DAY, True), entry('bob', STOP - 10 * DAY, True), entry('eve', STOP - 10 * DAY, True)]}
        (base / 'followers_1.json').write_text(json.dumps(followers))
        (base / 'following.json').write_text(json.dumps(following))
        return base.parent.parent

    def test_counts_from_folder_and_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.download(tmp)
            counts, lonely, recent = follow_check.check(root, '2026-12-06')
            self.assertEqual((counts['followers'], counts['following'], counts['mutual']), (4, 3, 2))
            self.assertEqual(lonely, ['cat', 'dan'])
            self.assertEqual(counts['not_followed_back_since'], 2)
            self.assertEqual(counts['day'], '2026-12-08')
            zipped = pathlib.Path(tmp) / 'dl.zip'
            with zipfile.ZipFile(zipped, 'w') as z:
                for p in root.rglob('*.json'):
                    z.write(p, p.relative_to(root).as_posix())
            self.assertEqual(follow_check.check(zipped, '2026-12-06')[0], counts)

    def test_save_keeps_counts_not_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.download(tmp)
            out = pathlib.Path(tmp) / 'follows.json'
            out.write_text(json.dumps({'baseline': {'day': '2026-12-06', 'followers': 68, 'following': None}}))
            follow_check.main([str(root), '--save', str(out)])
            follow_check.main([str(root), '--save', str(out)])  # same download twice: one entry
            saved = json.loads(out.read_text())
            self.assertEqual(saved['baseline']['followers'], 68)
            self.assertEqual(len(saved['checks']), 1)
            self.assertNotIn('cat', out.read_text())


if __name__ == '__main__':
    unittest.main()
