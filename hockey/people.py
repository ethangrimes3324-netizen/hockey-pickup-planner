"""What can be said about NHL players whatever league you're in: who's who, their roles, and why they may rise or cool off."""
import json, os
from collections import Counter, defaultdict
from zoneinfo import ZoneInfo

from . import espn, model as M

EAST = ZoneInfo('America/New_York')
HURT = {'OUT', 'INJURY_RESERVE', 'SUSPENSION'}


def match(players, skaters, goalies):
    """{ESPN id: MoneyPuck id}. MoneyPuck drops accented letters, so 'Sttzle' has to find 'Stutzle'."""
    pool = defaultdict(list)
    for src in (skaters, goalies):
        for k, p in src.items():
            pool[p['pos'] if p['pos'] in 'DG' else 'F'].append((espn.plain(p['name']), p['games'][-1]['team'], k))

    def inside(short, full):
        it = iter(full)
        return all(c in it for c in short)
    out, used = {}, set()
    for loose in (False, True):
        for p in players:
            if p['id'] in out:
                continue
            name, team = espn.plain(p['name']), p['team']
            if loose:
                hits = [x for x in pool[p['group']] if x[2] not in used and x[1] == team and 0 < len(name) - len(x[0]) <= 3 and x[0][:2] == name[:2] and inside(x[0], name)]
            else:
                hits = [x for x in pool[p['group']] if x[0] == name and x[2] not in used]
                if len(hits) > 1:
                    hits = [x for x in hits if x[1] == team]
            if len(hits) == 1:
                out[p['id']] = hits[0][2]
                used.add(hits[0][2])
    return out


def clock(m):
    return f'{int(m)}:{int(m % 1 * 60):02d}'


def roles(skaters, line_file):
    """Each skater's forward line and power-play unit in his team's last few games, and before that."""
    team_games = defaultdict(set)
    pp = defaultdict(list)
    for k, p in skaters.items():
        for g in p['games']:
            team_games[g['team']].add((g['date'], g['game']))
            pp[(g['game'], g['team'])].append((g['pptoi'], k))
    unit = {}
    for key, v in pp.items():
        total = sum(t for t, _ in v)
        for i, (t, k) in enumerate(sorted(v, reverse=True)):
            unit[(key[0], k)] = 0 if total < 5 else 1 if i < 5 else 2 if i < 10 and t > .3 else 3      # under a minute of PP says nothing
    out = {}
    for k, p in skaters.items():
        seen = []
        for g in p['games'][-15:]:
            mine = next(((i, n) for i, n in enumerate(first_four(line_file.get((g['game'], g['team']), []))) if pid_in(k, n[0])), None)
            seen.append((mine[0] + 1 if mine else None, mine[1][1] if mine else None, unit.get((g['game'], k), 0)))
        now, then = seen[-3:], seen[:-3]
        line = Counter(a for a, _, _ in now if a).most_common(1)
        was = Counter(a for a, _, _ in then if a).most_common(1)
        n_line = line[0] if line else (None, 0)
        units, old = [c for _, _, c in now if c], [c for _, _, c in then if c]
        out[k] = dict(line=n_line[0] if n_line[1] >= 2 else None, was=was[0][0] if was else None,
                      mates=next((b for a, b, _ in reversed(now) if a and a == n_line[0]), None),
                      pp=1 if len(units) >= 2 and units.count(1) >= 2 else 2 if units.count(2) + units.count(1) >= 2 else 0,
                      pp_was=round(old.count(1) / len(old), 2) if old else None)
    return out


def first_four(lines):
    """The four main trios: the most used, skipping any that shares a player with one already counted."""
    got, used = [], set()
    for l in lines:
        ids = {l[0][i:i + 7] for i in range(0, 21, 7)}
        if ids & used:
            continue
        used |= ids
        got.append(l)
        if len(got) == 4:
            break
    return got


def pid_in(pid, line_id):
    return pid in {line_id[i:i + 7] for i in range(0, len(line_id), 7)}


