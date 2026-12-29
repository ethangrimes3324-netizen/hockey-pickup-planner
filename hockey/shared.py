"""Writes site/index.html and site/nhl.json: everything about NHL players that's the same for every fantasy league.

python3 -m hockey.shared

Projections are kept stat by stat, so the visitor's browser can apply any points league's scoring. No fantasy team is in the file.
"""
import json, os, re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import numpy as np

from . import espn, matchups, model as M, moneypuck as mp, people as B, scoring as S

PATH = os.path.join(os.path.dirname(__file__), '..', 'site', 'nhl.json')
IDS = dict(g=S.GOALS, a=S.ASSISTS, sog=S.SHOTS, hits=S.HITS, blk=S.BLOCKS, ppp=S.PPP, shg=S.SHG, sha=S.SHA, hat=S.HATS, dp=S.DEF_POINTS)
NET = dict(saves=S.SAVES, ga=S.GA, win=S.WIN, loss=S.LOSS, late=S.OTL, shutout=S.SHUTOUT)
TYPICAL = 100                                                  # the best this many skaters set the scale of a league's points


def r(x, n=3):
    return [r(v, n) for v in x] if isinstance(x, (list, tuple, np.ndarray)) else round(float(x), n)


def read():
    year = espn.SEASON - 1
    with ThreadPoolExecutor(8) as ex:
        jobs = [ex.submit(f, *a) for f, *a in ((espn.everyone,), (espn.pro_teams,), (mp.skaters, year, True), (mp.goalies, year, True), (mp.lines, year), (mp.skaters, year - 1), (mp.bios,), (mp.skaters, year - 2))]
        return [j.result() for j in jobs]


