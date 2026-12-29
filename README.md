# Hockey pickup planner

Paste a link to your ESPN fantasy hockey league, pick your team, and see what to do today: who to add and drop, who to start, which goalies to play, who's about to break out, and trades worth offering.

It works for **points leagues that are public on ESPN**. Categories leagues, private leagues and other sites aren't supported.

## Privacy

Your league is read from ESPN by your own browser. It isn't sent to or stored by this project. Your team is remembered only on your device, and nothing in your league is ever changed.

## How it works

- Every morning, `python3 -m hockey.shared` turns the season's game stats into `site/nhl.json`: what each NHL player should do in a game, stat by stat, and how much each night's opponent helps or hurts.
- `site/engine.js` runs in the browser. It reads the league, applies its scoring, lineup spots, pickup limits and schedule, and plans the week.
- On two seasons kept out of the training, projections missed by about 0.36 points a game for forwards and 0.32 for defensemen, against 0.42 and 0.37 for a season average (measured in one league's scoring).
- Replaying ten past seasons, following the pickup plan scored about 18 points a week more than making no pickups. That covers skaters only, with nobody else chasing the same players, so expect less.

Breakout chances were learned in one league's scoring, so they're rougher in leagues that score very differently. Most breakout picks miss.

## Try it on your computer

```bash
pip install -r requirements.txt
python3 -m hockey.shared
cd site && python3 -m http.server
```

Then open `http://localhost:8000`. Tests: `node --test tests/engine.test.cjs`.

## Credits

Game stats and expected goals come from [MoneyPuck.com](https://moneypuck.com), free for non-commercial use, so this tool is free too. Leagues, schedules and injuries come from ESPN. This project isn't connected to ESPN, the NHL or MoneyPuck.
