"""Fetch the government's list of power stations (DUKES table 5.11, published each July) and keep the sites of 10 MW and up in
data/dukes_stations.json: name, technology, capacity, year commissioned, company and position. The station pages use it for
'Year opened'. Run by monthly.yml (pip install openpyxl). Usage: python tools/fetch_dukes.py [path-to-xlsx]"""
import io, json, pathlib, sys, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = 'https://www.gov.uk/api/content/government/statistics/electricity-chapter-5-digest-of-united-kingdom-energy-statistics-dukes'
UA = {'User-Agent': 'wheresmyenergy/1.0'}


def xlsx_bytes():
    if sys.argv[1:]:
        return pathlib.Path(sys.argv[1]).read_bytes()
    with urllib.request.urlopen(urllib.request.Request(PAGE, headers=UA), timeout=60) as r:
        page = json.load(r)
    url = next(a['url'] for a in page['details']['attachments'] if '5.11' in (a.get('title') or '') and a['url'].endswith('.xlsx'))
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


def main():
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes()), read_only=True, data_only=True)
    ws = wb['5.11 Full list']
    rows = ws.iter_rows(values_only=True)
    head = None
    for r in rows:
        if r and r[1] == 'Site Name':
            head = [str(c or '').split(' [')[0].strip() for c in r]
            break
    col = {h: i for i, h in enumerate(head)}
    out = []
    for r in rows:
        try:
            mw = float(r[col['InstalledCapacity (MW)']] or 0)
            x, y = float(r[col['X-Coordinate']]), float(r[col['Y-Coordinate']])
        except (TypeError, ValueError):
            continue
        if mw < 10 or r[col['Country']] == 'Northern Ireland':
            continue
        year = str(r[col['Year Commissioned']] or '').strip()[:4]
        out.append({'name': str(r[col['Site Name']]).strip(), 'tech': r[col['Technology']], 'type': r[col['Type']], 'fuel': r[col['Primary Fuel']],
                    'mw': round(mw, 1), 'year': int(year) if year.isdigit() else None, 'company': str(r[col['Company Name']] or '').strip(),
                    'x': round(x), 'y': round(y)})
    (ROOT / 'data' / 'dukes_stations.json').write_text(json.dumps({'source': 'DESNZ, Digest of UK Energy Statistics, table 5.11 (power stations in the UK, as at May each year)',
                                                                  'stations': out}, ensure_ascii=False, indent=0), encoding='utf-8')
    print(len(out), 'sites')


if __name__ == '__main__':
    main()
