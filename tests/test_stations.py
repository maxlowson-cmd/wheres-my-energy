import csv, pathlib, sys, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import stations


class Names(unittest.TestCase):
    def test_tidy_names(self):
        self.assertEqual(stations.base_name('Crauchan'), 'Cruachan')
        self.assertEqual(stations.base_name('Torness Generator'), 'Torness')
        self.assertEqual(stations.base_name('Pembroke Power Station -'), 'Pembroke Power Station')
        self.assertEqual(stations.base_name('Dunmglass Wind Farm'), 'Dunmaglass Wind Farm')
        self.assertEqual(stations.base_name('Foyers G'), 'Foyers')

    def test_display(self):
        self.assertEqual(stations.display('Drax', 'biomass', False), 'Drax Power Station')
        self.assertEqual(stations.display('Whitelee', 'wind', False), 'Whitelee Wind Farm')
        self.assertEqual(stations.display('London Array Wind Farm', 'wind', False), 'London Array Wind Farm')

    def test_distance(self):
        self.assertEqual(stations.distance(0.4), 'under a mile away')
        self.assertEqual(stations.distance(1.2), '1 mile away')
        self.assertEqual(stations.distance(7.6), '8 miles away')

    def test_unique_addresses(self):
        used = set()
        self.assertEqual(stations.unique('x', used), 'x')
        self.assertEqual(stations.unique('x', used, 'Kent'), 'x-kent')
        self.assertEqual(stations.unique('x', used), 'x-2')

    def test_tidy_site(self):
        for was, now in {'Burtree Lane - Solar farm': 'Burtree Lane Solar Farm',
                         'Grange Of Berryhill - Solar Farm': 'Grange of Berryhill Solar Farm',
                         'Richborough Solar Farm - Solar Farm': 'Richborough Solar Farm',
                         'Camp Farm, Knowle Hill -  Solar Farm': 'Camp Farm, Knowle Hill Solar Farm',
                         'Park Lane, Astley - Solar PV Farm': 'Park Lane, Astley Solar PV Farm',
                         'Hales Lane - Battery Storage Facility': 'Hales Lane Battery Storage Facility',
                         'Moray Firth - Caledonia North Offshore Wind Farm': 'Moray Firth - Caledonia North Offshore Wind Farm',
                         'The Coach House, Gwinear Lane - Speedwell Solar Farm': 'The Coach House, Gwinear Lane - Speedwell Solar Farm',
                         'Clashindarroch 2 wind farm': 'Clashindarroch 2 wind farm'}.items():
            self.assertEqual(stations.tidy_site(was), now)

    def test_project_title(self):
        self.assertEqual(stations.project_title('Burtree Lane Solar Farm', 50, 'building', 'Kent'), 'Burtree Lane Solar Farm: being built, 50 MW in Kent')
        self.assertEqual(stations.project_title('Sofia Offshore Wind Farm', 1400, 'building', 'Offshore'), 'Sofia Offshore Wind Farm: being built, 1,400 MW')
        long = 'Iron Acton Substation, Latteridge Lane Battery Energy Storage System'
        self.assertEqual(stations.project_title(long, 100, 'approved', 'Avon'), long + ': approved')


class Positions(unittest.TestCase):
    def test_corrected_positions_are_used(self):
        """data/loc_fixes.csv records the station positions checked and corrected in locs.csv (the original dictionary had many miles out).
        A fresh copy of the dictionary must not quietly undo them."""
        data = pathlib.Path(stations.__file__).resolve().parent / 'data'
        read = lambda name: list(csv.DictReader(open(data / name, encoding='utf8')))
        used = {r['dictionary_id']: (float(r['latitude']), float(r['longitude'])) for r in read('locs.csv') if r['latitude']}
        for fix in read('loc_fixes.csv'):
            self.assertEqual(used[fix['dictionary_id']], (float(fix['latitude']), float(fix['longitude'])), fix['name'])


if __name__ == '__main__':
    unittest.main()
