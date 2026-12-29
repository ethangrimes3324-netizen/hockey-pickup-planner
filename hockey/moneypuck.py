"""MoneyPuck's game-by-game files (free for non-commercial use, credit MoneyPuck.com), cut down to what we use."""
import csv, io, os, pickle, time, urllib.request, zipfile
from collections import defaultdict

BASE = 'https://peter-tanner.com/moneypuck/downloads/seasonPlayersSummary'
BIOS = 'https://moneypuck.com/moneypuck/playerData/playerBios/allPlayersLookup.csv'
CACHE = os.path.join(os.path.dirname(__file__), '..', 'cache')
WANT = ['icetime', 'I_F_goals', 'I_F_primaryAssists', 'I_F_secondaryAssists', 'I_F_shotsOnGoal', 'I_F_hits',
        'shotsBlockedByPlayer', 'I_F_xGoals', 'I_F_shotAttempts', 'I_F_highDangerShots', 'OnIce_F_goals', 'OnIce_F_shotsOnGoal']


def fetch(url, path, max_age=None):
    """Download once; again only when older than max_age seconds."""
    path = os.path.join(CACHE, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path) and (max_age is None or time.time() - os.path.getmtime(path) < max_age):
        return path
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (personal fantasy hockey tool)'})
    with urllib.request.urlopen(req, timeout=120) as r, open(path + '.part', 'wb') as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    os.replace(path + '.part', path)
    return path


def rows(path):
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.endswith('.csv'))
        with z.open(name) as f:
            yield from csv.reader(io.TextIOWrapper(f, 'utf8'))


def skaters(season, current=False):
    """{player id: {'name','pos','games':[game, ...]}}, games oldest first."""
    src = fetch(f'{BASE}/skaters/{season}.zip', f'skaters-{season}.zip', 6 * 3600 if current else None)
    pkl = src.replace('.zip', '.pkl')
    if os.path.exists(pkl) and os.path.getmtime(pkl) >= os.path.getmtime(src):
        with open(pkl, 'rb') as f:
            return pickle.load(f)
    it = rows(src)
    col = {n: i for i, n in enumerate(next(it))}
    c = [col[w] for w in WANT]
    pid, gid, sit = col['playerId'], col['gameId'], col['situation']
    people, games = {}, defaultdict(dict)
    for r in it:
        s = r[sit]
        if s not in ('all', '5on4', '4on5'):
            continue
        games[(r[pid], r[gid])][s] = [float(r[i] or 0) for i in c]
        if s == 'all':
            people.setdefault(r[pid], {'name': r[col['name']], 'pos': r[col['position']], 'games': []})
            games[(r[pid], r[gid])]['info'] = (int(r[col['gameDate']]), r[col['playerTeam']], r[col['opposingTeam']], float(r[col['iceTimeRank']] or 0))
    none = [0.0] * len(WANT)
    for (p, g), x in games.items():
        if 'all' not in x or x['all'][0] <= 0:
            continue
        a, pp, sh = x['all'], x.get('5on4', none), x.get('4on5', none)
        date, team, opp, rank = x['info']
        people[p]['games'].append(dict(
            date=date, game=g, team=team, opp=opp, rank=rank, toi=a[0] / 60, pptoi=pp[0] / 60, g=a[1], a1=a[2], a2=a[3], sog=a[4],
            hits=a[5], blk=a[6], xg=a[7], att=a[8], hd=a[9], onG=a[10], onS=a[11], ppp=pp[1] + pp[2] + pp[3],
            shg=sh[1], sha=sh[2] + sh[3]))
    for p in people.values():
        p['games'].sort(key=lambda g: (g['date'], g['game']))
    people = {k: v for k, v in people.items() if v['games']}
    with open(pkl, 'wb') as f:
        pickle.dump(people, f)
    return people


def goalies(season, current=False):
    it = rows(fetch(f'{BASE}/goalies/{season}.zip', f'goalies-{season}.zip', 6 * 3600 if current else None))
    col = {n: i for i, n in enumerate(next(it))}
    out = {}
    for r in it:
        if r[col['situation']] != 'all' or not float(r[col['icetime']] or 0):
            continue
        p = out.setdefault(r[col['playerId']], {'name': r[col['name']], 'pos': 'G', 'games': []})
        p['games'].append(dict(date=int(r[col['gameDate']]), game=r[col['gameId']], team=r[col['playerTeam']], opp=r[col['opposingTeam']],
                               home=float(r[col['home_or_away']] == 'HOME'), toi=float(r[col['icetime']]) / 60, ga=float(r[col['goals']]), xga=float(r[col['xGoals']]), sa=float(r[col['ongoal']])))
    for p in out.values():
        p['games'].sort(key=lambda g: (g['date'], g['game']))
    return out


def lines(season, current=True):
    """{(game, team): [(set of last names, minutes), ...]} for forward lines at 5-on-5, most used first."""
    it = rows(fetch(f'{BASE}/lines/{season}.zip', f'lines-{season}.zip', 6 * 3600 if current else None))
    col = {n: i for i, n in enumerate(next(it))}
    out = defaultdict(list)
    for r in it:
        if r[col['position']] == 'line' and r[col['situation']] == '5on5':
            out[(r[col['gameId']], r[col['playerTeam']])].append((r[col['lineId']], r[col['name']], float(r[col['icetime']]) / 60))
    for v in out.values():
        v.sort(key=lambda x: -x[2])
    return out


def bios():
    with open(fetch(BIOS, 'bios.csv', 7 * 86400), encoding='utf8') as f:
        return {r['playerId']: r for r in csv.DictReader(f)}


def fantasy(g, rule, defense):
    """One game's points under the league's rules."""
    from . import scoring as S
    a = g['a1'] + g['a2']
    pts = (g['g'] * rule.get(S.GOALS, 0) + a * rule.get(S.ASSISTS, 0) + g['sog'] * rule.get(S.SHOTS, 0) + g['hits'] * rule.get(S.HITS, 0)
           + g['blk'] * rule.get(S.BLOCKS, 0) + g['ppp'] * rule.get(S.PPP, 0) + g['shg'] * rule.get(S.SHG, 0) + g['sha'] * rule.get(S.SHA, 0))
    if g['g'] >= 3:
        pts += rule.get(S.HATS, 0)
    return pts + ((g['g'] + a) * rule.get(S.DEF_POINTS, 0) if defense else 0)
