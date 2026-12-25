# M5a: more dry tracks (in progress)

Spielberg, Singapore, Suzuka and Austin are playable. **M5a is not finished.** Softs are still used
too often, the user has not yet reviewed the tracks, and the fresh 2025 test has not been run.

## Acceptance criteria

| Criterion | Result |
|---|---|
| Evidence for each new track reviewed by the user | **Waiting.** `m5a-tracks.md`. The tracks were built before the review, as the user asked for as much progress as possible |
| Old and new parameters compared | Done: new values kept, see below |
| Section 8 complete at all seven tracks | Built, and tests play a race at each. **Maps need the user's eye:** `m5a/new-tracks.png` |
| Always-push, always-conserve and random lose at each new track | Pass at all four |
| Report says whether any track has an obvious best plan | See below |
| Fresh 2025 test run once | **Not run.** Its races are not downloaded. It should wait until the model is final |
| User plays each new track | **Waiting** |

## What the new tracks add (2023-2024)

- **Spielberg:** two or three stops, 21.5 s pit loss.
- **Singapore:** one or two stops, the costliest stop (31.0 s) and the hardest passing.
- **Suzuka:** two stops and by far the highest wear. Passing is about average, not hard as the plan assumed.
- **Austin:** two stops in 2023 and one in 2024, with the easiest passing.

## Softs where teams avoided them

Teams rarely used softs at most of these tracks, so there are too few laps to fit them. The user chose to assume
that they wear slightly quicker there. They now wear at least 1.3 times as fast as mediums, as Barcelona's 1.28
suggests. This changes Singapore (0.031 to 0.105 s a lap) and Spielberg (0.068 to 0.099) most, Suzuka a
little, and Hungaroring and Monza hardly at all. **Austin's softs do not change:** the wear borrowed from other tracks was
already 1.5 times the medium's.

| Track | Real cars that used softs | Rivals planning softs: before | Now | Soft stints per car now |
|---|---|---|---|---|
| Barcelona (own data) | 98% | 63% | 63% | 1.0 |
| Hungaroring | 25% | 72% | 69% | 1.1 |
| Monza | 2% | 60% | 57% | 0.7 |
| Spielberg | 8% | 100% | 63% | 0.8 |
| Singapore | 26% | 100% | 75% | 0.9 |
| Suzuka | 48% | 63% | 51% | 0.6 |
| Austin | 8% | 63% | 67% | 0.8 |

**Softs are still used too often** everywhere but Barcelona and Suzuka. At Singapore the assumed wear also disagrees with the 83
real soft laps (0.015 ± 0.016 s a lap), as intended: only cars whose softs lasted kept them on.

## The tyre cliff

Laps past the old assumed cliff showed no cliff (342 laps, -0.006 ± 0.018 s more per lap than ordinary wear). The
user chose to place it by the longest stints instead. It now starts at 90% of the median of the five longest stints
on that tyre at that track. At 100%, a medium-hard one-stop was best too often at Barcelona and Suzuka.
Its size, 0.3 s per lap, is still assumed.

## Balance

200 races a strategy, against 1,000 in M4, so ± is about twice as large. Tables: `m5a-balance.md`. Pushing now
wears tyres at 3.2x, not 3.0x, as it paid for too long at Austin.

- **Always-push, always-conserve and random lose at every track,** Singapore included.
- **Hungaroring, Spielberg, Suzuka, Austin:** no obvious best plan (best in at most 21-24% of races).
- **Barcelona:** a medium-hard one-stop is best in 33% (28% before), though nobody did it in 2023-2024.
- **Singapore:** medium-soft is best in 39% (46% before) and medium-hard in 28%.
- **Monza:** still a one-stop race, as in M4.

## Realism on the 2024 training races

`m5a-training-check.md`, 400 races each. Lap times pass at all seven tracks. Stop counts match at 6 of 7, up
from 5: Austin now matches, narrowly (49% one stop, 47% two). Singapore still misses, though one-stops rose from
14% to 38%. Overall rank correlation is 0.76, though Spielberg's is 0.51. Safety car, VSC and retirement rates pass.

- **Suzuka 2024's winning time misses by 25%** because the real time includes a red flag stoppage. The spec
  leaves out only races with a safety car.
- In simulated races the measured wear of softs differs from the model's at Suzuka only, down from four tracks.

## Old and new parameters

This compares the full refit with M4, before the soft and cliff changes, which altered only tyre values.

Everything measured only on 2023-2024 at the first three tracks is identical. The rest moved little, and is
listed in `DECISIONS.md`. The 2025 values now leave out the new tracks' 2025 races.
