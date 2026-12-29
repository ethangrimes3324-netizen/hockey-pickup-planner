// node --test tests/engine.test.cjs
const test = require('node:test'), assert = require('node:assert'), H = require('../site/engine.js');
let seed = 7; const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647;

test('lineups match trying every combination, for center and wing spots too', () => {
  for (const slots of [{0: 1, 1: 1, 2: 1, 4: 1, 6: 1}, {3: 2, 4: 1, 5: 1, 6: 1}, {0: 1, 3: 2, 4: 1, 6: 0}]) {
    const L = H.lineupMaker(slots), seats = Object.entries(slots).flatMap(([k, n]) => Array(n).fill(+k)), kinds = [[0, 3, 6], [1, 3, 6], [0, 1, 3, 6], [2, 3, 6], [4, 6], [5]];
    for (let t = 0; t < 150; t++) {
      const men = Array.from({length: 7}, (_, i) => ({v: rnd() * 4, e: kinds[Math.floor(rnd() * kinds.length)], i}));
      const brute = (s, used) => s === seats.length ? 0 : Math.max(brute(s + 1, used), ...men.filter(m => !used.has(m.i) && m.e.includes(seats[s])).map(m => m.v + brute(s + 1, new Set([...used, m.i]))));
      const list = men.map(m => [m.v, L.maskOf(m.e), m.i]).sort((a, b) => b[0] - a[0]), [got] = L.best(list);
      assert.ok(Math.abs(got - brute(0, new Set())) < 1e-9);
      const left = Object.values(L.open(men.map(m => L.maskOf(m.e)))).reduce((a, b) => a + b, 0), most = L.best(men.map(m => [1, L.maskOf(m.e), m.i]))[0];
      assert.equal(seats.length - left, most);
    }
  }
});

test('league links', () => {
  assert.deepEqual(H.readLink('https://fantasy.espn.com/hockey/team?leagueId=123456&teamId=4&seasonId=2027'), {league: '123456', team: 4});
  assert.deepEqual(H.readLink(' 123456 '), {league: '123456', team: null});
  for (const t of ['123 456 789', '123,456,789', '123456789.', 'League ID: 123456789', 'https://fantasy.espn.com/hockey/league/123456789?seasonId=2027', 'My league https://fantasy.espn.com/hockey/league/join?leagueId=123456789&inviteId=0a1b-2255555555', '１２３４５６７８９']) assert.equal(H.readLink(t).league, '123456789', t);
  for (const t of ['league 123456789 team 4', 'https://fantasy.espn.com/hockey/team?leagueId%3D123456789%26teamId%3D4', 'https://fantasy.espn.com/mobile/hockey/123456789/team/4']) assert.deepEqual(H.readLink(t), {league: '123456789', team: 4}, t);
  for (const bad of ['', 'https://www.espn.com/fantasy/hockey/', 'https://www.espn.com/fantasy/hockey/?ex_cid=112233', 'my league', 'https://fantasy.espn.com/football/league?leagueId=55', 'https://hockey.fantasysports.yahoo.com/hockey/12345']) assert.throws(() => H.readLink(bad), H.Problem);
});
