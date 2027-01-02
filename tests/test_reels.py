"""Reel tests: every format in every look draws from a page built offline, the video comes out right, the made-up soundtrack
keeps a beat the cuts can follow, and posting after approval copes with Instagram saying no.

Run: python -m unittest discover -s tests -v
Needs playwright (with Chromium), imageio-ffmpeg, numpy and pillow. Set WME_CHROMIUM to a Chromium binary if Playwright's
own isn't installed. Nothing here touches the network, Instagram, Telegram or the relay.
"""
import base64, datetime as dt, io, os, pathlib, re, sys, tempfile, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'social'))
os.environ.setdefault('SOCIAL_KEY', 'test-key')
os.environ.pop('DRY_RUN', None)
for k in ('REEL_FORMAT', 'REEL_STYLE'):
    os.environ.pop(k, None)

import reel_fixture
import agent
import soundtrack
from PIL import Image
from playwright.sync_api import sync_playwright

IMAGE_ID = re.compile(r'^[a-z0-9-]{4,40}$')  # the relay's rule for stored names (worker.js)
TMP = pathlib.Path(tempfile.mkdtemp(prefix='wme-reel-'))
PAGE = None
NOW = reel_fixture.test_now()
os.environ['WME_CLOCK'] = NOW.isoformat()  # make_reel's own page runs on the fixture day's clock too (failed after 9pm UK otherwise)


def setUpModule():
    global PAGE
    PAGE = reel_fixture.build_page(TMP / 'site', now=NOW)


class Browser:
    """One offline page per test class: only the page itself and data: URLs load, so Google Fonts and the relay can't be reached."""
    @classmethod
    def open(cls, url):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get('WME_CHROMIUM') or None)
        ctx = cls.browser.new_context(viewport={'width': 1080, 'height': 1400})
        ctx.clock.set_fixed_time(NOW)  # the page's clock matches the fixture day
        ctx.route('**/*', lambda r: r.continue_() if r.request.url.startswith(('file:', 'data:')) else r.abort())
        cls.page = ctx.new_page()
        cls.errors = []
        cls.page.on('pageerror', lambda e: cls.errors.append(str(e)))
        cls.page.goto(url, wait_until='load')
        cls.page.wait_for_function('window.WMESocial && document.fonts.status === "loaded"', timeout=60000)
        return agent.use_local_fonts(cls.page)

    @classmethod
    def close(cls):
        cls.browser.close()
        cls.pw.stop()

    def frame(self, i):
        data = self.page.evaluate('i => WMESocial.reelFrame(i)', i)
        return Image.open(io.BytesIO(base64.b64decode(data.split(',', 1)[1]))).convert('RGB')


def mean(im):
    small = im.resize((54, 96))
    px = list(small.get_flattened_data() if hasattr(small, 'get_flattened_data') else small.getdata())
    return tuple(sum(p[c] for p in px) / len(px) for c in range(3))


def pixels(im):
    im = im.resize((108, 192))
    return list(im.get_flattened_data() if hasattr(im, 'get_flattened_data') else im.getdata())


def differs(a, b, by=4.0):
    return max(abs(x - y) for x, y in zip(mean(a), mean(b))) > by or sum(1 for p, q in zip(pixels(a), pixels(b)) if max(abs(x - y) for x, y in zip(p, q)) > 40) > 200


DANGLING = {'a', 'an', 'the', 'of', 'to', 'in', 'on', 'at', 'by', 'for', 'from', 'with', 'and', 'or', 'but', 'than', 'as', 'into', 'its', 'their', 'your',
            'our', 'is', 'was', 'were', 'did', 'came', "hadn't", 'it', 'that', 'this', 'which', 'who'}  # words no title can stop on


def has_story(fmt):
    """Every format has a story on the fixture day, except that the price Reel needs eight hours of today's prices
    (16 half hours), so before 8am it rightly makes nothing. Reels go out in the evening."""
    import zoneinfo
    if fmt == 'guess':  # the fixture day's wind (31%) is the yearly normal (32%): no story, so no guess Reel (16 Dec review)
        return False
    return True  # the page clock is pinned to the fixture day's 15:00 (reel_fixture.test_now), so the price Reel always has its eight hours; reading the real clock failed after midnight