def shared(now=None, source=None):
    now = now or datetime.now(B.EAST)
    raw, pros, sk, gl, line_file, last, bios, older = source or read()
    models, about = M.load()
    rule = {int(k): v for k, v in about['rules'].items()}      # the reference scoring: the models' features are measured in it
    for people in (sk, last, older):
        M.add_points(people, rule)
    history, ly = M.History(last, older), M.season_average(last)
    today = now.date()
    period = espn.period_of(today)
    team = {t['id']: espn.abbrev(t['abbrev']) for t in pros}
    games = defaultdict(dict)
    for t in pros:
        for d, gs in t.get('proGamesByScoringPeriod', {}).items():
            for g in gs:
                home = g['homeProTeamId'] == t['id']
                games[team[t['id']]][int(d)] = (team.get(g['awayProTeamId'] if home else g['homeProTeamId'], '?'), home, g['date'], str(g['id']))
    players = [dict(id=e['id'], name=e['player']['fullName'], pos=espn.POS.get(e['player']['defaultPositionId'], '?'), team=team.get(e['player'].get('proTeamId'), 'FA'),
                    status=e['player'].get('injuryStatus', 'ACTIVE')) for e in raw]
    for p in players:
        p['group'] = p['pos'] if p['pos'] in 'DG' else 'F'
    ids = B.match(players, sk, gl)
    role = B.roles(sk, line_file)
    level = {g: float(np.median([v for k, v in ly.items() if (last[k]['pos'] == 'D') == (g == 'D')])) for g in 'FD'}
    usual = {g: np.mean([M.stat_line(x, g) for p in last.values() if (p['pos'] == 'D') == (g == 'D') for x in p['games']], axis=0) for g in 'FD'}
    out_now = defaultdict(list)
    for p in players:
        k = ids.get(p['id'])
        if p['status'] in B.HURT and k in sk and p['group'] == 'F' and M.avg(sk[k]['games'], 'pptoi') > 1.8:
            out_now[p['team']].append(p['name'].split(' ', 1)[-1])

    out = {}
    for p in players:
        k, g = ids.get(p['id']), p['group']
        if not k:
            continue
        if g == 'G':
            out[p['id']] = {}
            continue
        past = sk[k]['games'] if k in sk else []
        if not past:
            continue
        born = bios.get(k, {}).get('birthDate')
        p['age'] = M.years(born, today) if born else None
        c = {}
        if len(past) >= M.MIN_GAMES:
            x = M.features(past, ly.get(k), p['age'] or 26, level[g])
            line = models['line ' + g]([history.wide(x, past, k, g)])[0]
            if past[-1]['date'] >= int((today - timedelta(days=10)).strftime('%Y%m%d')):
                c['chance'] = r(M.chance(models['breakout ' + g]([x])[0]))
                p['proj'] = -9                                 # the browser adds the reason that needs the league's points
                c['why'] = B.reasons(p, past, role.get(k, {}), [n for n in out_now[p['team']] if n != p['name'].split(' ', 1)[-1]])
        else:
            before = [M.stat_line(x, g) for x in last.get(k, {}).get('games', [])]
            base = (np.sum(before, axis=0) + 20 * usual[g] * .85) / (len(before) + 20) if before else usual[g] * .8
            line = (np.sum([M.stat_line(x, g) for x in past], axis=0) + 25 * base) / (len(past) + 25)
        c['line'] = r(np.maximum(line, 0), 4)
        q = role.get(k, {})
        c.update(age=int(p['age']) if p['age'] else None, last=[r(M.stat_line(x, g), 0) for x in past[-10:]], role=[q.get('line'), q.get('mates'), q.get('pp')],
                 toi=[B.clock(M.avg(past, 'toi')), B.clock(M.avg(past[-5:], 'toi'))], pptoi=[B.clock(M.avg(past, 'pptoi')), B.clock(M.avg(past[-5:], 'pptoi'))],
                 sog=[r(M.avg(past, 'sog'), 1), r(M.avg(past[-10:], 'sog'), 1)], goals=int(sum(x['g'] for x in past)), xg=r(sum(x['xg'] for x in past), 1))
        if len(past) >= 15:
            c['cool'] = B.cooling(p, past, q)
        out[p['id']] = c

    # every team's nights: how much each one helps or hurts, by position
    w, _ = matchups.load()
    form, nets = matchups.Form(), defaultdict(list)
    back = {v: str(k) for k, v in ids.items()}
    for x in matchups.team_games(sk, gl):
        form.add(x)
        nets[x['team']].append(back.get(x['starter'], '0'))
    net = w['net']
    share = net.w / net.sd[:, None]
    base = net.b - net.mean @ share
    nights = {}
    for t, mine in games.items():
        if t == 'FA':
            continue
        nights[t] = {}
        for d, (opp, home, start, gid) in sorted(mine.items()):
            row = [opp, int(home), start, gid]
            if d >= period and opp in games:
                tired, theirs = d - 1 in mine, d - 1 in games[opp]
                row += [r(matchups.factor(w[g], matchups.skater_row(form, opp, home, tired, theirs, g))) for g in 'FD']
                row.append(r(np.array(matchups.goalie_row(form, t, opp, home, tired, theirs, 0)) @ share + base))
            nights[t][d] = row
    ref = np.array([rule.get(IDS[k], 0) for k in M.LINE])
    best = sorted((float(np.dot(c['line'], ref)) for c in out.values() if 'line' in c), reverse=True)[:TYPICAL]
    s = w['start']
    return dict(made=now.isoformat(timespec='minutes'), day=period, season=espn.SEASON, first_date=espn.DAY_ONE.isoformat(), latest=max(p['games'][-1]['date'] for p in sk.values()),
                teams={str(k): v for k, v in team.items()}, ids=[IDS[k] for k in M.LINE], net=[NET[k] for k in matchups.NET],
                typical=round(sum(best) / len(best), 4), own=r(share[0] @ np.array([rule.get(NET[k], 0) for k in matchups.NET]), 4),
                start=dict(mean=r(s.mean, 5), sd=r(s.sd, 5), w=r(s.w, 5), b=r(float(s.b), 5)), nets={t: v[-12:] for t, v in nets.items()}, nights=nights, players=out,
                tested=about['held_out'], replay=B.replayed())


def page():
    """site/index.html: the same page as the private one, with the engine that reads any league."""
    here = os.path.dirname(PATH)
    with open(os.path.join(here, '..', 'page', 'index.html')) as f:
        s = f.read()
    assert s.count('<script>\n{') == 1
    about = 'Paste your ESPN fantasy hockey league and get your own plan: pickups, lineup fixes, breakouts and trades.'
    s, n = re.subn(r'<meta name="claude:search"[^>]*>', f'<meta name="description" content="{about}"><meta property="og:title" content="Hockey pickup planner"><meta property="og:description" content="{about}">', s)
    assert n == 1
    with open(os.path.join(here, 'index.html'), 'w') as f:
        f.write(s.replace('<script>\n{', '<script src="engine.js"></script>\n<script>\n{'))


def main():
    d = shared()
    if len(d['players']) < 500 or len(d['nights']) != 32:
        raise SystemExit(f"STOP: {len(d['players'])} players and {len(d['nights'])} teams doesn't look right")
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, 'w') as f:
        json.dump(d, f, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    page()
    print(d['made'], len(d['players']), 'players, typical', d['typical'], 'own', d['own'], round(os.path.getsize(PATH) / 1024), 'KB')


if __name__ == '__main__':
    main()
