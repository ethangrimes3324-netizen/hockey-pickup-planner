"""What a skater should score per game from here, and how likely a lightly owned one is to break out.

Everything is worked out from games before a given day, so the same code runs on past seasons (to test it) and today.
"""
import json, math, os
from datetime import date

import numpy as np

from .moneypuck import fantasy

NAMES = ['season pts', 'last 10 pts', 'last 5 pts', 'last year pts', 'no last year', 'goals', 'expected goals', 'assists', 'shots', 'attempts',
         'high danger', 'hits+blocks', 'minutes', 'minutes trend', 'PP minutes', 'PP trend', 'recent xG', 'recent attempts', 'on-ice luck', 'point share', 'age', 'games']
KEYS = ['fp', 'g', 'a', 'sog', 'hits', 'blk', 'ppp', 'xg', 'att', 'hd', 'toi', 'pptoi']
FADES = ((5, 6), (20, 12), (80, 12))      # (games until a game counts half as much, games of his past seasons mixed in)
WIDE = NAMES + [f'{k}, {w}' for w in ('last 5 or so', 'last 20 or so', 'season', 'past years') for k in KEYS] + ['games last year', 'games year before', 'new team']
MODEL = os.path.join(os.path.dirname(__file__), '..', 'data', 'model.json')
MIN_GAMES = 8


def avg(games, key):
    return sum(g[key] for g in games) / len(games) if games else 0.0


def features(past, last_year, age, level):
    """past: this season's games so far, each with 'fp'. last_year: points per game, or None. level: a typical player's."""
    n, r10, r5 = len(past), past[-10:], past[-5:]
    before = past[:-5] or past
    fp = (sum(g['fp'] for g in past) + 5 * level) / (n + 5)
    ong, ons = sum(g['onG'] for g in past), sum(g['onS'] for g in past)
    pts = sum(g['g'] + g['a1'] + g['a2'] for g in past)
    luck = (ong + 10) / (ons + 105) - 10 / 105          # on-ice shooting, pulled toward average
    share = (pts + 6) / (ong + 10)                      # how often he had a point when his team scored
    return [fp, avg(r10, 'fp'), avg(r5, 'fp'), level if last_year is None else last_year, float(last_year is None),
            avg(past, 'g'), avg(past, 'xg'), sum(g['a1'] + g['a2'] for g in past) / n, avg(past, 'sog'), avg(past, 'att'), avg(past, 'hd'),
            avg(past, 'hits') + avg(past, 'blk'), avg(past, 'toi'), avg(r5, 'toi') - avg(before, 'toi'),
            avg(past, 'pptoi'), avg(r5, 'pptoi') - avg(before, 'pptoi'), avg(r10, 'xg'), avg(r10, 'att'), luck, share, age, float(min(n, 40))]


LINE = ['g', 'a', 'sog', 'hits', 'blk', 'ppp', 'shg', 'sha', 'hat', 'dp']      # a projected game, stat by stat. dp: a defenseman's goals and assists


def stat_line(g, pos):
    a = g['a1'] + g['a2']
    return [g['g'], a, g['sog'], g['hits'], g['blk'], g['ppp'], g['shg'], g['sha'], float(g['g'] >= 3), (g['g'] + a) * (pos == 'D')]


def table(games):
    return np.array([[g['a1'] + g['a2'] if k == 'a' else g[k] for k in KEYS] for g in games], float).reshape(-1, len(KEYS))


class History:
    """What each player's last two seasons say, pulled toward a below-average player when he has few games."""
    def __init__(self, last, before):
        self.last, self.before, self.seen = last, before, {}
        self.usual = {pos: table([g for p in last.values() if (p['pos'] == 'D') == (pos == 'D') for g in p['games']]).mean(0) for pos in 'FD'}

    def season(self, people, k, pos):
        t = table(people.get(k, {}).get('games', []))
        return (t.sum(0) + 20 * .85 * self.usual[pos]) / (len(t) + 20), len(t)

    def __call__(self, k, pos):
        if (k, pos) not in self.seen:
            (a, n), (b, m) = self.season(self.last, k, pos), self.season(self.before, k, pos)
            self.seen[(k, pos)] = (a * (n + 10) + .5 * b * (m + 10)) / (n + 10 + .5 * (m + 10)), n, m
        return self.seen[(k, pos)]

    def wide(self, x, past, k, pos, t=None):
        """x, plus every stat with older games fading at three speeds. t: table(past), if already made."""
        t = table(past) if t is None else t
        old, n, m = self(k, pos)
        ago = np.arange(len(t))[::-1]
        out = [x]
        for half, mix in FADES:
            w = .5 ** (ago / half)
            out.append((w @ t + mix * old) / (w.sum() + mix))
        was = self.last.get(k, {}).get('games')
        return np.concatenate([*out, old, [min(n, 82), min(m, 82), float(not was or was[-1]['team'] != past[-1]['team'])]])


def years(born, day):
    try:
        y, m, d = map(int, born.split('-'))
        return (day - date(y, m, d)).days / 365.25
    except (ValueError, AttributeError):
        return 26.0


class Scaled:
    def __init__(self, mean, sd, w, b):
        self.mean, self.sd, self.w, self.b = map(np.asarray, (mean, sd, w, b))

    def __call__(self, X):
        return (np.asarray(X, float) - self.mean) / self.sd @ self.w + self.b

    def data(self):
        return {k: np.round(getattr(self, k), 6).tolist() for k in ('mean', 'sd', 'w', 'b')}


def scale(X):
    X = np.asarray(X, float)
    sd = X.std(0)
    return X.mean(0), np.where(sd > 1e-9, sd, 1)


def ridge(X, y, lam=300.0, weight=None):
    X, y = np.asarray(X, float), np.asarray(y, float)
    w = np.ones(len(y)) if weight is None else np.asarray(weight, float)
    w = w / w.mean()
    m, s = np.average(X, axis=0, weights=w), scale(X)[1]
    Z, mid = (X - m) / s, np.average(y, weights=w, axis=0)
    W = Z * w[:, None]
    return Scaled(m, s, np.linalg.solve(W.T @ Z + lam * np.eye(Z.shape[1]), W.T @ (y - mid)), mid)


def logistic(X, y, lam=30.0, steps=25):
    m, s = scale(X)
    Z = np.c_[(np.asarray(X) - m) / s, np.ones(len(y))]
    y, w, reg = np.asarray(y, float), np.zeros(Z.shape[1]), lam * np.eye(Z.shape[1])
    reg[-1, -1] = 0
    for _ in range(steps):
        p = 1 / (1 + np.exp(-Z @ w))
        w -= np.linalg.solve((Z * (p * (1 - p))[:, None]).T @ Z + reg, Z.T @ (p - y) + reg @ w)
    return Scaled(m, s, w[:-1], w[-1])


def chance(v):
    return 1 / (1 + np.exp(-v))


def save(models, about):
    os.makedirs(os.path.dirname(MODEL), exist_ok=True)
    with open(MODEL, 'w') as f:
        json.dump({'about': about, 'models': {k: m.data() for k, m in models.items()}}, f, indent=1)


def load():
    with open(MODEL) as f:
        d = json.load(f)
    return {k: Scaled(**m) for k, m in d['models'].items()}, d['about']


def add_points(people, rule):
    for p in people.values():
        d = p['pos'] == 'D'
        for g in p['games']:
            g['fp'] = fantasy(g, rule, d)
    return people


def season_average(people, least=20):
    return {k: avg(p['games'], 'fp') for k, p in people.items() if len(p['games']) >= least}
