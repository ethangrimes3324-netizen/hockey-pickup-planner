"""Reads the league from ESPN. Only the league's number is used: no sign-in, and nothing is ever changed."""
import http.client, json, re, time, unicodedata, urllib.error, urllib.request
from datetime import date, timedelta

try:
    from .mine import LEAGUE, TEAM                             # the private tool's league; the public one has none
except ImportError:
    LEAGUE = TEAM = None
SEASON = 2027
API = f'https://lm-api-reads.fantasy.espn.com/apis/v3/games/fhl/seasons/{SEASON}'
F, D, G, UTIL, BENCH, IR = 3, 4, 5, 6, 7, 8
DAY_ONE = date(2026, 9, 29)  # ESPN's scoring period 1
POS = {1: 'C', 2: 'LW', 3: 'RW', 4: 'D', 5: 'G'}
TEAMS = {'LA': 'LAK', 'NJ': 'NJD', 'SJ': 'SJS', 'TB': 'TBL', 'UTAH': 'UTA', 'UTH': 'UTA', 'WAS': 'WSH', 'CLS': 'CBJ', 'MON': 'MTL', 'NAS': 'NSH'}


def ask(path, filt=None):
    head = {'User-Agent': 'Mozilla/5.0 (personal fantasy hockey tool)'}
    if filt:
        head['X-Fantasy-Filter'] = json.dumps(filt)
    for wait in (2, 8, None):                                  # a dropped connection or a busy server gets two more tries
        try:
            with urllib.request.urlopen(urllib.request.Request(API + path, headers=head), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429 or wait is None:
                raise
        except (http.client.HTTPException, OSError, ValueError):
            if wait is None:
                raise
        time.sleep(wait)


def league():
    return ask(f'/segments/0/leagues/{LEAGUE}?view=mSettings&view=mTeam&view=mRoster&view=mMatchupScore&view=mStatus')


def players(n=1000):
    """Every player worth knowing about, most owned first."""
    d = ask(f'/segments/0/leagues/{LEAGUE}?view=kona_player_info', {'players': {'limit': n, 'sortPercOwned': {'sortPriority': 1, 'sortAsc': False}}})
    return d['players']


def everyone(n=1000):
    """The same players with no league attached."""
    return ask('/segments/0/leaguedefaults/1?view=kona_player_info', {'players': {'limit': n, 'sortPercOwned': {'sortPriority': 1, 'sortAsc': False}}})['players']


def pro_teams():
    return ask('?view=proTeamSchedules_wl')['settings']['proTeams']


def abbrev(a):
    a = a.upper()
    return TEAMS.get(a, a)


def day_of(period):
    return DAY_ONE + timedelta(days=period - 1)


def period_of(day):
    return (day - DAY_ONE).days + 1


def plain(name):
    """A name with no accents, dots or capitals, so two sources can be matched."""
    s = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z]', '', s)
