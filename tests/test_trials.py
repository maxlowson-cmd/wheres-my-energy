"""social/trials.py with a made-up Instagram and relay: which Reels Max hears about when a trial passes 500 views."""
import contextlib, io, os, pathlib, sys, time, unittest, unittest.mock

os.environ.setdefault('SOCIAL_KEY', 'test')
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'social'))
import trials

NOW = time.time()


def reel(media_id, views, ago_days=1, type_='reel|story|subj:regions|slot:pm', posted=None):
    return {'media_id': media_id, 'type': type_, 'caption': f'Reel {media_id}\nmore words', 'posted': (posted or NOW - ago_days * 86400) * 1000, 'views': views}


class FakeAgent:
    def __init__(self, history, refuse=()):
        self.history, self.refuse, self.sent, self.asked = history, set(refuse), [], []

    def graph(self, path, method='GET', **p):
        media_id = path.strip('/').split('/')[0]
        self.asked.append(media_id)
        if media_id in self.refuse:
            return 400, {'error': {'message': 'no insights'}}
        if 'is_shared_to_feed' in p.get('fields', ''):
            return 200, {'is_shared_to_feed': media_id in getattr(self, 'shared', ()), 'thumbnail_url': f'https://cdn.example/{media_id}.jpg'}
        if path.endswith('/insights'):
            views = next(r['views'] for r in self.history if r['media_id'] == media_id)
            return 200, {'data': [{'name': 'views', 'values': [{'value': views}]}]}
        return 200, {'permalink': f'https://www.instagram.com/reel/{media_id}/'}

    def relay(self, op, **b):
        if op == 'history':
            return {'posts': self.history}
        if op == 'trial_story':  # the relay's mark: each Reel's Story once
            marks = self.__dict__.setdefault('marks', set())
            self.sent.append((op, b))
            if b.get('undo'):
                marks.discard(b['id'])
                return {'undone': True}
            first = b['id'] not in marks
            marks.add(b['id'])
            return {'first': first}
        self.sent.append((op, b))
        return {'sent': len(b.get('reels', []))}

    short = staticmethod(lambda t, n: t[:n])


