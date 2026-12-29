// Turns one ESPN points league plus nhl.json into the page's advice. Runs in the visitor's browser: nothing about their league is sent anywhere but ESPN.
// It follows hockey/build.py, planner.py and season.py; tests/agree.sh checks the two agree on the live league.
(root => {
const C = 0, LW = 1, RW = 2, F = 3, D = 4, G = 5, UTIL = 6, BENCH = 7, IR = 8;
const SLOT = {0: 'C', 1: 'LW', 2: 'RW', 3: 'F', 4: 'D', 5: 'G', 6: 'Util'}, POS = {1: 'C', 2: 'LW', 3: 'RW', 4: 'D', 5: 'G'};
const HURT = new Set(['OUT', 'INJURY_RESERVE', 'SUSPENSION']), NAMED = {CONFIRMED: .98, EXPECTED: .85, NOTSTARTING: .03};
const LATER = .7, WORTH = .75, SPREAD = {F: 1.27, D: .98}, GOALIE = 19, REFERENCE = 2.2;
const POINTS = new Set(['H2H_POINTS', 'TOTAL_SEASON_POINTS']);
const API = s => `https://lm-api-reads.fantasy.espn.com/apis/v3/games/fhl/seasons/${s}/segments/0/leagues/`;
const sum = l => l.reduce((a, b) => a + b, 0), r1 = v => Math.round(v * 10) / 10, r2 = v => Math.round(v * 100) / 100;
const mid = l => {const s = [...l].sort((a, b) => a - b), n = s.length; return n ? (s[(n - 1) >> 1] + s[n >> 1]) / 2 : 0};
const range = (a, b) => {const o = []; for (let i = a; i < b; i++) o.push(i); return o};
class Problem extends Error {}

// ---- reading what someone typed, and their league ----
const readLink = text => {
  let t = String(text || '').normalize('NFKC').trim();
  try {t = decodeURIComponent(t)} catch {}
  if (/espn\.com\/(fantasy\/)?(football|basketball|baseball|womens-basketball)/i.test(t)) throw new Problem('That’s a league for another sport. This tool only does hockey.');
  if (/yahoo|sleeper|fantrax|cbssports/i.test(t)) throw new Problem('This only works with ESPN leagues for now.');
  const m = /team(?:Id)?\W{0,3}(\d{1,3})(?!\d)/i.exec(t), named = /league(?:\s*(?:Id|number|no\.?))?\W{0,3}(\d{2,})/i.exec(t), link = /https?:|espn\.com/i.test(t);
  // no "leagueId=": the longest number that could be one, allowing 123 456 789 and 123,456,789
  const loose = [...(link ? (/espn\.com\/[^?#]*/i.exec(t) || [''])[0] : t.replace(/(\d)[ ,.](?=\d{3}(?!\d))/g, '$1')).matchAll(/\d{4,}/g)].map(x => x[0]).sort((a, b) => b.length - a.length)[0];
  const id = (!/\d[ ,.]\d{3}/.test(t) || link) && named?.[1] || loose || (/^\d{2,3}$/.test(t) ? t : null);
  if (!id) throw new Problem(link ? 'That link doesn’t say which league it is. In ESPN, open your own league or team first, then copy the address from there.' : 'I couldn’t find a league number in that. Open your league on ESPN and copy the whole address, or just type the number after “leagueId=”.');
  return {league: id, team: m ? +m[1] : null};
};
const ask = async (url, filter) => {
  let r;
  try {r = await fetch(url, filter ? {headers: {'X-Fantasy-Filter': JSON.stringify(filter)}} : {})} catch {throw new Problem('I couldn’t reach ESPN. Check your connection and try again.')}
  if (r.status === 401 || r.status === 403) throw new Problem('That league is private. Its manager can open it on ESPN’s website: League, Settings, Basic Settings, then set “Make League Viewable to Public” to Yes.');
  if (r.status === 404) throw new Problem('ESPN has no hockey league with that number this season. Check the link.');
  if (!r.ok) throw new Problem('ESPN isn’t answering right now. Try again in a few minutes.');
  return r.json();
};
const league = async (id, season) => {
  const l = await ask(API(season) + id + '?view=mSettings&view=mTeam&view=mRoster&view=mMatchupScore&view=mStatus');
  const kind = l.settings?.scoringSettings?.scoringType;
  if (!POINTS.has(kind)) throw new Problem('That’s a categories league. This tool only works for points leagues.');
  if (!l.teams?.some(t => t.roster?.entries?.length)) throw new Problem('That league hasn’t drafted yet. Come back once the teams are full.');
  return l;
};
const players = async (id, season) => (await ask(API(season) + id + '?view=kona_player_info', {players: {limit: 1000, sortPercOwned: {sortPriority: 1, sortAsc: false}}})).players;
const teams = l => l.teams.map(t => ({id: t.id, name: (t.name || `Team ${t.id}`).trim(), wins: t.record?.overall?.wins ?? 0, losses: t.record?.overall?.losses ?? 0}));

// ---- lineups for any set of spots ----
// A group of players fits if, for every set of spots, no more players need it than it holds.
const lineupMaker = slots => {
  const kinds = Object.keys(slots).map(Number).filter(s => s <= UTIL && slots[s] > 0), n = 1 << kinds.length, cap = new Int32Array(n), over = {};
  for (let s = 0; s < n; s++) for (let k = 0; k < kinds.length; k++) if (s >> k & 1) cap[s] += slots[kinds[k]];
  const maskOf = el => {let m = 0; kinds.forEach((k, i) => {if (el.includes(k)) m |= 1 << i}); return m};
  const above = m => over[m] ||= range(1, n).filter(s => (s & m) === m);
  const cnt = new Int32Array(n);
  // list: [[value, mask, id], ...]. Returns [total, chosen]
  const best = (list, first) => {
    cnt.fill(0);
    let total = 0; const got = [];
    const put = x => {
      if (x[0] <= 0 || !x[1]) return;
      const a = above(x[1]);
      for (const s of a) if (cnt[s] >= cap[s]) return;
      for (const s of a) cnt[s]++;
      total += x[0]; got.push(x);
    };
    if (first) put(first);
    for (const x of list) put(x);
    return [total, got];
  };
  // which spots stay empty when these players all play
  const open = masks => {
    const seat = [], cur = kinds.map(() => 0), hold = kinds.map(() => []), order = kinds.map((k, i) => i).sort((a, b) => (kinds[a] === UTIL) - (kinds[b] === UTIL));
    const place = (m, seen) => {
      for (const i of order) if (m >> i & 1 && !seen.has(i)) {
        seen.add(i);
        if (hold[i].length < slots[kinds[i]]) {hold[i].push(m); return true}
        for (let j = 0; j < hold[i].length; j++) if (place(hold[i][j], seen)) {hold[i][j] = m; return true}
      }
      return false;
    };
    for (const m of masks) if (m) place(m, new Set());
    return Object.fromEntries(kinds.map((k, i) => [SLOT[k], slots[k] - hold[i].length]));
  };
  return {maskOf, best, open, kinds};
};

const build = (N, lg, raw, teamId, now = new Date()) => {
  const S = lg.settings, items = S.scoringSettings.scoringItems, east = new Intl.DateTimeFormat('en-CA', {timeZone: 'America/New_York'}).format(now);
  const serial = s => Date.UTC(...s.split('-').map((v, i) => +v - (i === 1))) / 864e5;
  const period = serial(east) - serial(N.first_date) + 1;
  // points for a stat, which some leagues change by position
  const rules = {}, ruleFor = group => rules[group] ||= Object.fromEntries(items.map(i => {
    const o = i.pointsOverrides || {}, spots = group === 'D' ? [D] : group === 'G' ? [G] : [F, C, LW, RW], k = spots.find(s => o[s] != null);
    return [i.statId, k != null ? o[k] : i.points || 0];
  }).filter(x => x[1]));
  const lineIds = new Set([...N.ids, 16, 39]);
  const pointsOf = (line, g) => {
    const w = ruleFor(g), by = Object.fromEntries(N.ids.map((k, i) => [k, line[i]]));
    let t = sum(N.ids.map((k, i) => (w[k] || 0) * line[i]));
    if (w[16]) t += w[16] * (by[13] + by[14]);
    if (w[39]) t += w[39] * (by[20] + by[21]);
    return t;
  };
  const slots = Object.fromEntries(Object.entries(S.rosterSettings.lineupSlotCounts).filter(x => x[1]).map(([k, v]) => [+k, v])), L = lineupMaker(slots);

  // ---- calendar ----
  let week = Math.floor(period / 7) + 1;
  const mps = S.scheduleSettings.matchupPeriods || {}, regular = S.scheduleSettings.matchupPeriodCount, everyWeek = Object.values(mps).flat();
  const headToHead = S.scoringSettings.scoringType === 'H2H_POINTS';
  const rounds = headToHead ? Object.keys(mps).map(Number).filter(k => k > regular).sort((a, b) => a - b).map(k => mps[k]) : [];
  const lastWeek = Math.max(...everyWeek, 1), realWeek = week;
  const first = Math.min(...Object.values(N.nights).map(t => t[period]?.[2]).filter(Boolean));
  const start = first < Infinity && now.getTime() > first ? period + 1 : period;
  if (start > week * 7 - 1) week++;
  const ended = week > lastWeek, weekEnd = week * 7, weekDays = range(Math.max(start, (week - 1) * 7), weekEnd), later = range(weekEnd, weekEnd + 21), twoWeeks = range(start, weekEnd + 7);
  const mpNow = Object.keys(mps).find(k => mps[k].includes(week));

  // ---- players ----
  const T = N.teams, list = raw.map(e => {
    const q = e.player, st = id => (q.stats || []).find(x => x.id === id), s = st('00' + N.season) || {}, next = st('10' + N.season) || {}, pos = POS[q.defaultPositionId] || '?', n = N.players[e.id];
    return {id: String(e.id), name: q.fullName, pos, group: pos === 'D' || pos === 'G' ? pos : 'F', mask: L.maskOf(q.eligibleSlots || []), team: T[q.proTeamId] || 'FA', owned: r1(q.ownership?.percentOwned || 0), status: q.injuryStatus || 'ACTIVE',
      on: e.onTeamId || 0, kind: e.status, total: s.appliedTotal || 0, gp: s.stats?.[30] || 0, starts: s.stats?.[0] || 0, stats: s.stats || {}, ahead: next.stats || {}, espn: next.appliedAverage || 0,
      named: Object.fromEntries(Object.entries(q.starterStatusByProGame || {})), price: q.ownership?.auctionValueAverage || 0, n};
  });
  const P = Object.fromEntries(list.map(p => [p.id, p]));
  const other = p => {                                        // stats the shared projections don't cover: his own rate, pulled toward ESPN's projection
    let t = 0;
    for (const [k, v] of Object.entries(ruleFor(p.group))) if (+k > 12 && !lineIds.has(+k)) {
      const g = p.ahead[30] || 0, base = g ? (p.ahead[k] || 0) / g : 0;
      t += v * ((p.stats[k] || 0) + 15 * base) / (p.gp + 15);
    }
    return t;
  };
  const gs = list.filter(p => p.group === 'G' && p.starts), usual = gs.length ? sum(gs.map(p => p.total)) / sum(gs.map(p => p.starts)) : 0;
  for (const p of list) {
    if (p.group === 'G') {
      p.proj = (p.total + 20 * usual) / (p.starts + 20);
      const last = N.nets[p.team] || [];
      p.share = last.length ? last.filter(x => x === p.id).length / last.length : 0;
    } else p.proj = p.n?.line ? pointsOf(p.n.line, p.group) + other(p) : (p.total + 10 * .8 * p.espn) / (p.gp + 10);       // no stats yet: ESPN's projection, marked down
  }
  // U: how big this league's points are next to the league the settings were tuned in. Every threshold below is times U.
  const top = list.filter(p => p.group !== 'G' && p.n?.line).map(p => p.proj).sort((a, b) => b - a).slice(0, 100), U = Math.max(.02, sum(top) / Math.max(top.length, 1) / N.typical);
  const adj = N.net.map(k => ruleFor('G')[k] || 0), startPts = (p, x) => usual + N.own * (p.proj - usual) + sum(x[6].map((v, i) => v * adj[i]));
  const nets = {};
  for (const p of list) if (p.group === 'G' && !HURT.has(p.status)) (nets[p.team] ||= []).push(p);
  const sig = x => 1 / (1 + Math.exp(-x));
  const odds = (p, d) => {
    const mine = N.nights[p.team], game = mine[d][3], all = nets[p.team] || [], said = all.map(q => q.named[game]);
    if (said.some(v => v === 'CONFIRMED' || v === 'EXPECTED')) {
      if (NAMED[p.named[game]] != null) return [NAMED[p.named[game]], p.named[game]];
      return [(1 - Math.max(...said.filter(Boolean).map(v => NAMED[v] ?? 0))) / Math.max(1, said.length - 1), null];
    }
    const last = N.nets[p.team] || [], s = N.start;
    const guess = q => {const h = last.length ? last.filter(x => x === q.id).length / last.length : 0, b = +!!mine[d - 1], a = +!!mine[d + 1], y = +(last[last.length - 1] === q.id), row = [h, h * h, b, a, b * h, a * h, b * y];
      return sig(s.b + sum(row.map((v, i) => (v - s.mean[i]) / s.sd[i] * s.w[i])))};
    const every = all.map(q => q.named[game] === 'NOTSTARTING' ? .03 : guess(q)), i = all.indexOf(p);
    return [i < 0 ? 0 : every[i] / Math.max(sum(every), .01), null];
  };
  for (const p of list) {
    const mine = N.nights[p.team] || {}, ready = HURT.has(p.status) ? 0 : p.status === 'DAY_TO_DAY' ? .75 : 1;
    p.nights = {}; p.byDay = {};
    if (ready) for (const d of twoWeeks) {
      const x = mine[d];
      if (!x || !x[6]) continue;
      let v;
      if (p.group === 'G') {const pts = startPts(p, x), [o, said] = odds(p, d); v = [pts, o * ready, said, pts - p.proj >= .4 * U ? 1 : pts - p.proj <= -.4 * U ? -1 : 0]}
      else {const f = x[p.group === 'D' ? 5 : 4]; v = [p.proj * f, ready, null, f >= 1.05 ? 1 : f <= .95 ? -1 : 0]}
      p.nights[d] = v;
      if (d < weekEnd) p.byDay[d] = v[0] * v[1];
    }
    p.rate = p.proj * (p.group === 'G' ? p.share : 1) * (HURT.has(p.status) ? .5 : 1);
    p.laterGames = .85 * later.filter(d => mine[d]).length;
    p.from = p.kind === 'WAIVERS' ? start + 2 : start;
    p.known = p.group === 'G' || !!p.n;
  }

  // ---- my team ----
  const me = lg.teams.find(t => t.id === teamId);
  if (!me) throw new Problem('That team isn’t in the league. Pick yours from the list.');
  const entry = Object.fromEntries((me.roster?.entries || []).filter(e => P[e.playerId]).map(e => [String(e.playerId), e.lineupSlotId]));
  const active = Object.keys(entry).filter(i => entry[i] !== IR), spots = sum(Object.entries(slots).filter(x => +x[0] !== IR).map(x => x[1]));
  const free = list.filter(p => !p.on && !HURT.has(p.status) && p.team !== 'FA' && p.known), spare = {};
  for (const g of 'FDG') {const l = free.filter(p => p.group === g).map(p => p.rate).sort((a, b) => b - a); spare[g] = l[Math.min(4, l.length - 1)] ?? 0}
  for (const p of list) {const over = (p.proj * (p.group === 'G' ? p.share : 1) - spare[p.group]) / U; p.role = over >= .6 ? 'Core' : over >= .15 ? 'Hold' : 'Stream'; p.keep = p.role !== 'Stream'}
  const A = S.acquisitionSettings || {}, lim = A.matchupAcquisitionLimit, capped = lim > 0;
  const perWeek = capped ? Math.round(A.matchupLimitPerScoringPeriod ? lim * 7 : lim) : 7, tc = me.transactionCounter || {}, seasonLeft = A.acquisitionLimit > 0 ? Math.max(0, A.acquisitionLimit - (tc.acquisitions || 0)) : Infinity;
  const used = tc.matchupAcquisitionTotals?.[mpNow] || 0, left = Math.min(seasonLeft, capped ? Math.max(0, perWeek - used) : 7);

  // ---- planning ----
  const laterValue = p => {const x = LATER * (p.rate - spare[p.group]) * p.laterGames; return x > 0 ? x : .3 * x};
  const sorted = (ids, val) => ids.map(i => [val(P[i]), P[i].mask, i]).filter(x => x[0] > 0).sort((a, b) => b[0] - a[0]);
  // a day without one player: its best total, and what a newcomer at each kind of spot has to beat
  const dayBook = (ids, days, val) => {
    const full = {}, book = {};
    for (const d of days) full[d] = sorted(ids, p => val(p, d));
    return (d, b) => {
      const k = d + '|' + b;
      return book[k] ||= (() => {
        const l = b == null ? full[d] : full[d].filter(x => x[2] !== b), t = L.best(l)[0], bar = {};
        return {t, bar: m => bar[m] ??= m ? t + 1e6 - L.best(l, [1e6, m])[0] : Infinity};
      })();
    };
  };
  const val = (p, d) => p.byDay[d] || 0;
  const plan = (roster, pool, days, moves_, room) => {
    const who = Object.fromEntries(days.map(d => [d, new Set(roster)])), moves = [], taken = new Set();
    while (moves.length < moves_ && days.length) {
      const books = {}, book = d => books[d] ||= dayBook([...who[d]], [d], val), end = who[days[days.length - 1]], locked = new Set(moves.filter(m => m.later > 0).map(m => m.add));
      const drops = room > 0 ? [null] : [...end].filter(i => !locked.has(i));
      let best = null;
      for (const a of pool) {
        if (taken.has(a)) continue;
        const x = P[a];
        for (const b of drops) {
          if (b && P[b].keep && x.rate < P[b].rate) continue;
          const lat = laterValue(x) - (b ? laterValue(P[b]) : 0);
          let gain = 0;
          for (let k = days.length - 1; k >= 0; k--) {
            const d = days[k];
            if (d < x.from || (b && !who[d].has(b))) break;
            const mine = val(x, d), theirs = b && val(P[b], d);
            if (mine || theirs) {const w = book(d)(d, b); gain += w.t - book(d)(d, null).t + (mine ? Math.max(0, mine - w.bar(x.mask)) : 0)}
            if (!best || gain + lat > best.gain + 1e-9) best = {add: a, drop: b, day: d, now: gain, later: lat, gain: gain + lat};
          }
        }
      }
      if (!best || best.gain < WORTH * U) break;
      for (const d of days) if (d >= best.day) {who[d].delete(best.drop); who[d].add(best.add)}
      if (best.drop == null) room--;
      taken.add(best.add); moves.push(best);
    }
    return moves;
  };
  const by = (l, f) => [...l].sort((a, b) => f(b) - f(a));
  const poolOf = (sizes, f) => Object.entries(sizes).flatMap(([g, n]) => by(free.filter(p => p.group === g), f).slice(0, n).map(p => p.id));
  const short = poolOf({F: 60, D: 35, G: 12}, p => sum(Object.values(p.byDay)) + p.rate * p.laterGames), room = spots - active.length;
  const moves = ended ? [] : plan(active, short, weekDays, left, room);
  const picks = ended ? [] : by(short.flatMap(a => plan(active, [a], weekDays, 1, room)), m => m.gain).slice(0, 25);

  // ---- breakouts ----
  const floor = {}; for (const g of 'FD') floor[g] = Math.min(...active.map(i => P[i]).filter(p => p.group === g && !HURT.has(p.status)).map(p => p.proj), Infinity);
  const radar = ended ? [] : by(free.filter(p => p.n?.chance != null), p => p.n.chance).slice(0, 30), grab = new Set(radar.filter(p => p.proj >= (floor[p.group] < Infinity ? floor[p.group] : 0) + .15 * U).slice(0, 5).map(p => p.id));

  // ---- looking further ahead ----
  const healthy = active.filter(i => !HURT.has(P[i].status)), endDay = lastWeek * 7, toEnd = range(start, endDay), poDays = rounds.flat().flatMap(w => range((w - 1) * 7, w * 7)).filter(d => d >= period);
  const far = new Map(), farVal = (p, d) => {
    let m = far.get(p.id); if (!m) far.set(p.id, m = {});
    return m[d] ??= (() => {const x = N.nights[p.team]?.[d]; return !x || !x[6] ? 0 : p.group === 'G' ? Math.max(0, startPts(p, x) * p.share) : p.proj * x[p.group === 'D' ? 5 : 4]})();
  };
  const stashes = (roster, pool, days, n) => {
    const book = dayBook(roster, days, farVal), base = sum(days.map(d => book(d, null).t)), without = Object.fromEntries(roster.map(b => [b, sum(days.map(d => book(d, b).t))]));
    const easy = by(roster, b => without[b]).slice(0, 6), out = [];
    for (const a of pool) {
      let gain = -Infinity, drop = null;
      for (const b of easy) {let g = without[b] - base; for (const d of days) {const v = farVal(P[a], d); if (v) g += Math.max(0, v - book(d, b).bar(P[a].mask))} if (g > gain) {gain = g; drop = b}}
      if (gain > 0) out.push({add: a, drop, gain, games: days.filter(d => N.nights[P[a].team]?.[d]).length});
    }
    return by(out, x => x.gain).slice(0, n);
  };
  const deep = poolOf({F: 50, D: 25, G: 10}, p => p.rate), weeksLeft = Math.max(toEnd.length / 7, 1);
  const stash = poDays.length ? stashes(healthy, deep, poDays, 15) : [], held = toEnd.length ? stashes(healthy, deep, toEnd, 20) : [], longer = [];
  if (toEnd.length) for (let ids = [...healthy], pool = [...deep]; longer.length < 4;) {
    const [b] = stashes(ids, pool, toEnd, 1);
    if (!b || b.gain < .75 * U * weeksLeft) break;
    longer.push(b); ids = ids.filter(i => i !== b.drop).concat(b.add); pool = pool.filter(i => i !== b.add);
  }
  const hurtFree = toEnd.length ? by(list.filter(p => !p.on && HURT.has(p.status) && p.group !== 'G' && p.known && p.proj >= spare[p.group] + .1 * U), p => p.proj).slice(0, 5) : [];

  // ---- trades: a rough look using every third day, then the best ones worked out in full, to stay quick on a phone ----
  const names = Object.fromEntries(teams(lg).map(t => [t.id, t.name])), rosters = Object.fromEntries(lg.teams.map(t => [t.id, (t.roster?.entries || []).map(e => String(e.playerId)).filter(i => P[i] && !HURT.has(P[i].status))]));
  const deadline = S.tradeSettings?.deadlineDate;
  const seen = p => {const n = p.group === 'G' ? p.starts : p.gp, so = (p.total + 8 * p.proj) / (n + 8); return (so + Math.max(so, p.espn || so)) / 2 * (p.group === 'G' ? p.share : 1) + p.price / 60 * U};
  const trades = () => {
    const every = toEnd.filter(d => d >= weekEnd);
    if (!every.length || deadline && now.getTime() > deadline) return [];
    const fill = by(free.filter(p => p.group === 'F' && p.rate <= spare.F + 1e-9), p => p.rate)[0]?.id, looks = Object.fromEntries(Object.values(rosters).flat().concat(healthy).map(i => [i, seen(P[i])]));
    const judge = days => {                                  // points a week a trade is worth to me and to them, counting only these days
      const wk = every.length / 7, k = every.length / days.length / wk, worth = ids => k * sum(days.map(d => L.best(sorted(ids, p => farVal(p, d)))[0])), base = worth(healthy), theirBase = {};
      return (t, give, get) => {
        const theirs = rosters[t], after = healthy.filter(i => !give.includes(i)).concat(get, give.length === 2 && fill ? [fill] : []), gain = worth(after) - base;
        return [gain, () => {
          const kept = theirs.filter(i => i !== get), then = give.length === 2 ? Math.max(...by(kept, i => -P[i].rate).slice(0, 3).map(b => worth(kept.filter(i => i !== b).concat(give)))) : worth(kept.concat(give));
          return then - (theirBase[t] ??= worth(theirs));
        }];
      };
    };
    const score = t => t.gain + Math.min(t.theirs, t.gain) * .5, rough = judge(every.filter((d, i) => i % 3 === 0)), full = judge(every);
    let out = [];
    for (const [t, theirs] of Object.entries(rosters)) {
      if (+t === teamId || !theirs.length) continue;
      const found = [];
      for (const get of theirs) for (const give of healthy) if (looks[give] >= .97 * looks[get]) found.push([[give], get, P[get].rate - P[give].rate]);
      for (const get of by(theirs, i => P[i].rate).slice(0, 6)) for (let i = 0; i < healthy.length; i++) for (let j = i + 1; j < healthy.length; j++) {
        const pair = [healthy[i], healthy[j]], [a, b] = pair.map(k => looks[k]).sort((x, y) => y - x), top = Math.max(...pair.map(k => P[k].rate));
        if (P[get].rate > top && a >= .85 * looks[get] && a + .35 * b >= 1.15 * looks[get]) found.push([pair, get, P[get].rate - top]);
      }
      for (const [give, get] of by(found, f => f[2]).slice(0, 200)) {
        const [gain, back] = rough(t, give, get);
        if (gain >= .5 * U) {const b = back(); if (b >= -.8 * U) out.push({t, give, get, gain, theirs: b})}
      }
    }
    out = by(out, score).slice(0, 80).flatMap(x => {const [gain, back] = full(x.t, x.give, x.get); if (gain < U) return []; const theirs = back(); return theirs >= 0 ? [{team: names[x.t], give: x.give, get: x.get, gain, theirs}] : []});
    const keep = [], gave = {}, got = new Set();
    for (const t of by(out, score)) {
      if (got.has(t.get) || t.give.some(g => (gave[g] || 0) >= 4)) continue;
      keep.push({...t, gain: r1(t.gain), theirs: r1(t.theirs)}); got.add(t.get); for (const g of t.give) gave[g] = (gave[g] || 0) + 1;
      if (keep.length === 12) break;
    }
    return keep;
  };

  // ---- goalie nights ----
  const gSlots = slots[G] || 0, mineG = active.map(i => P[i]).filter(p => p.group === 'G'), goalies = [];
  for (const d of twoWeeks) {
    let likely = 0;
    for (const p of by(mineG.filter(p => p.nights[d]), p => p.nights[d][0] * p.nights[d][1])) {
      const v = p.nights[d], word = likely >= gSlots || v[0] <= 0 ? 'Sit' : v[1] < .35 ? 'Not expected' : v[3] < 0 ? 'Start, but tough' : v[3] > 0 ? 'Great' : 'Start';
      likely += v[1] >= .35; goalies.push({day: d, id: p.id, mine: true, word});
    }
    if (d < weekEnd && likely < gSlots) for (const p of by(free.filter(p => p.group === 'G' && p.nights[d] && p.from <= d && p.nights[d][1] >= .5), p => p.byDay[d]).slice(0, 3)) goalies.push({day: d, id: p.id, mine: false, word: 'Available'});
  }

  // ---- how each part of the lineup compares ----
  const count = {F: sum([C, LW, RW, F].map(s => slots[s] || 0)) + (slots[UTIL] || 0), D: slots[D] || 0, G: gSlots};
  const strength = ids => Object.fromEntries([...'FDG'].map(g => [g, sum(ids.map(i => P[i]).filter(p => p.group === g).map(p => p.proj * (g === 'G' ? p.share : 1)).sort((a, b) => b - a).slice(0, count[g] - (g === 'F' ? slots[UTIL] || 0 : 0)))]));
  const strong = Object.fromEntries(Object.entries(rosters).map(([t, ids]) => [t, strength(ids)])), ranks = Object.fromEntries([...'FDG'].map(g => [g, {rank: 1 + Object.values(strong).filter(v => v[g] > strong[teamId][g] + 1e-9).length}]));

  // ---- this week's matchup ----
  let matchup = null;
  const m = headToHead && !ended && (lg.schedule || []).find(x => String(x.matchupPeriodId) === mpNow && [x.home?.teamId, x.away?.teamId].includes(teamId));
  if (m && m.home && m.away) {
    const [a, b] = m.home.teamId === teamId ? [m.home, m.away] : [m.away, m.home];
    matchup = {mine: r1(a.totalPoints || 0), theirs: r1(b.totalPoints || 0), them: names[b.teamId]};
    if (mps[mpNow][mps[mpNow].length - 1] === week) {
      const look = idsOn => {let t = 0, v = 0; for (const d of weekDays) for (const x of L.best(sorted(idsOn(d), p => val(p, d)))[1]) {const g = P[x[2]].group; t += x[0]; v += g === 'G' ? GOALIE * U * U : SPREAD[g] * U * x[0]} return [t, v]};
      const after = d => {const s = new Set(active); for (const x of moves) if (d >= x.day) {s.delete(x.drop); s.add(x.add)} return [...s]};
      const x = look(() => active), y = look(after), z = look(() => rosters[b.teamId]);
      const erf = v => {const t = 1 / (1 + .3275911 * Math.abs(v)), e = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - .284496736) * t + .254829592) * t * Math.exp(-v * v); return v < 0 ? -e : e};
      const win = q => {const gap = matchup.mine + q[0] - matchup.theirs - z[0], s = Math.sqrt(q[1] + z[1]); return s < 1e-9 ? gap > 0 ? 1 : gap < 0 ? 0 : .5 : .5 * (1 + erf(gap / s / Math.SQRT2))};
      Object.assign(matchup, {end: [Math.round(matchup.mine + x[0]), Math.round(matchup.theirs + z[0])], end_plan: Math.round(matchup.mine + y[0]), chance: r2(win(x)), chance_plan: r2(win(y))});
    }
  }

  // ---- what to do now ----
  const todo = [];
  if (!ended) {
    const nm = i => P[i].name, ir = Object.keys(entry).filter(i => entry[i] === IR);
    for (const i of ir) if (P[i].status === 'ACTIVE') todo.push({kind: 'injury', title: `Take ${nm(i)} off your injured spot`, text: 'ESPN lists him as healthy. It can block pickups until you move him.'});
    let irOpen = (slots[IR] || 0) - ir.length;
    for (const i of active) if (irOpen > 0 && ['OUT', 'INJURY_RESERVE'].includes(P[i].status)) {irOpen--; todo.push({kind: 'injury', title: `Move ${nm(i)} to your injured spot`, text: 'He’s out, and you have a spot open. That frees a place for a pickup.'})}
    if (start === period) {
      const need = new Set(L.best(sorted(active, p => val(p, start)))[1].map(x => x[2])), idle = active.filter(i => entry[i] !== BENCH && !need.has(i)).sort((a, b) => val(P[a], start) - val(P[b], start));
      for (const i of by([...need].filter(i => entry[i] === BENCH), i => val(P[i], start))) {
        const k = [idle.findIndex(j => P[j].group === P[i].group), P[i].group === 'G' ? -1 : idle.findIndex(j => P[j].group !== 'G')].find(k => k >= 0), sit = k == null ? null : idle.splice(k, 1)[0], lost = sit ? val(P[sit], start) : 0;
        todo.push({kind: 'lineup', title: `Start ${nm(i)}`, gain: r1(val(P[i], start) - lost), text: 'He plays today but he’s on your bench.' + (sit ? ` ${nm(sit)} can sit${lost ? '.' : ', with no game today.'}` : '')});
      }
    }
    for (const x of moves) if (x.day === start) todo.push({kind: 'pickup', id: x.add, title: `Add ${nm(x.add)}${x.drop ? ', drop ' + nm(x.drop) : ''}`, gain: r1(x.now), text: (P[x.add].kind === 'WAIVERS' ? 'He’s on waivers, so put in a claim. ' : '') + 'Points are what he adds for the week.'});
  }

  // ---- shaping it for the page ----
  const daysOf = t => Object.keys(N.nights[t] || {}).map(Number), games = p => p.group === 'G' ? p.starts : p.gp, avg = p => games(p) ? r2(p.total / games(p)) : null;
  const card = p => {
    const n = p.n || {}, here = avg(p), c = {name: p.name, pos: p.pos, team: p.team, owned: p.owned, status: p.status, kind: p.kind, proj: r2(p.proj), avg: here, gp: p.gp, role: p.role, why: [...(n.why || [])], keep: r1(laterValue(p)),
      days: daysOf(p.team).filter(d => d >= (week - 1) * 7 && d < weekEnd + 7), nights: Object.entries(p.nights).map(([d, v]) => {const x = N.nights[p.team][d]; return [+d, (x[1] ? 'vs ' : 'at ') + x[0], r1(v[0]), r2(v[1]), v[2], v[3]]})};
    if (p.group === 'G') c.share = r2(p.share);
    if (n.chance != null && !HURT.has(p.status)) c.chance = Math.min(n.chance, .25);
    if (c.why.length < 2 && here != null && p.proj - here >= .08 * U) c.why.push(`His shots, chances and minutes point to ${p.proj.toFixed(1)} points a game, above his ${here.toFixed(1)} so far`);
    if (n.cool && here - p.proj >= .2 * U) c.cool = n.cool;
    if (n.last) Object.assign(c, {age: n.age, last: n.last.map(l => r1(pointsOf(l, p.group))), line: n.role[0], mates: n.role[1], pp: n.role[2], toi: n.toi, pptoi: n.pptoi, sog: n.sog, goals: n.goals, xg: n.xg});
    return c;
  };
  const swap = x => ({add: x.add, drop: x.drop, gain: r1(x.gain / weeksLeft), total: Math.round(x.gain), games: x.games, both: [...moves, ...picks].some(q => q.add === x.add)});
  const move = x => ({add: x.add, drop: x.drop, day: x.day, now: r1(x.now), later: r1(x.later), gain: r1(x.gain)});
  const table = by(lg.teams, t => (t.record?.overall?.wins || 0) * 1e6 + (t.record?.overall?.pointsFor || 0)), rec = me.record?.overall || {}, span = range((week - 1) * 7, weekEnd + 7), allTeams = Object.entries(N.nights), load = Object.fromEntries(span.map(d => [d, allTeams.filter(x => x[1][d]).length]));
  const D_ = {
    scale: U, over: ended, next_week: week > realWeek, lock: first < Infinity ? first : null, made: now.toISOString(), stats: N.latest, day: period, week, start, first_date: N.first_date, stale: false, news: [], todo, matchup, ranks, goalies,
    team: {name: names[teamId], wins: rec.wins || 0, losses: rec.losses || 0, points: r1(rec.pointsFor || 0), adds: perWeek, left, capped: capped || seasonLeft < Infinity}, teams: lg.teams.length,
    slots: Object.fromEntries(L.kinds.map(k => [SLOT[k], slots[k]])), plan: [...moves].sort((a, b) => a.day - b.day || b.gain - a.gain).map(move), picks: picks.map(move), radar: radar.map(p => ({id: p.id, label: grab.has(p.id) ? 'Grab now' : 'Watch'})),
    roster: Object.entries(entry).map(([id, slot]) => ({id, slot})), season: {end: toEnd[toEnd.length - 1] ?? null, plan: longer.map(swap), list: held.map(swap), hurt: hurtFree.map(p => p.id)}, trades: null, record: null, tested: N.tested, replay: N.replay,
    playoffs: {none: !rounds.length, weeks: rounds.flat(), start: poDays[0] ?? null, end: poDays[poDays.length - 1] ?? null, teams: S.scheduleSettings.playoffTeamCount, place: 1 + table.findIndex(t => t.id === teamId), deadline: deadline ? new Intl.DateTimeFormat('en-CA', {timeZone: 'America/New_York'}).format(deadline) : null,
      games: Object.fromEntries(allTeams.map(([t, x]) => [t, rounds.flat().map(w => range((w - 1) * 7, w * 7).filter(d => x[d]).length)])), stash: stash.map(x => ({add: x.add, drop: x.drop, gain: r1(x.gain), games: x.games}))},
    load, open: Object.fromEntries(span.map(d => [d, L.open(active.map(i => P[i]).filter(p => !HURT.has(p.status) && N.nights[p.team]?.[d]).map(p => p.mask))])),
    schedule: allTeams.map(([t, x]) => {const has = span.filter(d => x[d]); return {team: t, days: Object.fromEntries(has.map(d => [d, (x[d][1] ? '' : '@') + x[d][0]])), this: has.filter(d => d >= start && d < weekEnd).length, next: has.filter(d => d >= weekEnd).length, light: has.filter(d => d >= start && load[d] < 16).length}})
      .sort((a, b) => b.this - a.this || b.light - a.light || a.team.localeCompare(b.team)),
    everyone: by(list, p => p.proj).filter(p => p.on || p.team !== 'FA' && (games(p) || p.owned >= 5)).map(p => [p.id, p.name, p.pos, p.team, r2(p.proj), avg(p), p.on ? names[p.on] : null, Math.round(p.owned), p.status, weekDays.filter(d => N.nights[p.team]?.[d]).length, p.role]),
  };
  // cards are made when the page first asks for a player
  const cards = {};
  D_.players = new Proxy(cards, {get: (o, k) => typeof k === 'string' && P[k] ? o[k] ||= card(P[k]) : undefined});
  D_.findTrades = trades;
  return D_;
};
root.HOCKEY = {readLink, league, players, teams, build, Problem, lineupMaker};
if (typeof module !== 'undefined') module.exports = root.HOCKEY;
})(typeof globalThis !== 'undefined' ? globalThis : window);