def reasons(p, g, role, out_mates):
    """Plain-word reasons, strongest first."""
    r, l5, before, last15 = [], g[-5:], g[:-5], g[-15:]
    toi, toi0, pt, pt0 = M.avg(l5, 'toi'), M.avg(before, 'toi'), M.avg(l5, 'pptoi'), M.avg(before, 'pptoi')
    if before and toi - toi0 >= 1:
        r.append((toi - toi0, f'Ice time is up: {clock(toi)} a game over his last 5, from {clock(toi0)} before'))
    if role.get('pp') == 1 and (role.get('pp_was') or 0) < .5 and role.get('pp_was') is not None:
        r.append((3, 'New to the first power play'))
    elif role.get('pp') == 1:
        r.append((1.2, f'On the first power play ({clock(pt)} a game lately)'))
    elif before and pt - pt0 >= .5:
        r.append((1.5, f'More power-play time: {clock(pt)} a game, from {clock(pt0)}'))
    if role.get('line') in (1, 2) and role.get('was') and role['line'] < role['was']:
        r.append((2.5, f"Moved up to line {role['line']} from line {role['was']}" + (f" ({role['mates'].replace('-', ', ')})" if role.get('mates') else '')))
    elif role.get('line') == 1:
        r.append((1, 'Plays on the top line'))
    xg, goals = sum(x['xg'] for x in last15), sum(x['g'] for x in last15)
    if xg - goals >= 1.5:
        n = int(goals)
        r.append((xg - goals, f"Due for goals: {n} in his last {len(last15)} games on chances worth {xg:.1f}"))
    ong, ons = sum(x['onG'] for x in g), sum(x['onS'] for x in g)
    if ons >= 120 and ong / ons < .075:
        r.append((1.3, f'Bad luck: his team scores on just {100 * ong / ons:.1f}% of shots with him out there (about 10% is normal)'))
    if M.avg(g[-10:], 'sog') >= 2.7:
        r.append((1, f"Shoots a lot: {M.avg(g[-10:], 'sog'):.1f} shots a game over his last 10"))
    if M.avg(g, 'hits') + M.avg(g, 'blk') >= 3:
        r.append((.9, f"Steady points from {M.avg(g, 'hits') + M.avg(g, 'blk'):.1f} hits and blocks a game"))
    big = 22 if p['group'] == 'D' else 18.5
    if toi >= big and toi - toi0 < 1:
        r.append((.8, f'Plays big minutes: {clock(toi)} a game over his last 5'))
    if out_mates and (role.get('pp') or toi - toi0 > .3):
        r.append((1.1, f"Room to step up while {' and '.join(out_mates[:2])} {'is' if len(out_mates) == 1 else 'are'} out"))
    if p['age'] and p['age'] < 23.5:
        r.append((1, f"Still improving at {int(p['age'])}"))
    here = M.avg(g, 'fp')
    if len(r) < 2 and p['proj'] - here >= .08:
        r.append((.5, f"His shots, chances and minutes point to {p['proj']:.1f} points a game, above his {here:.1f} so far"))
    return [t for _, t in sorted(r, key=lambda x: -x[0])][:4]


COOLING = .2      # in past seasons, regulars expected to drop this much a game did so 3 times in 4


def cooling(p, g, role):
    """Why a player's points should drop, for one the model expects to cool off."""
    r, last15 = [], g[-15:]
    ong, ons = sum(x['onG'] for x in g), sum(x['onS'] for x in g)
    goals, xg = sum(x['g'] for x in g), sum(x['xg'] for x in g)
    drop = M.avg(g[:-5], 'toi') - M.avg(g[-5:], 'toi')
    if goals - xg >= 3:
        r.append(f'Scoring more than his chances: {int(goals)} goals on chances worth {xg:.1f}')
    if ons >= 120 and ong / ons >= .115:
        r.append(f'Good luck: his team scores on {100 * ong / ons:.1f}% of shots with him out there (about 10% is normal)')
    if drop >= 1:
        r.append(f"Ice time is down: {clock(M.avg(g[-5:], 'toi'))} a game over his last 5, from {clock(M.avg(g[:-5], 'toi'))}")
    if (role.get('pp_was') or 0) >= .5 and role.get('pp') != 1:
        r.append('Lost his spot on the first power play')
    return r or ['His shots, chances and minutes point to fewer points than he has been getting']


def replayed():
    """Points a week each way of managing added over making no pickups, across past seasons (hockey/replay.py --save)."""
    with open(os.path.join(os.path.dirname(M.MODEL), 'replay.json')) as f:
        d = json.load(f)
    return dict(seasons=d['seasons'], ways=[[label, d['all'][k]['gap']] for label, k in (('This plan', 'in use now'), ('This week only', 'this week only'), ('By season average', 'same planner, season averages'))])
