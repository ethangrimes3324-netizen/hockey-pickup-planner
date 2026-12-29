"""ESPN stat numbers, and points under the league's own rules."""
SAVES, WIN, LOSS, GA, SHUTOUT, OTL = 3, 1, 2, 4, 7, 9
GOALS, ASSISTS, SHG, SHA, HATS, SHOTS, HITS, BLOCKS, PPP = 13, 14, 20, 21, 28, 29, 31, 32, 38
STARTS, GAMES = 0, 30
DEF_POINTS = 33  # goals + assists by a defenseman; ESPN sends it for defensemen only
KNOWN = {SAVES, WIN, LOSS, GA, SHUTOUT, OTL, GOALS, ASSISTS, SHG, SHA, HATS, SHOTS, HITS, BLOCKS, PPP, DEF_POINTS}


def rules(league):
    items = league['settings']['scoringSettings']['scoringItems']
    out = {i['statId']: i['points'] for i in items if i['points']}
    unknown = set(out) - KNOWN
    if unknown:
        raise ValueError(f'The league scores stats this tool does not know: {sorted(unknown)}')
    return out


def points(stats, rule):
    """stats is {stat number: amount}; keys may be text, as ESPN sends them."""
    return sum(v * rule.get(int(k), 0) for k, v in stats.items())
