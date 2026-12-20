import json, pathlib, sys, tempfile, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import find_data_centres as f


def app(name, date, kind, state, lat, lon, desc='Erection of a data centre with substation', area='Hillingdon', address='Land at Foo Farm, Hayes'):
    return {'uid': name.split('/', 1)[1], 'name': name, 'area_name': area, 'start_date': date, 'app_type': kind, 'app_state': state,
            'address': address, 'postcode': None, 'description': desc, 'location_y': lat, 'location_x': lon,
            'link': 'https://www.planit.org.uk/planapplic/' + name, 'url': None}


A = app('Hillingdon/25/0001/OUT', '2025-03-01', 'Outline', 'Undecided', 51.5, -0.4)
B = app('Hillingdon/25/0002/CON', '2025-06-01', 'Conditions', 'Permitted', 51.5005, -0.4005, desc='Details of landscaping for the data centre')
X = app('Hillingdon/26/0003/FUL', '2026-11-01', 'Full', 'Undecided', 51.503, -0.402, address='Unit 9, Bar Lane, Hayes')


class Tool(unittest.TestCase):
    def test_keeps_proposals_not_mentions(self):
        noise = [app('Slough/1', '2025-01-01', 'Conditions', 'Permitted', 51.5, -0.6, desc='Discharge of condition 12 (drainage) of the data centre'),
                 app('Slough/2', '2025-01-01', 'Full', 'Permitted', 51.5, -0.6, desc='Installation of a telecom mast on the data centre roof'),
                 app('Slough/3', '2025-01-01', 'Full', 'Permitted', None, None)]
        self.assertEqual([r['name'] for r in f.proposals([A] + noise)], [A['name']])

    def test_sites_use_the_main_application(self):
        far = app('Hillingdon/25/0004/FUL', '2025-01-01', 'Full', 'Permitted', 51.55, -0.4)  # 5.5 km away
        other_council = app('Slough/25/0005/FUL', '2025-01-01', 'Full', 'Permitted', 51.5, -0.401, area='Slough')
        groups = f.sites([B, A, far, other_council])
        self.assertEqual(len(groups), 3)
        g = next(g for g in groups if g['main'] == A['uid'])
        # a later condition reads "Permitted", but the outline application itself is undecided
        self.assertEqual((g['state'], g['first'], g['latest'], g['address']), ('Undecided', '2025-03-01', '2025-06-01', A['address']))
        self.assertEqual(g['new'], [])

    def test_lists_applications_new_since_last_run(self):
        g, = f.sites([A, B, X], seen={A['name'], B['name']})
        self.assertEqual([n['ref'] for n in g['new']], [X['uid']])
        self.assertEqual(g['new'][0]['address'], X['address'])

    def test_matcher_needs_a_distinctive_word_beyond_400m(self):
        known = [{'name': 'Foo Park, Hayes', 'address': 'Foo Park, Silverdale Road, Hayes UB3', 'lat': 51.5, 'lon': -0.4},
                 {'name': 'Bar Works, Hayes', 'address': 'Bar Works, Hayes UB3', 'lat': 51.51, 'lon': -0.41}]
        find = f.matcher(known)
        self.assertEqual(find(51.502, -0.4), 'Foo Park, Hayes')  # 220 m
        self.assertEqual(find(51.4865, -0.4, 'Land off Silverdale Road'), 'Foo Park, Hayes')  # 1.5 km, a word only Foo Park uses
        self.assertIsNone(find(51.4865, -0.4, 'Land at Hayes'))  # both entries say Hayes, so it shows nothing
        self.assertIsNone(find(51.6, -0.4, 'Silverdale Road'))  # 11 km

    def test_runs_carry_what_was_seen(self):
        with tempfile.TemporaryDirectory() as d:
            here = pathlib.Path(d)
            (here / 'data').mkdir()
            (here / 'data' / 'data_centres.json').write_text(json.dumps({'projects': [
                {'name': 'Foo Farm, Hayes', 'address': 'Foo Farm, Hayes', 'lat': 51.5, 'lon': -0.4}]}))
            cand = here / 'data' / 'data_centre_candidates.json'

            def run(recs):
                planit = mock.Mock(side_effect=recs) if isinstance(recs, Exception) else mock.Mock(return_value=recs)
                with mock.patch.multiple(f, HERE=here, planit=planit, permits=mock.Mock(return_value=[]), nationals=mock.Mock(return_value=[])), \
                        mock.patch.object(sys, 'argv', ['find_data_centres.py']), mock.patch('builtins.print'):
                    f.main()
                return json.loads(cand.read_text())

            first = run([A])
            self.assertEqual(first['seen'], [A['name']])
            self.assertEqual(first['planning'][0]['known_as'], 'Foo Farm, Hayes')
            self.assertEqual(first['planning'][0]['new'], [])  # the first run has nothing to compare with
            second = run([A, X])
            self.assertEqual([n['ref'] for s in second['planning'] for n in s['new']], [X['uid']])  # beside a known site, still listed
            failed = run(RuntimeError('PlanIt down'))
            self.assertEqual(failed['seen'], sorted([A['name'], X['name']]))
            self.assertIn('planning_error', failed)


if __name__ == '__main__':
    unittest.main()