class FormatsAndLooks(Browser, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fonts = cls.open(PAGE)

    @classmethod
    def tearDownClass(cls):
        cls.close()

    def test_house_fonts_load_without_google(self):
        self.assertTrue(self.fonts)

    def test_feed_posts_wear_a_bright_look_and_the_next_one_is_dark_again(self):  # Max, 25 Dec: "Do you think the feed looks quite dark?"
        import extras
        from PIL import ImageStat
        self.page.evaluate('(x) => WMESocial.addExtras(x)', [{'id': 'look-test', 'cat': 'history', 'spec': extras.demand_years(NOW)[0]['spec']}])
        def brightness(over):
            data = self.page.evaluate('([a, b, c]) => WMESocial.image(a, b, c)', ['look-test', 'feed', over])
            return ImageStat.Stat(Image.open(io.BytesIO(base64.b64decode(data.split(',', 1)[1]))).convert('L')).mean[0] / 255
        dark, light, sunrise, again = brightness(None), brightness({'style': 'light'}), brightness({'style': 'sunrise'}), brightness(None)
        self.assertLess(dark, .35)
        self.assertGreater(light, .6)
        self.assertGreater(sunrise, .6)
        self.assertAlmostEqual(again, dark, delta=.01, msg='a bright post leaves the house palette as it found it')

    def test_site_posts_draw_with_or_without_a_big_figure(self):  # Max, 29 Dec: "Up to 443 MW" made no sense; a battery site leads with words
        import extras, random
        kinds = ['Wind Offshore', 'Wind Onshore', 'Solar Photovoltaics', 'Battery']
        for tech in ('Wind Onshore', 'Battery'):
            now = next(NOW + dt.timedelta(days=k) for k in range(366) if random.Random(f"{(NOW + dt.timedelta(days=k)).date()}big").choice(kinds) == tech)
            key = f"site-{tech.split()[-1].lower()}"
            self.page.evaluate('(x) => WMESocial.addExtras(x)', [{'id': key, 'cat': 'new', 'spec': extras.biggest(now)[0]['spec']}])
            for fmt in ('feed', 'story'):
                self.assertTrue(self.page.evaluate('([a, b]) => WMESocial.image(a, b, null)', [key, fmt]).startswith('data:image'))
        self.assertEqual(self.errors, [])

    def test_fuel_map_says_why_and_never_paints_gas_green(self):  # Max, 15 Dec: 75% gas in green, 0% in red, and no reason given
        try:
            for fuel, top_red in (('gas', True), ('renewables', False)):
                self.page.evaluate('f => { window.REEL_MAPFUEL = f; }', fuel)
                info = self.page.evaluate("WMESocial.reel('fuelmap', .5, 'dark', 0, 0)")
                self.assertIsNotNone(info)
                why = info['voice'][-1][1]
                said = info['voice'][1][1]  # "From 65 percent in South Wales, to 17 in South Scotland."
                for name in re.findall(r' in ([A-Z][^,.]+)', said):
                    self.assertIn(f'{name} ', why)
                self.assertTrue(why.startswith('Why? ') and why.replace(' percent', '%') in info['caption'], why)
                f = self.frame(info['frames'] - 30)  # the two names at the foot of the map
                def reddish(y0, y1):  # more red than green text in the band, so it holds whatever font the runner has
                    px = [f.getpixel((x, y)) for x in range(60, 900, 2) for y in range(y0, y1, 2)]
                    return sum(p[0] > p[1] + 60 for p in px) > sum(p[1] > p[0] + 60 for p in px)
                self.assertEqual(reddish(1595, 1665), top_red, fuel)
                self.assertEqual(reddish(1675, 1745), not top_red, fuel)
        finally:
            self.page.evaluate('() => { window.REEL_MAPFUEL = null; }')

    def test_every_format_in_every_look(self):
        firsts = {}
        for fmt in agent.REEL_FORMATS:
            for style in agent.REEL_STYLES:
                with self.subTest(fmt=fmt, style=style):
                    info = self.page.evaluate('([f, b, s]) => WMESocial.reel(f, b, s)', [fmt, .5, style])
                    if not has_story(fmt):
                        self.assertIsNone(info, 'the price Reel waits for eight hours of today; a guess needs an answer far from normal')
                        continue
                    self.assertIsNotNone(info, 'the fixture day has a story for every format')
                    self.assertEqual(info['format'], fmt)
                    self.assertEqual(info['frames'], round(info['seconds'] * 30))
                    self.assertTrue(10 <= info['seconds'] <= 15, info['seconds'])  # at 120 bpm; slower tracks stretch it up to about 18 s  # short enough to rewatch, long enough to land
                    self.assertTrue(0 < info['thumb'] < info['seconds'] * 1000)
                    a, b, c = self.frame(15), self.frame(info['frames'] // 2), self.frame(info['frames'] - 5)
                    self.assertEqual(a.size, (1080, 1920))
                    self.assertTrue(differs(a, b) and differs(b, c), 'frames should change as the Reel plays')
                    firsts[fmt, style] = b
        for fmt in filter(has_story, agent.REEL_FORMATS):
            self.assertTrue(differs(firsts[fmt, 'dark'], firsts[fmt, 'light'], 12), f'{fmt}: light should look different from dark')
        self.assertEqual(self.errors, [])

    def test_every_cover_title_reads_whole(self):  # Max, 27 Dec: "A lot of the titles you're posting just don't read well"
        for fmt in filter(has_story, agent.REEL_FORMATS):
            with self.subTest(fmt=fmt):
                info = self.page.evaluate('([f, b, s]) => WMESocial.reel(f, b, s)', [fmt, .5, 'dark'])
                title = info['title']
                self.assertTrue(title, 'every format has cover words that need no Claude')
                self.assertLessEqual(len(title), 40, title)
                self.assertRegex(title, r'^[A-Z0-9]')
                self.assertNotRegex(title, r'undefined|null|NaN|\$\{|\[object')
                self.assertNotIn(title.split()[-1].lower().strip('?'), DANGLING, f'{title!r} stops mid-phrase')
                self.assertEqual(agent.stand_in_headline(info), title)

    def test_captions_never_name_the_sources(self):
        signoff = self.page.evaluate('WMESocial.signoff')
        for fmt in filter(has_story, agent.REEL_FORMATS):
            info = self.page.evaluate('([f, b, s]) => WMESocial.reel(f, b, s)', [fmt, .5, 'dark'])
            caption = agent.no_sources(info['caption'] + signoff)
            self.assertNotRegex(caption, r'(?i)NESO|Elexon|Carbon Intensity|free data|public data|open data')
            self.assertIn('wheresmyenergyfrom.co.uk', caption)
            self.assertRegex(caption, r'(Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day \d{1,2} [A-Z][a-z]+', 'every Reel says which day its figures are from')

    def test_cover_shows_the_finished_number(self):
        """The cover (thumb) must not catch the big number half-way through counting up."""
        info = self.page.evaluate('([f, b, s]) => WMESocial.reel(f, b, s)', ['area', .5, 'dark'])
        cover = self.frame(round(info['thumb'] / 1000 * 30))
        later = self.frame(round(info['thumb'] / 1000 * 30) + 6)
        self.assertFalse(differs(cover, later, 3), 'the reveal should be settled by the cover frame')


class StoryPhotos(Browser, unittest.TestCase):
    """Max, 2 Jan 2027: "What's happened here with the photo?" Library photos are 1080 x 1350, and a full-screen Story stretched
    them 1.4 times and cut their sides, so frosty grass went to mush."""
    @classmethod
    def setUpClass(cls):
        cls.open(PAGE)
        cls.page.add_script_tag(path=str(ROOT / 'social' / 'covers.js'))  # as the agent adds it when it posts

    @classmethod
    def tearDownClass(cls):
        cls.close()

    def test_a_photo_story_never_stretches_the_photo(self):
        photo = Image.new('RGB', (1080, 1350), (90, 150, 210))
        photo.paste((255, 0, 0), (100, 1250, 120, 1270))  # a 20 pixel red square near the bottom left corner
        buf = io.BytesIO()
        photo.save(buf, 'PNG')
        s = {'look': 'photo', 'photo': 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode(), 'credit': 'Photo: test', 'eyebrow': 'DID YOU KNOW?', 'text': 'A test fact.'}
        out = Image.open(io.BytesIO(base64.b64decode(self.page.evaluate('(s) => WMECovers.storyFull(s)', s).split(',', 1)[1]))).convert('RGB')
        self.assertEqual(out.size, (1080, 1920))
        red = [(x, y) for x in range(300) for y in range(1500, 1920) if (lambda p: p[0] > p[1] + 60 and p[0] > p[2] + 60)(out.getpixel((x, y)))]
        self.assertTrue(red, 'the whole width is shown, so the square near the left edge is still on screen')
        xs, ys = [x for x, _ in red], [y for _, y in red]
        self.assertAlmostEqual(max(xs) - min(xs) + 1, 20, delta=3, msg='kept at its own size, not 1.4 times bigger')
        self.assertAlmostEqual(min(xs), 100, delta=3)
        self.assertAlmostEqual(min(ys), 1920 - 1350 + 1250, delta=3, msg='the photo sits at the foot of the screen')
        self.assertEqual(self.errors, [])


class NoStoryDays(unittest.TestCase):
    def reel(self, tweak, fmt):
        url = reel_fixture.build_page(TMP / f'site-{fmt}-{tweak.__name__}', tweak, now=NOW)
        Browser.open(url)
        try:
            return Browser.page.evaluate('([f, b, s]) => WMESocial.reel(f, b, s)', [fmt, .5, 'dark'])
        finally:
            Browser.close()

    def test_two_britains_needs_a_real_gap(self):
        def same_everywhere(s):
            for i in range(1, 15):
                s['mix'][i] = [list(r) for r in s['mix'][18]]
        self.assertIsNone(self.reel(same_everywhere, 'two'))

    def test_stale_data_makes_no_reel(self):
        def old(s):
            s['taken'] = '2020-01-01T00:00:00Z'
        self.assertIsNone(self.reel(old, 'guess'))

    def test_guess_falls_back_to_gas_on_a_still_dark_day(self):
        def still(s):
            s['mix'][18] = [[70, 4, 14, 8, 4, 0, 0, 0, 0] for _ in s['mix'][18]]
        info = self.reel(still, 'guess')
        self.assertIsNotNone(info)
        self.assertIn('gas', info['caption'])


    def test_price_reel_only_when_wind_really_was_cheaper(self):
        """The price Reel teaches that wind brings the price down; on a day it didn't, there's no Reel rather than a wrong lesson."""
        def windy_and_dear(s):
            start = len(s['prices']) - 48
            for k in range(48):
                s['prices'][start + k]['p'] = round(40 + 1.6 * s['mix'][18][k][1], 2)
        self.assertIsNone(self.reel(windy_and_dear, 'price'))

    def test_area_reel_tells_one_area_against_britain(self):
        """Max chose the "your area" series (16 Dec): one region, compared with Britain as a whole, why in numbers, ends on searching yours."""
        def nothing(s):
            pass
        got = self.reel(nothing, 'area')
        self.assertIsNotNone(got)
        lines = [l for _, l in got['voice']]
        self.assertTrue(lines[0].startswith('If you live in '), lines[0])
        self.assertIn('Britain as a whole', lines[2])
        self.assertRegex(lines[3], r'^Why\? .* \d+ percent')
        self.assertEqual(lines[-1], 'Every area is different. Search yours.')
        self.assertNotIn('kettle', ' '.join(lines).lower())

    def test_region_why_compares_numbers(self):
        """Max, 16 Dec: two regions both "had wind and nuclear" said nothing. The why compares each region's share of the fuels that differ most."""
        def nothing(s):
            pass
        for fmt in ('two', 'fight'):
            got = self.reel(nothing, fmt)
            if not got:
                continue
            last = got['voice'][-1][1]
            print(fmt, '|', last)
            if 'Why?' in last:
                self.assertRegex(last, r'got \d+ percent')
                self.assertNotIn(' has big wind farms on its hills, plus the Torness nuclear plant. North', last)

    def test_no_fight_when_nobody_wins(self):
        def same_everywhere(s):
            for i in range(1, 15):
                s['mix'][i] = [list(r) for r in s['mix'][18]]
                s['regions'][i] = list(s['regions'][1])
        self.assertIsNone(self.reel(same_everywhere, 'fight'))

    def test_no_cuppa_on_a_flat_day(self):
        def flat(s):
            for i in range(1, 15):
                s['regions'][i] = [150] * len(s['regions'][i])
        self.assertIsNone(self.reel(flat, 'cuppa'))

    def test_journey_follows_the_steps(self):
        info = self.reel(lambda s: None, 'journey')
        self.assertIsNotNone(info)
        self.assertRegex(info['caption'], r"reached \w[\w ]*'s plugs")
        self.assertIn('230 volts', info['caption'])
        self.assertNotIn('right now', info['caption'])

    def test_reels_show_the_whole_day_not_the_evening(self):
        """Reels go out at 8pm, when there's no sun and the most gas. A gas-heavy last half hour must not set the figures."""
        def gassy_evening(s):
            start = dt.datetime.strptime(s['start'], '%Y-%m-%dT%H:%MZ').replace(tzinfo=dt.timezone.utc)
            now = int((dt.datetime.now(dt.timezone.utc) - start).total_seconds() // 1800)
            for i in s['mix']:
                s['mix'][i] = [[90, 4, 4, 2, 0, 0, 0, 0, 0] if x == now else [10, 60, 15, 5, 5, 5, 0, 0, 0] for x in range(len(s['mix'][i]))]
        info = self.reel(gassy_evening, 'homes')
        self.assertIsNotNone(info)
        self.assertRegex(info['caption'], r"That's (6\d|7\d) of the 100 on renewables")
        self.assertIn('midnight to midnight', info['caption'])
        self.assertNotIn('right now', info['caption'])

    def test_day_reel_says_the_peak_before_the_replay_gets_there(self):
        """Max, 29 Dec 2026: "Why didn't last reel say the best time wait for 2:30 where it's 70%". The line came when the replay
        showed about 1 pm. Now the time is said as the replay starts, and the next line lands as it reaches it, on a held frame."""
        def spike(s):  # Britain's wind jumps to 70 percent at 2:30 am, as it did that day
            s['mix'][18][5] = [10, 70, 10, 5, 5, 0, 0, 0, 0]
        Browser.open(reel_fixture.build_page(TMP / 'site-day-spike', spike, now=NOW))
        try:
            def frame(beat):  # the page draws at half a second a beat, 30 frames a second; just the clock, the bar and its key
                data = Browser.page.evaluate('i => WMESocial.reelFrame(i)', round(beat * .5 * 30))
                return Image.open(io.BytesIO(base64.b64decode(data.split(',', 1)[1]))).convert('RGB').crop((40, 380, 1040, 820))
            told = set()
            for hook in range(6):
                info = Browser.page.evaluate('([h, k]) => WMESocial.reel("day", .5, "dark", h, k)', [hook, hook])
                told.add(info['hook'])
                (_, opening), (wait, said), (peak, there) = info['voice']
                self.assertIn('70 percent', opening + said, 'the figure comes before the replay gets there')
                self.assertIn('2:30 am', said)
                self.assertTrue(there.startswith('There it is'), there)
                self.assertLess(wait, peak)
                self.assertFalse(differs(frame(peak + .2), frame(peak + 1.6)), 'the replay holds on 2:30 am while the line is said')
                self.assertTrue(differs(frame(peak - 1), frame(peak + .2)), 'and is still moving just before')
            self.assertEqual(told, {'lapse', 'never', 'peak'})
            self.assertEqual(Browser.errors, [])
        finally:
            Browser.close()

    def test_day_reel_peak_at_midnight_needs_no_wait(self):  # the fixture's wind is highest in its first half hour
        info = self.reel(lambda s: None, 'day')
        self.assertEqual(len(info['voice']), 2)
        self.assertIn('at midnight, its high for the day', info['voice'][1][1])


class SpokenDates(unittest.TestCase):
    def test_dates_are_said_as_ordinals(self):
        self.assertEqual(agent.spoken('Tuesday 22 December, 1 May, 2 June, 3 July, 11 March, 21 April'), 'Tuesday the 22nd of December, the 1st of May, the 2nd of June, the 3rd of July, the 11th of March, the 21st of April')
        self.assertEqual(agent.spoken('December 13 was calm. In December 2024, 40 percent.'), 'The 13th of December was calm. In December 2024, 40 percent.')
        self.assertEqual(agent.spoken('The least since 17 October. On 9 August 2019, the lights went out.'), 'The least since the 17th of October. On the 9th of August 2019, the lights went out.')
        for said in ('least since the 17th of October', 'least since 17th October', 'least since the 17 October'):  # never "the the"
            self.assertEqual(agent.spoken(said), 'least since the 17th of October')


class Plan(unittest.TestCase):
    def test_every_format_meets_every_look(self):
        seen = set()
        for n in range(len(agent.REEL_FORMATS) * len(agent.REEL_STYLES)):
            order, style = agent.reel_plan([{'type': 'reel|x'}] * n)
            seen.add((order[0], style))
            self.assertEqual(sorted(order), sorted(agent.REEL_FORMATS), 'every format stays as a fallback')
        self.assertEqual(len(seen), len(agent.REEL_FORMATS) * len(agent.REEL_STYLES))

    def test_daily_reels_until_mid_january_then_tuesday_and_friday(self):
        import datetime as dt
        days = [dt.date(2026, 12, 7) + dt.timedelta(days=n) for n in range(42)]  # 7 Dec to 17 Jan (Max, 8 Dec, extended 20 Dec)
        self.assertTrue(all(agent.reel_evening(d) for d in days))
        self.assertEqual([d for d in range(18, 25) if agent.reel_evening(dt.date(2027, 1, d))], [19, 22])  # Tue 19, Fri 22

    def test_never_the_same_reel_twice_running(self):
        """Read from what was really posted: on 9 Dec a changed format list made a turn counter repeat the night before's Reel."""
        history = []
        for day in range(40):
            for slot, hour in (('noon', 12), ('pm', 20)):
                fmt = agent.reel_plan(history, slot)[0][0]
                last = [r['type'].split('|')[1] for r in sorted(history, key=lambda r: r['posted'])][-6:]
                if fmt != 'news':
                    self.assertNotIn(fmt, last, f'day {day} {slot}: {fmt} again soon after {last}')
                history.append({'type': f'reel|{fmt}|x', 'posted': f'2026-12-{day:02d}T{hour}:15'})

    def test_evergreen_formats_wait_six_weeks(self):  # 16 Dec review: then/trend/months tell the same story every time
        today = agent.dt.datetime.now(agent.ZoneInfo('Europe/London')).date().isoformat()
        order, _ = agent.reel_plan([{'type': 'reel|then', 'day': today, 'posted': 1}])
        self.assertEqual(order[-1], 'then')
        self.assertNotIn('cuppa', agent.REEL_FORMATS)  # no kettles (Max, 13 Dec): banned, not judged on its numbers
        self.assertNotIn('mystery', agent.REEL_FORMATS)  # Max, 28 Dec: "a bad premise of a reel badly educated"
        self.assertIn('mystery', agent.BANNED_FORMATS)

    def test_test_inputs_pick_format_and_look(self):
        with mock.patch.dict(os.environ, {'REEL_FORMAT': 'day', 'REEL_STYLE': 'sunrise'}):
            self.assertEqual(agent.reel_plan([]), (['day'], 'sunrise'))


class NoonReel(unittest.TestCase):
    def test_midday_reel_leads_with_formats_that_dont_need_the_whole_day(self):
        for used in range(len(agent.REEL_FORMATS)):
            order, _ = agent.reel_plan([{'type': 'reel|x'}] * used, 'noon')
            self.assertIn(order[0], agent.NOON_FORMATS)
            self.assertEqual(sorted(order), sorted(agent.REEL_FORMATS), 'the rest still follow, in case none has a story')

    def test_two_reels_a_day_until_mid_january(self):
        self.assertFalse(agent.reel_noon(dt.date(2026, 12, 8)))
        self.assertTrue(agent.reel_noon(dt.date(2026, 12, 9)))
        self.assertTrue(agent.reel_noon(dt.date(2026, 12, 23)))
        self.assertTrue(agent.reel_noon(dt.date(2027, 1, 17)))
        self.assertFalse(agent.reel_noon(dt.date(2027, 1, 18)))
        self.assertTrue(agent.reel_evening(dt.date(2027, 1, 17)))


class Soundtrack(unittest.TestCase):
    def test_made_tracks_keep_a_beat_the_cuts_can_follow(self):
        import imageio_ffmpeg
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        for n in range(2 * len(soundtrack.STYLES)):  # every style, twice
            with self.subTest(n=n):
                path = TMP / f'track{n}.wav'
                bpm = soundtrack.write(path, n)
                beat, _ = agent.beat_of(path, ff)
                self.assertAlmostEqual(60 / beat, bpm, delta=1.5)  # 1.5 bpm drifts under 0.2 s over a whole Reel

    def test_styles_really_differ(self):
        spectra = []
        for n in range(len(soundtrack.STYLES)):
            x, _ = soundtrack.make(n, 6)
            spec = abs(__import__('numpy').fft.rfft(x[:, 0]))
            spectra.append(spec / spec.sum())
        for a in range(len(spectra)):
            for b in range(a + 1, len(spectra)):
                self.assertGreater(abs(spectra[a][:len(spectra[b])] - spectra[b][:len(spectra[a])]).sum(), .3, f'styles {a} and {b} sound too alike')

    def test_tracks_vary_and_stay_in_range(self):
        a, bpm_a = soundtrack.make(0, 4)
        b, bpm_b = soundtrack.make(1, 4)
        self.assertNotEqual(bpm_a, bpm_b)
        self.assertLessEqual(abs(a).max(), 1.0)
        self.assertGreater(abs(a).mean(), .02, 'not silent')


class SoundEffects(unittest.TestCase):
    """The real-recording effects (social/sfx, rendered with earshot) land on their moments and never drown the voice."""
    def test_bank_has_every_role_and_files(self):
        sounds = soundtrack.bank()
        for role in soundtrack.LEVEL:
            with self.subTest(role=role):
                self.assertGreaterEqual(len(sounds.get(role, [])), 4)
                for k in sounds[role]:
                    self.assertTrue((soundtrack.SFX / k['file']).exists(), k['file'])

    def test_each_sound_peaks_on_its_moment(self):
        import json
        for seed in range(6):  # different picks from the bank each Reel
            with self.subTest(seed=seed):
                path = TMP / f'fx{seed}.wav'
                soundtrack.effects(path, 12, [2.0, 4.5, 7.0], reveal=9.0, seed=seed, hook=0.0, ask=11.0)
                report = json.loads(path.with_suffix('.json').read_text())
                self.assertEqual([s['role'] for s in report['sounds']], ['hook', 'cut', 'cut', 'cut', 'rise', 'reveal', 'ask'])
                self.assertEqual(report['misses'], [])
                x = soundtrack._wav(path)
                self.assertLessEqual(abs(x).max(), .99)
                self.assertGreater(abs(x[int(9.0 * soundtrack.RATE):int(9.3 * soundtrack.RATE)]).max(), .2, 'the payoff hit is heard')

    def test_effects_sit_under_a_spoken_word(self):
        import numpy as np, wave
        rate = soundtrack.RATE
        talk = TMP / 'talk.wav'  # a steady 'voice' from 1.5 s to 3.5 s
        t = np.arange(2 * rate) / rate
        with wave.open(str(talk), 'wb') as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
            w.writeframes((np.sin(2 * np.pi * 180 * t) * .08 * 32767).astype('<i2').tobytes())
        loud, quiet = TMP / 'loud.wav', TMP / 'quiet.wav'
        soundtrack.effects(loud, 5, [], reveal=2.0, seed=1)
        soundtrack.effects(quiet, 5, [], reveal=2.0, seed=1, voices=[(1.5, talk)])
        a, b = (soundtrack._wav(p)[int(2.1 * rate):int(3.4 * rate)] for p in (loud, quiet))
        self.assertLess(np.sqrt(np.mean(b ** 2)), np.sqrt(np.mean(a ** 2)) * .9, 'the hit is turned down under the words')

    def test_without_the_bank_the_made_sounds_stand_in(self):
        import json
        with mock.patch.object(soundtrack, 'SFX', TMP / 'no-sfx'):
            path = TMP / 'fx-made.wav'
            soundtrack.effects(path, 6, [2.0], reveal=4.0, hook=0.0, ask=5.5)
        self.assertEqual([s['role'] for s in json.loads(path.with_suffix('.json').read_text())['sounds']], ['cut', 'rise', 'reveal'])


class WholeReel(unittest.TestCase):
    """The full pipeline the agent runs: page, every frame, music, MP4."""
    def test_make_reel_gives_an_instagram_ready_video(self):
        import imageio_ffmpeg, subprocess
        with mock.patch.dict(os.environ, {'REEL_FORMAT': 'two', 'REEL_STYLE': 'sunrise'}), mock.patch.object(agent, 'MUSIC', TMP / 'no-music'):
            video, caption, info = agent.make_reel([], url=PAGE)
        path = TMP / 'reel.mp4'
        path.write_bytes(video)
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        secs, sound = agent.video_facts(ff, path)
        self.assertAlmostEqual(secs, info['seconds'], delta=.2)
        self.assertTrue(sound)
        self.assertLessEqual(len(video), agent.REEL_MAX_BYTES)
        err = subprocess.run([ff, '-hide_banner', '-i', str(path)], capture_output=True, text=True).stderr
        self.assertRegex(err, r'Video: h264 .*yuv420p.*1080x1920')
        self.assertRegex(err, r'30 fps')
        self.assertRegex(err, r'Audio: aac')
        self.assertTrue(info['track'].endswith('.wav'), 'with no chosen music, a made-up track plays')
        self.assertNotIn('NESO', caption)
        (TMP / 'reel.txt').write_text(caption)

    def test_voiced_reel_slows_down_so_every_line_fits(self):
        """A teaching Reel with a voiceover: the scenes stretch until each line ends before the next starts."""
        import imageio_ffmpeg, subprocess, voice
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        said = []
        def fake_say(text, out):  # a 3.2-second tone stands in for the voice (no network in tests)
            subprocess.run([ff, '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'sine=frequency=220:duration=3.2', '-ar', '44100', '-ac', '1', str(out)], check=True)
            said.append(text)
            return 3.2
        with mock.patch.dict(os.environ, {'REEL_FORMAT': 'then', 'REEL_STYLE': 'paper'}), mock.patch.object(agent, 'MUSIC', TMP / 'no-music'), mock.patch.object(voice, 'say', fake_say):
            video, caption, info = agent.make_reel([], url=PAGE)
        self.assertEqual(len(said), 6)
        self.assertIn('1882', said[0])
        gaps = [b - a for a, b in zip(info['voice_at'], info['voice_at'][1:])]
        self.assertTrue(all(g >= 3.2 + .3 for g in gaps), f'each line ends before the next starts: {gaps}')
        self.assertTrue(15 < info['seconds'] < 30, f"longer, but only where the lines need it: {info['seconds']}")
        self.assertEqual(info['hook'], 'history', 'the first Reel of a format opens with its first hook')
        self.assertIn('Send this to', caption, 'every Reel asks to be shared')
        path = TMP / 'voiced.mp4'
        path.write_bytes(video)
        secs, sound = agent.video_facts(ff, path)
        self.assertAlmostEqual(secs, info['seconds'], delta=.2)
        self.assertTrue(sound)

    def test_captions_follow_the_voice(self):
        """The voice as short captions: up to three words, a break after punctuation, each held until the next."""
        import voice
        words = voice.guess_words('Every time you boil the kettle, this happens first.', 3.0)
        caps = agent.caption_chunks(words)
        self.assertEqual([c[2] for c in caps], ['Every time you', 'boil the kettle,', 'this happens first.'])
        self.assertTrue(all(a[1] == b[0] for a, b in zip(caps, caps[1:])))
        self.assertAlmostEqual(caps[-1][1], 3.3, places=5)
        self.assertEqual(voice.words_from(list('Hi you'), [0, .1, .2, .3, .4, .5], [.1, .2, .3, .4, .5, .6]), [[0, .2, 'Hi'], [.3, .6, 'you']])

    def test_hooks_take_turns(self):
        """Each voiced format has several opening lines; they rotate, so the numbers can show which one holds people."""
        with mock.patch.dict(os.environ, {'REEL_FORMAT': 'journey'}):
            Browser.open(PAGE)
            try:
                seen = [Browser.page.evaluate('([f, b, s, h]) => WMESocial.reel(f, b, s, h)', ['journey', .5, 'dark', n]) for n in range(3)]
            finally:
                Browser.close()
        self.assertEqual(len({x['hook'] for x in seen}), 3)
        self.assertEqual(len({x['voice'][0][1] for x in seen}), 3)
        self.assertIn('kettle', seen[1]['voice'][0][1])

    def test_every_format_is_voiced_with_hooks(self):
        """Every Reel tries a spoken hook, so each night adds to what we know about which openings work."""
        Browser.open(PAGE)
        try:
            for fmt in agent.REEL_FORMATS:
                if not has_story(fmt):
                    continue
                hooks = {(i or {}).get('hook') for i in (Browser.page.evaluate('([f, b, s, h, k]) => WMESocial.reel(f, b, s, h, k)', [fmt, .5, 'dark', n, n]) for n in range(3))}
                info = Browser.page.evaluate('([f, b, s, h]) => WMESocial.reel(f, b, s, h)', [fmt, .5, 'dark', 0])
                if info is None:
                    continue
                self.assertTrue(info['voice'], f'{fmt} has a voice')
                self.assertGreaterEqual(len(hooks), 2, f'{fmt} rotates its hooks: {hooks}')
        finally:
            Browser.close()

    def test_encode_refuses_a_too_short_video(self):
        import imageio_ffmpeg
        work = TMP / 'short'
        work.mkdir(exist_ok=True)
        Image.new('RGB', (1080, 1920), (10, 30, 20)).save(work / 'f0000.jpg')
        with self.assertRaises(RuntimeError):
            agent.encode_reel(work, 1 / 30, imageio_ffmpeg.get_ffmpeg_exe())

    def test_sound_lasts_as_long_as_the_picture(self):
        """A Reel longer than its music keeps its sound to the end. The 50-second made track used to end the sound at
        50 s, which silenced the last lines and call to action of every longer story Reel (22 and 23 Dec 2026)."""
        import imageio_ffmpeg, subprocess
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        work = TMP / 'longer'
        work.mkdir(exist_ok=True)
        Image.new('RGB', (1080, 1920), (10, 30, 20)).save(work / 'f0000.jpg')
        frame = (work / 'f0000.jpg').read_bytes()
        for n in range(1, 150):  # 5 seconds of picture
            (work / f'f{n:04d}.jpg').write_bytes(frame)
        track, line = work / 'music.wav', work / 'line.wav'
        soundtrack.write(track, 3, seconds=2.0)  # music shorter than the Reel
        subprocess.run([ff, '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'sine=frequency=220:duration=1', '-ar', '44100', '-ac', '1', str(line)], check=True)
        path = work / 'out.mp4'
        path.write_bytes(agent.encode_reel(work, 5.0, ff, track, 0.0, [(3.8, line)]))
        self.assertAlmostEqual(agent.sound_secs(ff, path), 5.0, delta=.2)
        with mock.patch.object(agent, 'sound_secs', return_value=3.0), self.assertRaises(RuntimeError):
            agent.encode_reel(work, 5.0, ff, track, 0.0, [(3.8, line)])

    def test_a_long_reel_may_take_more_room(self):
        """A deep dive runs to 100 seconds. The South West one came out 17.4 MB at 2000k, over the 9 MB limit, so it was
        never made (27 Dec 2026). A Reel over a minute may take up to 18 MB; a short one still keeps to 9 MB."""
        work = TMP / 'long-room'
        work.mkdir(exist_ok=True)

        def ffmpeg(cmd, **kw):  # stands in for the encode: every attempt comes out the size the deep dive did
            with open(cmd[-1], 'wb') as f:
                f.truncate(17_371_791)
            return mock.Mock(stderr='', returncode=0)
        for secs, fits in ((106.0, True), (45.0, False)):
            with mock.patch('subprocess.run', ffmpeg), mock.patch.object(agent, 'video_facts', return_value=(secs, True)), mock.patch.object(agent, 'sound_secs', return_value=secs):
                if fits:
                    self.assertEqual(len(agent.encode_reel(work, secs, 'ffmpeg')), 17_371_791)
                else:
                    with self.assertRaisesRegex(RuntimeError, 'too big'):
                        agent.encode_reel(work, secs, 'ffmpeg')


class Approval(unittest.TestCase):
    """What happens after the owner taps Post it."""
    def setUp(self):
        self.calls = []
        self.relay = mock.patch.object(agent, 'relay', side_effect=lambda op, **b: self.calls.append((op, b)) or {'caption': 'Line one\nmore', 'thumb': 8000, 'format': 'guess'})
        self.soft = mock.patch.object(agent, 'relay_soft', side_effect=lambda op, **b: self.calls.append((op, b)))
        self.sleep = mock.patch.object(agent.time, 'sleep')
        self.cover = mock.patch.object(agent, 'stored_cover', return_value=None)
        for p in (self.relay, self.soft, self.sleep, self.cover):
            p.start()
            self.addCleanup(p.stop)

    def test_posts_the_approved_video_and_logs_it(self):
        replies = iter([(200, {'id': 'box1'}), (200, {'status_code': 'IN_PROGRESS'}), (200, {'status_code': 'FINISHED'}), (200, {'id': 'media9'})])
        sent = []
        with mock.patch.object(agent, 'graph', side_effect=lambda path, method='GET', **p: sent.append((path, method, p)) or next(replies)):
            self.assertTrue(agent.post_approved_reel('2026-12-08-pm-reel-201530'))
        create = sent[0][2]
        self.assertEqual(create['media_type'], 'REELS')
        self.assertEqual(agent.json.loads(create['trial_params']), {'graduation_strategy': 'SS_PERFORMANCE'}, 'non-followers first; shared with followers if it does well')
        self.assertEqual(create['video_url'], f'{agent.RELAY}/social/vid/2026-12-08-pm-reel-201530.mp4')
        self.assertEqual(create['thumb_offset'], '8000')
        ops = [c[0] for c in self.calls]
        self.assertEqual(ops, ['reel_get', 'log', 'telegram'])
        self.assertTrue(self.calls[1][1]['type'].startswith('reel|guess'))
        self.assertEqual(self.calls[1][1]['day'], '2026-12-08')

    def test_instagram_saying_no_frees_the_button_and_does_not_fail_the_run(self):
        with mock.patch.object(agent, 'graph', return_value=(400, {'error': {'message': 'bad video'}})):
            self.assertFalse(agent.post_approved_reel('2026-12-08-pm-reel-201530'))
        ops = [c[0] for c in self.calls]
        self.assertEqual(ops, ['reel_get', 'reel_retry', 'telegram'])
        self.assertNotIn('log', ops)
        self.assertLess(len(self.calls[-1][1]['text']), 90, 'Telegram lines stay one short line')

    def test_processing_error_also_frees_the_button(self):
        replies = iter([(200, {'id': 'box1'}), (200, {'status_code': 'ERROR'})])
        with mock.patch.object(agent, 'graph', side_effect=lambda *a, **k: next(replies)):
            self.assertFalse(agent.post_approved_reel('2026-12-08-pm-reel-201530'))
        self.assertIn('reel_retry', [c[0] for c in self.calls])


    def test_a_reel_posted_by_hand_keeps_its_cover(self):  # 23 Dec: the answer Reel went on the grid as a plain video frame
        replies = iter([(200, {'id': 'box1'}), (200, {'status_code': 'FINISHED'}), (200, {'id': 'media9'})])
        sent, url = [], f'{agent.RELAY}/social/img/2026-12-08-pm-reel-201530-cover.jpg'
        with mock.patch.object(agent, 'stored_cover', return_value=url), \
                mock.patch.object(agent, 'graph', side_effect=lambda path, method='GET', **p: sent.append(p) or next(replies)):
            self.assertTrue(agent.post_approved_reel('2026-12-08-pm-reel-201530'))
        self.assertEqual(sent[0]['cover_url'], url)
        self.assertNotIn('thumb_offset', sent[0])

    def test_an_account_without_trials_still_gets_its_reel(self):
        replies = iter([(400, {'error': {'message': 'trial reels not available'}}), (200, {'id': 'box1'}), (200, {'status_code': 'FINISHED'}), (200, {'id': 'media9'})])
        sent = []
        with mock.patch.object(agent, 'graph', side_effect=lambda path, method='GET', **p: sent.append((path, method, p)) or next(replies)):
            self.assertTrue(agent.post_approved_reel('2026-12-08-pm-reel-201530'))
        self.assertIn('trial_params', sent[0][2])
        self.assertNotIn('trial_params', sent[1][2])
        self.assertTrue(self.calls[1][1]['type'].endswith('|trial:0'), 'everyone can see it already, so the trial view check leaves it alone')


class StoredCover(unittest.TestCase):
    def test_the_stored_cover_counts_only_when_it_is_there(self):
        name = '2026-12-08-pm-reel-201530'
        page = mock.MagicMock()
        page.__enter__.return_value = page
        page.status, page.read.return_value = 200, b'\xff\xd8\xff\xe0 a jpeg'
        with mock.patch.object(agent.urllib.request, 'urlopen', return_value=page) as got:
            self.assertEqual(agent.stored_cover(name), f'{agent.RELAY}/social/img/{name}-cover.jpg')
        self.assertTrue(got.call_args[0][0].full_url.endswith(f'/social/img/{name}-cover.jpg'))
        page.read.return_value = b'Not found'
        with mock.patch.object(agent.urllib.request, 'urlopen', return_value=page):
            self.assertIsNone(agent.stored_cover(name))
        with mock.patch.object(agent.urllib.request, 'urlopen', side_effect=agent.urllib.error.HTTPError('u', 404, 'Not found', {}, None)):
            self.assertIsNone(agent.stored_cover(name))


class SendForApproval(unittest.TestCase):
    def test_each_attempt_gets_its_own_video_name(self):
        """A retry reusing a name would serve the earlier video's leftover pieces after the new ones."""
        names = []
        made = (b'x' * 4_000_000, 'caption', {'format': 'two', 'style': 'dark', 'seconds': 13, 'track': 't', 'bpm': 120, 'thumb': 8000})
        with mock.patch.object(agent, 'make_reel', return_value=made), mock.patch.object(agent, 'DRY', False), mock.patch.object(agent, 'REEL_APPROVAL', True), \
                mock.patch.object(agent, 'http', side_effect=lambda url, *a, **k: names.append(url) or (200, {})), \
                mock.patch.object(agent, 'relay', side_effect=lambda op, **b: names.append(b['name'])), \
                mock.patch.object(agent.time, 'gmtime', side_effect=[agent.time.gmtime(1796760901), agent.time.gmtime(1796762709)]):
            self.assertTrue(agent.reel_post('2026-12-08', 'pm'))
            self.assertTrue(agent.reel_post('2026-12-08', 'pm'))
        reel_names = [n for n in names if not n.startswith('http')]
        self.assertEqual(len(set(reel_names)), 2)
        for n in reel_names:
            for stored in (n, f'{n}-v00', f'{n}-meta', f'{n}-done'):
                self.assertRegex(stored, IMAGE_ID)
        pieces = [u for u in names if u.startswith('http')]
        self.assertEqual(len(pieces), 6, 'each attempt sends 4 MB in three pieces under 1.8 MB')
        self.assertEqual(len({u.split('id=')[1] for u in pieces}), 6, 'no piece name is reused')


    def test_a_test_can_upload_without_a_live_button(self):  # 22 Dec: test Reels to watch from a link, nothing to tap by mistake
        sent = []
        made = (b'x' * 1_000_000, 'caption', {'format': 'story', 'style': 'dark', 'seconds': 30, 'track': 't', 'bpm': 120, 'thumb': 8000})
        with tempfile.TemporaryDirectory() as d, mock.patch.object(agent, 'make_reel', return_value=made), mock.patch.object(agent, 'DRY', True), \
                mock.patch.object(agent, 'OUT', pathlib.Path(d)), mock.patch.dict(os.environ, {'REEL_SEND': 'upload'}), \
                mock.patch.object(agent, 'http', return_value=(200, {})), \
                mock.patch.object(agent, 'relay', side_effect=lambda op, **b: sent.append(op)), mock.patch.object(agent, 'relay_soft', side_effect=lambda op, **b: sent.append(op)):
            self.assertTrue(agent.reel_post('2026-12-22', 'pm'))
        self.assertEqual(sent, [])

    def test_every_stored_reel_keeps_its_cover_beside_it(self):  # 23 Dec: so a Reel posted later by hand still has its cover
        made = (b'x' * 1_000, 'caption', {'format': 'story', 'style': 'dark', 'seconds': 30, 'track': 't', 'bpm': 120, 'thumb': 8000, 'cover': b'\xff\xd8\xff\xe0 cover'})
        for send in ('upload', '1'):
            seen = []
            with tempfile.TemporaryDirectory() as d, mock.patch.object(agent, 'make_reel', return_value=made), mock.patch.object(agent, 'DRY', True), \
                    mock.patch.object(agent, 'OUT', pathlib.Path(d)), mock.patch.dict(os.environ, {'REEL_SEND': send}), \
                    mock.patch.object(agent, 'http', side_effect=lambda url, *a, **k: seen.append(url.split('id=')[-1]) or (200, {})), \
                    mock.patch.object(agent, 'relay', side_effect=lambda op, **b: seen.append(op)), mock.patch.object(agent, 'relay_soft', side_effect=lambda op, **b: seen.append(op)):
                self.assertTrue(agent.reel_post('2026-12-23', 'noon'))
            covers = [i for i, s in enumerate(seen) if s.endswith('-cover')]
            self.assertEqual(len(covers), 1, send)
            self.assertRegex(seen[covers[0]][:-len('-cover')], r'^2026-12-23-noon-reel-\d{6}$')
            if send == '1':
                self.assertLess(covers[0], seen.index('reel_ready'), 'the cover is there before Post it can be tapped')
            else:
                self.assertNotIn('reel_ready', seen)


class PostStraightAway(unittest.TestCase):
    """With REEL_APPROVAL off, the Reel goes to Instagram in the same run and is logged, so the slot counts as posted."""
    made = (b'x' * 1_000_000, 'Line one\nmore', {'format': 'race', 'style': 'dark', 'seconds': 14, 'track': 't', 'bpm': 120, 'thumb': 11000})

    def run_post(self, graph_replies):
        calls, replies = [], iter(graph_replies)
        with mock.patch.object(agent, 'make_reel', return_value=self.made), mock.patch.object(agent, 'DRY', False), mock.patch.object(agent, 'REEL_APPROVAL', False), \
                mock.patch.object(agent, 'http', return_value=(200, {})), mock.patch.object(agent.time, 'sleep'), \
                mock.patch.object(agent, 'relay', side_effect=lambda op, **b: calls.append(op)), \
                mock.patch.object(agent, 'relay_soft', side_effect=lambda op, **b: calls.append((op, b))), \
                mock.patch.object(agent, 'graph', side_effect=lambda *a, **k: next(replies)):
            return agent.reel_post('2026-12-08', 'pm'), calls

    def test_posts_and_logs_without_waiting(self):
        ok, calls = self.run_post([(200, {'id': 'box'}), (200, {'status_code': 'FINISHED'}), (200, {'id': 'media1'})])
        self.assertTrue(ok)
        self.assertNotIn('reel_ready', calls)
        logged = [c[1] for c in calls if isinstance(c, tuple) and c[0] == 'log']
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0]['type'], 'reel|race|subj:regions|slot:pm')  # the slot it was for, so a late catch-up post doesn't block the next slot
        self.assertTrue(any(isinstance(c, tuple) and c[0] == 'telegram' and c[1]['text'].startswith('Reel posted') for c in calls))

    def test_a_follow_up_goes_to_followers_not_a_trial(self):  # 23 Dec: an answer Reel is for the people who saw the first one
        for trial in (True, False):
            sent, calls, replies = [], [], iter([(200, {'id': 'box'}), (200, {'status_code': 'FINISHED'}), (200, {'id': 'media1'})])
            made = (self.made[0], self.made[1], {**self.made[2], **({} if trial else {'trial': False})})
            with mock.patch.object(agent, 'make_reel', return_value=made), mock.patch.object(agent, 'DRY', False), mock.patch.object(agent, 'REEL_APPROVAL', False), \
                    mock.patch.object(agent, 'http', return_value=(200, {})), mock.patch.object(agent.time, 'sleep'), \
                    mock.patch.object(agent, 'relay', side_effect=lambda op, **b: calls.append(op)), \
                    mock.patch.object(agent, 'relay_soft', side_effect=lambda op, **b: calls.append((op, b))), \
                    mock.patch.object(agent, 'graph', side_effect=lambda path, method='GET', **p: sent.append(p) or next(replies)):
                self.assertTrue(agent.reel_post('2026-12-23', 'x1327'))
            self.assertEqual('trial_params' in sent[0], trial)
            logged = [c[1] for c in calls if isinstance(c, tuple) and c[0] == 'log'][0]['type']
            self.assertEqual('|trial:0' in logged, not trial)

    def test_logs_the_stock_clips_it_showed(self):  # so the next Reels skip them (Max, 20 Dec: repeats)
        self.made = (self.made[0], self.made[1], {**self.made[2], 'clips': ['5', '6']})
        ok, calls = self.run_post([(200, {'id': 'box'}), (200, {'status_code': 'FINISHED'}), (200, {'id': 'media1'})])
        logged = [c[1] for c in calls if isinstance(c, tuple) and c[0] == 'log']
        self.assertIn('|clips:5,6', logged[0]['type'])

    def test_logs_which_voice_read_it(self):  # Max, 22 Dec: try different voices, so each Reel says which one it used
        self.made = (self.made[0], self.made[1], {**self.made[2], 'voice_name': 'daniel'})
        ok, calls = self.run_post([(200, {'id': 'box'}), (200, {'status_code': 'FINISHED'}), (200, {'id': 'media1'})])
        logged = [c[1] for c in calls if isinstance(c, tuple) and c[0] == 'log']
        self.assertIn('|voice:daniel', logged[0]['type'])

    def test_instagram_saying_no_falls_back_to_a_picture_post(self):
        ok, calls = self.run_post([(400, {'error': {'message': 'bad'}}), (400, {'error': {'message': 'bad'}})])
        self.assertFalse(ok, 'False makes main() post a normal picture post instead')
        self.assertFalse(any(isinstance(c, tuple) and c[0] == 'log' for c in calls))


class CoverWords(unittest.TestCase):
    def test_a_cover_is_never_a_line_cut_short(self):  # 25 to 27 Dec, Claude's credit gone: "Guess how much of Britain's power came"
        news = {'caption': "Wind made 64% of Britain's electricity on Saturday 26 December.",
                'voice': [(0, "Guess how much of Britain's power came from wind yesterday."), (3, "Wind made 64 percent of Britain's power yesterday."),
                          (9, "That's the most in 355 days. Normally it's about 32.")]}
        with mock.patch.object(agent, 'claude', side_effect=RuntimeError('400 Your credit balance is too low')):
            self.assertEqual(agent.reel_headline({**news, 'title': "Wind made 64% of Britain's power"}), "Wind made 64% of Britain's power")
            self.assertEqual(agent.reel_headline(news), "Where Britain's power came from", 'no whole sentence is short enough, and none is cut')
            self.assertEqual(agent.reel_headline({'caption': 'x.', 'voice': [(0, 'A year of power. Watch the lines.')]}), 'A year of power')
            self.assertEqual(agent.reel_headline({'caption': 'x.', 'headline': 'Coming to Leeds'}), 'Coming to Leeds')


class CoverLook(unittest.TestCase):  # Max, 28 Dec: "seems to be using very similar cover photos" (mint cards and pylons, turn about)
    def test_a_cover_follows_what_its_reel_is_about(self):
        self.assertEqual(agent.cover_look({'top': 'North Scotland'}, 'Wind overtook gas, coal hit zero', 4), (['offshore', 'onshore'], 'wind'),
                         "'top' is a region, not a fuel")
        self.assertEqual(agent.cover_look({}, 'Gas sets the price again', 5)[1], 'gas')
        self.assertEqual(agent.cover_look({'focus': 'solar'}, 'When is power cleanest?', 4), (['solar'], 'solar'))
        self.assertEqual(agent.cover_look({'colour': 'nuclear'}, 'Why small?', 4), (['nuclear'], 'nuclear'), "a story's own colour comes first")
        self.assertEqual(agent.cover_look({}, '60 GW of batteries on the way', 4)[0], ['battery'])
        self.assertEqual(agent.cover_look({}, 'Sunday was a big day', 4)[0], agent.cover_look({}, 'A big day', 4)[0], "'Sunday' isn't solar")

    def test_covers_about_nothing_in_particular_take_turns(self):
        looks = [agent.cover_look({'colour': 'green'}, "A year of Britain's power, month by month", n) for n in range(12)]
        photos = [tags[0] for n, (tags, _) in enumerate(looks) if n % 2 == 0]
        cards = [colour for n, (_, colour) in enumerate(looks) if n % 2]
        self.assertEqual(len(set(photos)), 6, photos)
        self.assertEqual(len(set(cards)), 6, cards)
        self.assertTrue(all(a != b for a, b in zip(cards, cards[1:])), 'no two cards in a row share a colour')
        self.assertNotIn('coal', cards, "coal's near-black would make a dark tile")

    def test_no_two_covers_of_a_kind_in_a_row_look_alike(self):
        wind = 'Wind overtook gas, coal hit zero'
        self.assertEqual(agent.cover_look({}, wind, 5, [{'type': 'reel|trend|cover:card-wind'}])[1], 'green', 'not two blue cards running, nor a wind Reel in solar yellow')
        self.assertEqual(agent.cover_look({}, wind, 4, [{'type': 'reel|news|cover:photo-offshore'}])[0], ['onshore'])
        self.assertEqual(agent.cover_look({}, 'A big day', 0, [{'type': 'reel|x|cover:photo-offshore'}])[0], ['solar'])
        self.assertEqual(agent.cover_look({}, wind, 5, [{'type': 'reel|x|cover:card-green'}, {'type': 'reel|y|cover:card-wind'}])[1], 'wind',
                         'only the latest card counts')
        self.assertEqual(agent.last_cover([{'type': 'reel|x|cover:headline'}], 'card'), '', 'Reels from before 28 Dec say no look')

    def test_each_cover_logs_its_look(self):  # so the next one can differ
        with tempfile.TemporaryDirectory() as tmp:
            info = {'caption': 'x.', 'headline': 'Wind overtook gas, coal hit zero'}
            self.assertTrue(agent.reel_cover(info, [], pathlib.Path(tmp)))
            self.assertRegex(info['cover_look'], r'^photo-(offshore|onshore)$')
            info = {'caption': 'x.', 'headline': 'Wind overtook gas, coal hit zero'}
            self.assertTrue(agent.reel_cover(info, [{'type': 'reel|trend|cover:card-green'}], pathlib.Path(tmp)))
            self.assertEqual(info['cover_look'], 'card-wind')

    def test_every_photo_in_a_pool_gets_a_turn(self):  # photos come on even turns only, so n % len would skip half an even pool
        pool = [p for p in agent.PHOTOS if p['tag'] == 'pylons']
        used = {(n // 2) % len(pool) for n in range(0, 4 * len(pool), 2)}
        self.assertEqual(used, set(range(len(pool))))

    def test_a_long_title_is_made_smaller_not_cut(self):
        import cover
        from PIL import Image, ImageDraw
        d = ImageDraw.Draw(Image.new('RGB', (cover.W, cover.H)))
        words = 'When is the cleanest time of day to run the washing machine in Britain this winter'
        f, lines = cover.fit(d, words, cover.W - 192)
        self.assertEqual(' '.join(lines), words)


if __name__ == '__main__':
    unittest.main()
