"""Picture posts written by hand and asked for by name (POST_IDEA): the slides and caption are fixed, so the draft the owner
checks is exactly what goes out. First one: the data centre queue (Max, 24 Dec 2026). Nothing here touches the network.
"""
import json, os, pathlib, re, sys, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'social'))
os.environ.setdefault('SOCIAL_KEY', 'test-key')
os.environ.pop('DRY_RUN', None)

import agent
import extras

NAME = re.compile(r'^[a-z0-9-]{4,40}$')  # the relay's rule for stored names (worker.js)
SITES = json.loads((ROOT / 'data' / 'data_centres.json').read_text(encoding='utf8'))['projects']


def queue_post():
    with mock.patch.dict(os.environ, {'POST_IDEA': 'dc-queue'}):
        return extras.data_centre_queue(None)


class DataCentreQueue(unittest.TestCase):
    def test_only_made_when_asked_for(self):
        with mock.patch.dict(os.environ, {'POST_IDEA': ''}):
            self.assertEqual(extras.data_centre_queue(None), [])
        self.assertEqual(len(queue_post()), 1)

    def test_every_public_site_is_a_dot_in_its_stage_colour(self):  # places go on the map, the same colours as our data centres page
        first = queue_post()[0]['slides'][0]
        self.assertEqual(first['art'], 'map')
        self.assertEqual(len(first['dots']), len(SITES))
        colours = {stage: colour for stage, colour, _ in extras.DC_STAGES}
        self.assertEqual({c for _, c in first['dots']}, {colours[s['stage']] for s in SITES})
        self.assertEqual(first['dots'][-1][1], colours['building'], 'sites being built are drawn last, on top')
        self.assertEqual([label for _, label in first['chips']], ['Being built', 'Approved', 'Planning', 'Proposed'])

    def test_words_are_sourced_calm_and_send_people_to_the_map(self):
        post = queue_post()[0]
        words = post['caption'] + ' '.join(s.get('big', '') + s.get('sub', '') + s.get('text', '') + s.get('note', '') for s in post['slides'])
        for fact in ('373', '75.8 GW', '2%', '2030', f'{len(SITES)} planned data centres'):
            self.assertIn(fact, words)
        self.assertNotRegex(words, r'(?i)ofgem|neso|elexon|desnz|government|scandal|rip-off', 'no source names (except the map licence) and no blame')
        self.assertIn('CC BY-SA 4.0', post['caption'], 'the map data is share-alike, so the post credits it')
        self.assertIn('wheresmyenergyfrom.co.uk/data-centres', post['caption'])
        self.assertTrue(post['caption'].split('\n\n')[2].endswith('?'), 'ends on a question that invites ideas')


class ReadyPost(unittest.TestCase):
    def run_post(self, dry):
        page, calls, published = mock.MagicMock(), [], []
        page.evaluate.side_effect = lambda js, arg=None: 'data:image/jpeg;base64,AAAA' if 'image' in js else None
        with mock.patch.dict(os.environ, {'POST_IDEA': 'dc-queue'}), mock.patch.object(agent, 'DRY', dry), \
                mock.patch.object(agent, 'upload', side_effect=lambda name, data: (calls.append(('upload', name)) or (f'{agent.RELAY}/social/img/{name}.jpg', 3))), \
                mock.patch.object(agent, 'publish_album', side_effect=lambda urls, caption: published.append((urls, caption)) or 'media1'), \
                mock.patch.object(agent, 'relay_soft', side_effect=lambda op, **b: calls.append((op, b))):
            ok = agent.ready_post(page, queue_post(), '2026-12-24', 'x0915')
        return ok, calls, published

    def test_a_test_uploads_the_slides_and_posts_nothing(self):
        ok, calls, published = self.run_post(dry=True)
        self.assertTrue(ok)
        names = [c[1] for c in calls if c[0] == 'upload']
        self.assertEqual(len(names), 2)
        for n in names:
            self.assertRegex(n, NAME)
        self.assertEqual(published, [])
        self.assertNotIn('log', [c[0] for c in calls])

    def test_posts_exactly_the_written_caption_and_logs_its_own_slot(self):
        ok, calls, published = self.run_post(dry=False)
        self.assertTrue(ok)
        urls, caption = published[0]
        self.assertEqual(len(urls), 2)
        self.assertEqual(caption, queue_post()[0]['caption'])
        logged = next(c[1] for c in calls if c[0] == 'log')
        self.assertEqual(logged['type'], 'dc-queue|album|ready|look:sunrise|subj:datacentres|slot:x0915')

    def test_every_slide_wears_the_posts_look(self):  # Max, 25 Dec: "Do you think the feed looks quite dark?"
        page = mock.MagicMock()
        page.evaluate.side_effect = lambda js, arg=None: 'data:image/jpeg;base64,AAAA' if 'image' in js else None
        with mock.patch.dict(os.environ, {'POST_IDEA': 'dc-queue'}), mock.patch.object(agent, 'DRY', True), \
                mock.patch.object(agent, 'upload', side_effect=lambda name, data: (f'{agent.RELAY}/social/img/{name}.jpg', 3)):
            agent.ready_post(page, queue_post(), '2026-12-24', 'x0915', [{'type': 'demand-years|album|chart|slot:am'}])
        looks = [c.args[1][2] for c in page.evaluate.call_args_list if 'WMESocial.image' in c.args[0]]
        self.assertEqual(looks, [{'style': 'light'}] * 2)

    def test_an_unknown_name_posts_nothing(self):
        with mock.patch.dict(os.environ, {'POST_IDEA': 'nothing-like-this'}), mock.patch.object(agent, 'upload') as up:
            self.assertFalse(agent.ready_post(mock.MagicMock(), queue_post(), '2026-12-24', 'x0915'))
        up.assert_not_called()


class FeedLooks(unittest.TestCase):  # Max, 25 Dec: the grid was all dark tiles
    def test_picture_posts_take_turns_and_reels_dont_count(self):
        history = []
        seen = []
        for n in range(6):
            seen.append(agent.feed_look(history))
            history += [{'type': f'post{n}|album|chart|slot:am'}, {'type': 'reel|story|slot:noon'}, {'type': 'reel|news|slot:pm'}]
        self.assertEqual(seen, ['sunrise', 'light', 'dark'] * 2)

    def test_a_test_can_ask_for_a_look(self):
        with mock.patch.dict(os.environ, {'REEL_STYLE': 'light'}):
            with mock.patch.object(agent, 'DRY', True):
                self.assertEqual(agent.feed_look([]), 'light')
            with mock.patch.object(agent, 'DRY', False):
                self.assertEqual(agent.feed_look([]), 'sunrise', 'a live post always takes its turn')



class Explainers(unittest.TestCase):  # found while drafting the brighter look, 25 Dec: the first explainer still broke two of Max's rules
    def test_no_kettles_and_no_asking_for_a_postcode(self):
        for e in agent.EXPLAINERS:
            words = json.dumps(e).lower()
            self.assertNotIn('kettle', words, e.get('kicker'))  # Max, 13 Dec: "is there a reason you keep talking about kettles?"
            self.assertNotIn('postcode', words, e.get('kicker'))  # Max, 13 Dec: say "search your area", it felt like finding out where people live


if __name__ == '__main__':
    unittest.main()