def run(a, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = trials.check(a, a.relay('history')['posts'], now=NOW, **kw)
    return got, out.getvalue()


class TrialReels(unittest.TestCase):
    def test_a_trial_past_500_views_goes_to_the_relay_with_its_link(self):
        a = FakeAgent([reel('1001', 1436), reel('1002', 499)])
        got, _ = run(a)
        self.assertEqual(a.sent, [('trial_views', {'reels': [{'id': '1001', 'link': 'https://www.instagram.com/reel/1001/', 'title': 'Reel 1001', 'views': 1436}], 'min': 500})])
        self.assertEqual([r['id'] for r in got], ['1001'])

    def test_only_this_weeks_trial_reels_are_checked(self):
        a = FakeAgent([
            reel('2001', 900, type_='reel|story|subj:regions|story:freepower|trial:0'),  # a follow-up went to everyone
            reel('2002', 900, type_='picture|album|subj:batteries'),  # not a Reel
            reel('2003', 900, ago_days=8),  # had its week
            reel('2004', 900, posted=trials.SINCE - 3600),  # before Instagram took trials: it went to everyone
            reel('2005', 900),
        ])
        run(a)
        self.assertEqual(set(a.asked), {'2005'})
        self.assertEqual([r['id'] for r in a.sent[0][1]['reels']], ['2005'])

    def test_nothing_to_tell_sends_nothing(self):
        a = FakeAgent([reel('3001', 120)])
        self.assertEqual(run(a)[0], [])
        self.assertEqual(a.sent, [])

    def test_a_reel_instagram_wont_count_is_skipped(self):
        a = FakeAgent([reel('4001', 800), reel('4002', 800)], refuse={'4001'})
        run(a)
        self.assertEqual([r['id'] for r in a.sent[0][1]['reels']], ['4002'])

    def test_a_dry_run_tells_nobody(self):
        a = FakeAgent([reel('5001', 2000)])
        got, _ = run(a, dry=True)
        self.assertEqual((len(got), a.sent), (1, []))

    def test_the_public_log_shows_no_view_counts(self):
        a = FakeAgent([reel('6001', 4321), reel('6002', 765)])
        _, log = run(a)
        self.assertNotIn('4321', log)
        self.assertNotIn('765', log)
        self.assertEqual(log.strip(), '2 trial reels checked')

    def test_a_dry_run_shows_what_might_change_on_a_share_without_counts(self):  # Max, 29 Dec: a Story when he shares one
        a = FakeAgent([reel('7001', 4321)])
        a.on_profile = lambda: {'7001'}
        _, log = run(a, dry=True)
        self.assertIn('| listed True |', log)
        self.assertNotIn('4321', log)



class SharedReelStory(unittest.TestCase):
    """Max, 29 Dec 2026: sharing a trial Reel to everyone posts no Story, so one goes out by itself."""
    def agent(self, reels, shared):
        a = FakeAgent(reels)
        a.shared, a.uploads, a.stories = set(shared), [], []
        a.upload = lambda name, data: (a.uploads.append(name) or (f'https://relay.example/{name}.jpg', len(data)))
        a.publish = lambda url, story=False: a.stories.append((url, story))
        return a

    def run_with(self, a, dry=False, fail=False):
        def get(url):
            if fail:
                raise OSError('cdn down')
            return url.encode()
        with unittest.mock.patch.object(trials, 'fetch', get), unittest.mock.patch.object(trials, 'STORY_SINCE', 0), \
                unittest.mock.patch('cover.reel_story', lambda raw: b'jpeg:' + raw), contextlib.redirect_stdout(io.StringIO()):
            trials.check(a, a.history, now=NOW, dry=dry)

    def test_a_shared_trial_reel_gets_one_story_however_often_it_is_checked(self):
        a = self.agent([reel('8001', 120), reel('8002', 120)], shared={'8001'})
        self.run_with(a)
        self.run_with(a)
        self.assertEqual(len(a.stories), 1)
        self.assertTrue(a.stories[0][1], 'posted as a Story')
        self.assertTrue(a.uploads[0].endswith('-shared-8001'))
        self.assertIn(('telegram', {'text': 'Story posted for a Reel now shown to everyone: Reel 8001'}), a.sent)

    def test_a_reel_still_in_its_trial_gets_none(self):
        a = self.agent([reel('8101', 900)], shared=())
        self.run_with(a)
        self.assertEqual(a.stories, [])

    def test_a_reel_posted_before_the_story_existed_gets_none(self):
        a = self.agent([reel('8201', 120)], shared={'8201'})
        with contextlib.redirect_stdout(io.StringIO()):
            trials.check(a, a.history, now=NOW)  # STORY_SINCE as it is
        self.assertEqual(a.stories, [])

    def test_a_failed_story_takes_its_mark_off_so_the_next_run_tries_again(self):
        a = self.agent([reel('8301', 120)], shared={'8301'})
        self.run_with(a, fail=True)
        self.assertEqual(a.stories, [])
        self.run_with(a)
        self.assertEqual(len(a.stories), 1)

    def test_a_dry_run_only_uploads_a_draft_of_the_newest(self):
        a = self.agent([reel('8401', 120, ago_days=2), reel('8402', 120, ago_days=1)], shared={'8401', '8402'})
        self.run_with(a, dry=True)
        self.assertEqual((a.stories, len(a.uploads)), ([], 1))
        self.assertIn('-shared-draft-8402', a.uploads[0])
        self.assertFalse([op for op, _ in a.sent if op in ('trial_story', 'telegram')])

    def test_the_story_is_the_reels_own_cover_full_screen(self):  # Max: "make it the cover photos you used previously"
        import cover
        from PIL import Image
        made = Image.open(io.BytesIO(cover.make('A test headline for the cover', None, 'wind')))
        small = io.BytesIO()
        made.resize((720, 1280)).save(small, 'JPEG')  # Instagram may hand back a smaller copy
        out = Image.open(io.BytesIO(cover.reel_story(small.getvalue())))
        self.assertEqual(out.size, (1080, 1920))
        self.assertLess(sum(abs(a - b) for a, b in zip(out.resize((9, 16)).convert('L').getdata(), made.resize((9, 16)).convert('L').getdata())) / 144, 12, 'the same picture, not a frame around it')


if __name__ == '__main__':
    unittest.main()
