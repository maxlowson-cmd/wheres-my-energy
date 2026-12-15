import pathlib, sys, unittest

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


if __name__ == '__main__':
    unittest.main()
