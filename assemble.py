"""Fill template.html with the data build.py fetched. Kept apart from build.py so tests can build the page from fixed data offline."""
import json, pathlib

HERE = pathlib.Path(__file__).resolve().parent


def page(snapshot, m, lookup, member, gas, regions_svg=None):
    """snapshot, m (map.json), lookup: dicts. member, gas: the JSON text of member.json and gas.json. Returns the page HTML."""
    import places as _places
    page = (HERE / 'template.html').read_text(encoding='utf8')
    for key in ('fuels', 'all'):
        page = page.replace('<!--MAP_%s-->' % key.upper(), m[key])
    page = page.replace('<!--REGIONS_SVG-->', regions_svg if regions_svg is not None else (HERE / 'regions.svg').read_text(encoding='utf8'))
    page = page.replace('/*GEO*/null/*END*/', json.dumps(m['geo'], separators=(',', ':')))
    page = page.replace('/*SNAPSHOT*/null/*END*/', json.dumps(snapshot, separators=(',', ':')))
    page = page.replace('/*LOOKUP*/null/*END*/', json.dumps(lookup, separators=(',', ':')))
    page = page.replace('/*MEMBER*/null/*END*/', member)
    page = page.replace('/*GAS*/null/*END*/', gas)
    page = page.replace('/*AREA_NAMES*/{}/*END*/', json.dumps(_places.AREAS, separators=(',', ':')))
    page = page.replace('/*AREA_SLUGS*/{}/*END*/', json.dumps({k: _places.slug(v) for k, v in _places.AREAS.items()}, separators=(',', ':')))  # shared links go to the area page, whose preview names the place
    config = json.loads((HERE / 'site_config.json').read_text(encoding='utf8'))
    page = page.replace("/*API*/''/*END*/", json.dumps(config['api'].rstrip('/')))
    page = page.replace('/*FACTS*/[]/*END*/', json.dumps(json.loads((HERE / 'facts.json').read_text(encoding='utf8')), separators=(',', ':')))
    page = page.replace('/*ALERTS*/false/*END*/', 'true' if config.get('alerts') else 'false')
    return page
