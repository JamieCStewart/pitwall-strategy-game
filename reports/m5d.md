# M5d: hosted game

The game builds to a static page with no server (SPEC 8.4). It has not been deployed to Cloudflare yet.

| Check | Result |
|---|---|
| Recorded Python races replayed in TypeScript, one per track | 7 of 7 the same |
| Further races with random tracks, teams, tyres, seeds and orders (run once, not kept) | 60 of 60 the same |
| Full race in a real browser, local server and hosted build | Both pass |
| Hosted build, with the headers from `web/public/_headers` | No errors, and no requests to other sites |
| Build from a fresh copy of `web/` with Node.js alone | Passes |

"The same" means equal events, order, stops, results and moments, with numbers within 0.0001 (gaps, which are
rounded to 0.01 s, within 0.01 in the 60 races). Those 60 had 41 safety cars, 42 VSCs, 193 retirements and 19
races with a disqualification.

The first visit downloads about 160 KB compressed. One step takes about 0.03 ms.

**Limits:** the headers were tested with Vite's preview server, which reads the same file, and not on Cloudflare.
Only Chromium was tested. The page needs a window at least 1280 px wide.
