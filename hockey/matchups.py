"""How much the opponent, home ice and back-to-backs change a night's points, and how likely a goalie is to start.

Learned from past seasons, each game seen only through what came before it. Run: python3 -m hockey.matchups [--save]
"""
import json, os, sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date

import numpy as np

from . import espn, model as M, moneypuck as mp, scoring as S

PATH = os.path.join(os.path.dirname(__file__), '..', 'data', 'matchups.json')
TRAIN, TEST = [2016, 2017, 2018, 2019, 2021, 2022, 2023, 2024], [2025, 2026]
RECENT = 2021                   # goalies share the net more than they used to, so start odds use these seasons on
PULL = 25                       # games of an average team mixed into each team's numbers; chosen on training seasons (--pull)


def serial(d):
    return date(d // 10000, d // 100 % 100, d % 100).toordinal()


def team_games(skaters, goalies):
    """[{date, game, team, opp, home, xgf, xga, gf, ga, starter, long}], one per team per game, oldest first."""
    t = {}
    for p in skaters.values():
        for g in p['games']:
            x = t.setdefault((g['game'], g['team']), dict(date=g['date'], game=g['game'], team=g['team'], opp=g['opp'], xgf=0, gf=0, fpF=0, fpD=0, nets=[]))
            x['xgf'] += g['xg']
            x['gf'] += g['g']
            x['fpD' if p['pos'] == 'D' else 'fpF'] += g['fp']
    for k, p in goalies.items():
        for g in p['games']:
            if (g['game'], g['team']) in t:
                t[(g['game'], g['team'])]['nets'].append((g['toi'], k, g))
    out = []
    for (game, team), x in t.items():
        o = t.get((game, x['opp']))
        if o and x['nets']:
            toi, x['starter'], x['net'] = max(x['nets'], key=lambda n: n[0])
            x.update(xga=o['xgf'], ga=o['gf'], long=sum(n[0] for n in x['nets']) > 60.4, home=x['net'].get('home', 0))
            out.append(x)
    return sorted(out, key=lambda x: (x['date'], x['game'], x['team']))


def goalie_points(x, rule):
    """A start's points. A shootout's winner isn't in the file, so a tie counts as half of each."""
    g = x['net']
    saves = max(g['sa'] - g['ga'], 0)
    win, late = rule.get(S.WIN, 0), rule.get(S.OTL, 0)
    end = win if x['gf'] > x['ga'] else (win + late) / 2 if x['gf'] == x['ga'] else late if x['long'] else rule.get(S.LOSS, 0)
    return saves * rule.get(S.SAVES, 0) + g['ga'] * rule.get(S.GA, 0) + end + (rule.get(S.SHUTOUT, 0) if g['ga'] == 0 and g['toi'] > 58 else 0)


NET = ['saves', 'ga', 'win', 'loss', 'late', 'shutout']


def goalie_line(x):
    """The same start, stat by stat, so any league's scoring can be applied. goalie_points is this times the rules."""
    g = x['net']
    win, tie, late = x['gf'] > x['ga'], x['gf'] == x['ga'], x['gf'] < x['ga'] and x['long']
    return [max(g['sa'] - g['ga'], 0), g['ga'], 1.0 if win else .5 if tie else 0.0, float(not (win or tie or late)), 1.0 if late else .5 if tie else 0.0, float(g['ga'] == 0 and g['toi'] > 58)]


class Form:
    """Each team's numbers so far, next to the league's. Start from last season's, faded by PULL."""
    def __init__(self):
        self.n, self.sum = defaultdict(int), defaultdict(lambda: defaultdict(float))
        self.all, self.games = defaultdict(float), 0

    def add(self, x):
        self.n[x['team']] += 1
        self.games += 1
        for k in ('xgf', 'xga', 'fpF', 'fpD'):
            self.sum[x['team']][k] += x[k]
            self.all[k] += x[k]
        for k in 'FD':                         # points this team lets the other side's skaters score
            self.sum[x['opp']]['let' + k] += x['fp' + k]
            self.all['let' + k] += x['fp' + k]

    def __call__(self, team, key):
        """1.0 is an average team; 1.1 is 10% more."""
        usual = self.all[key] / max(self.games, 1) or 1
        return (self.sum[team][key] + PULL * usual) / (self.n[team] + PULL) / usual


def skater_row(form, opp, home, tired, opp_tired, pos):
    return [form(opp, 'xga') - 1, form(opp, 'let' + pos) - 1, home - .5, float(tired), float(opp_tired)]


def goalie_row(form, team, opp, home, tired, opp_tired, own):
    """own: this goalie's points a start next to the usual, already pulled toward it."""
    return [own, form(opp, 'xgf') - 1, form(team, 'xga') - 1, form(team, 'xgf') - 1, form(opp, 'xga') - 1, home - .5, float(tired), float(opp_tired)]


def start_row(share, second, first, started_yesterday):
    """second/first: which night of a back-to-back. Teams usually split those."""
    return [share, share * share, second, first, second * share, first * share, second * started_yesterday]


def replay(season, rule):
    """Walks through a season, keeping what was known before each game beside what happened."""
    sk = M.add_points(mp.skaters(season, season == max(TEST)), rule)
    gl = mp.goalies(season, season == max(TEST))
    homes = {}
    for r in gl.values():
        for g in r['games']:
            homes[(g['game'], g['team'])] = g['home']
    T = team_games(sk, gl)
    level = np.mean([goalie_points(x, rule) for x in T])
    usual = np.mean([goalie_line(x) for x in T], axis=0)
    days = defaultdict(set)
    for x in T:
        days[x['team']].add(serial(x['date']))
    skate = defaultdict(list)
    for k, p in sk.items():
        for g in p['games']:
            skate[(g['game'], g['team'])].append((k, 'D' if p['pos'] == 'D' else 'F', g['fp']))
    form, mine, own, nets = Form(), defaultdict(list), defaultdict(list), defaultdict(list)
    out = {'F': [], 'D': [], 'G': [], 'net': [], 'start': []}
    by_day = defaultdict(list)
    for x in T:
        by_day[x['date']].append(x)
    for d in sorted(by_day):
        n = serial(d)
        for x in by_day[d]:
            tired, opp_tired = n - 1 in days[x['team']], n - 1 in days[x['opp']]
            if form.n[x['team']] >= 10 and form.n[x['opp']] >= 10:
                for k, pos, fp in skate[(x['game'], x['team'])]:
                    if len(mine[k]) >= 10:
                        base = (sum(mine[k]) + 10 * (1.7 if pos == 'F' else 1.6)) / (len(mine[k]) + 10)
                        out[pos].append((base, skater_row(form, x['opp'], x['home'], tired, opp_tired, pos), fp))
                v = own[x['starter']]
                out['G'].append((level, goalie_row(form, x['team'], x['opp'], x['home'], tired, opp_tired, (sum(v) + 20 * level) / (len(v) + 20) - level), goalie_points(x, rule)))
                out['net'].append((None, out['G'][-1][1], np.array(goalie_line(x)) - usual))
                last = nets[x['team']][-12:]
                for k in set(last):
                    out['start'].append((None, start_row(last.count(k) / len(last), float(tired), float(n + 1 in days[x['team']]), float(last[-1] == k)), float(k == x['starter'])))
        for x in by_day[d]:
            form.add(x)
            for k, pos, fp in skate[(x['game'], x['team'])]:
                mine[k].append(fp)
            own[x['starter']].append(goalie_points(x, rule))
            nets[x['team']].append(x['starter'])
    return out | {'season': season}


def job(a):
    global PULL
    PULL = a[2] if len(a) > 2 else PULL
    return replay(*a[:2])


def choose(rule):
    """Compares amounts of PULL by leaving out one training season at a time. Test seasons are never used."""
    for pull in (6, 12, 25, 40, 60):
        with ProcessPoolExecutor(4) as ex:
            parts = list(ex.map(job, [(s, rule, pull) for s in TRAIN]))
        got = [check([p], fit([q for q in parts if q is not p])) for p in parts]
        print(pull, {k: round(float(np.mean([g[k]['error_after'] for g in got])), 4) for k in 'FDG'})


def join(parts, key):
    r = [x for p in parts for x in p[key]]
    return np.array([x[0] or 0 for x in r], float), np.array([x[1] for x in r], float), np.array([x[2] for x in r], float)


def fit(parts):
    out = {}
    for k in 'FD':                                                       # points = usual * (1 + weights . situation)
        b, X, y = join(parts, k)
        A = np.c_[b, X * b[:, None]]
        w = np.linalg.solve(A.T @ A + np.diag([0] + [50.0] * X.shape[1]), A.T @ y)
        out[k] = (w[1:] / w[0]).tolist()
    b, X, y = join(parts, 'G')
    out['G'] = M.ridge(X, y - b, 100).data()                            # above or below that season's usual start
    _, X, y = join(parts, 'net')
    out['net'] = M.ridge(X, y, 100).data()
    _, X, y = join([p for p in parts if p['season'] >= RECENT], 'start')
    out['start'] = M.logistic(X, y, 10).data()
    return out


def factor(w, row):
    return max(.7, 1 + float(np.dot(w, row)))


def check(parts, fitted):
    rep = {}
    for k in 'FD':
        b, X, y = join(parts, k)
        p = b * (1 + X @ np.array(fitted[k]))
        c = b.mean() and y.mean() / b.mean()
        r = p / b
        lo, hi = np.quantile(r, [.2, .8])
        rep[k] = dict(games=len(y), error_before=round(float(np.mean((y - b * c) ** 2)), 4), error_after=round(float(np.mean((y - p * (y.mean() / p.mean())) ** 2)), 4),
                      worst=round(float(y[r <= lo].mean() / b[r <= lo].mean()), 3), best=round(float(y[r >= hi].mean() / b[r >= hi].mean()), 3), said=[round(float(r[r <= lo].mean()), 3), round(float(r[r >= hi].mean()), 3)])
    b, X, y = join(parts, 'G')
    p = b + M.Scaled(**fitted['G'])(X)
    old = b + X[:, 0]
    lo, hi = np.quantile(p, [.2, .8])
    lo2, hi2 = np.quantile(old, [.2, .8])
    rep['G'] = dict(starts=len(y), error_before=round(float(np.mean((y - old) ** 2)), 3), error_after=round(float(np.mean((y - p) ** 2)), 3),
                    worst=round(float(y[p <= lo].mean()), 2), best=round(float(y[p >= hi].mean()), 2), said=[round(float(p[p <= lo].mean()), 2), round(float(p[p >= hi].mean()), 2)],
                    before_worst=round(float(y[old <= lo2].mean()), 2), before_best=round(float(y[old >= hi2].mean()), 2))
    _, X, y = join(parts, 'start')
    p = M.chance(M.Scaled(**fitted['start'])(X))
    rep['start'] = dict(error_before=round(float(np.mean((y - X[:, 0]) ** 2)), 4), error_after=round(float(np.mean((y - p) ** 2)), 4),
                        said=[[round(float(p[(p >= a) & (p < a + .2)].mean()), 2), round(float(y[(p >= a) & (p < a + .2)].mean()), 2)] for a in (0, .2, .4, .6, .8) if ((p >= a) & (p < a + .2)).any()])
    return rep


def load():
    with open(PATH) as f:
        d = json.load(f)
    return dict(F=d['F'], D=d['D'], G=M.Scaled(**d['G']), net=M.Scaled(**d['net']), start=M.Scaled(**d['start'])), d['tested']


def main():
    rule = S.rules(espn.league())
    if '--pull' in sys.argv:
        return choose(rule)
    with ProcessPoolExecutor(4) as ex:
        parts = list(ex.map(job, [(s, rule) for s in TRAIN + TEST]))
    fitted = fit(parts[:len(TRAIN)])
    rep = check(parts[len(TRAIN):], fitted)
    for k, v in rep.items():
        print(k, v)
    print({k: np.round(fitted[k], 3).tolist() for k in 'FD'}, np.round(fitted['G']['w'], 3))
    if '--save' in sys.argv:
        with open(PATH, 'w') as f:
            json.dump(fit(parts) | {'tested': rep}, f, indent=1)


if __name__ == '__main__':
    main()
