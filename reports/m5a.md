# M5a: more dry tracks (in progress)

Spielberg, Singapore, Suzuka and Austin are playable. **M5a is not finished.** Two model questions need the
user, and the fresh 2025 test has not been run.

## Acceptance criteria

| Criterion | Result |
|---|---|
| Evidence for each new track reviewed by the user | **Waiting.** `m5a-tracks.md`. The tracks were built before the review, as the user asked for as much progress as possible |
| Old and new parameters compared | Done: new values kept, see below |
| Section 8 complete at all seven tracks | Built, and tests play a race at each. **Maps need the user's eye:** `m5a/new-tracks.png` |
| Always-push, always-conserve and random lose at each new track | Pass at three. **Singapore misses:** always conserving, with stops to suit, costs only 0.39 ± 0.21 places |
| Report says whether any track has an obvious best plan | See below |
| Fresh 2025 test run once | **Not run.** Its races are not downloaded. It should wait until the model is final |
| User plays each new track | **Waiting** |

## What the new tracks add (2023-2024)

- **Spielberg:** two or three stops, 21.5 s pit loss.
- **Singapore:** one or two stops, the costliest stop (31.0 s) and the hardest passing.
- **Suzuka:** two stops and by far the highest wear. Passing is about average, not hard as the plan assumed.
- **Austin:** two stops in 2023 and one in 2024, with the easiest passing.

## Question 1: softs are too good where teams avoided them

Teams rarely used softs at most of these tracks, so there are too few laps to fit them and the model borrows
from other tracks. The borrowed soft is as good as a medium or better, so rivals use it heavily.

| Track | Real cars that used softs | Simulated soft stints per car |
|---|---|---|
| Barcelona (own data) | 98% | 1.0 |
| Hungaroring | 25% | 1.2 |
| Monza | 2% | 0.7 |
| Spielberg | 8% | 2.2 |
| Singapore | 26% | 1.7 |
| Suzuka | 48% | 0.8 |
| Austin | 8% | 0.8 |

- **Singapore is worst.** Its 83 soft laps suggest softs hardly wear. The model prefers two stops (86% of
  simulated cars), while 89% of real cars stopped once in 2024.
- Borrowing the soft's wear relative to the medium was tried and does not help.
- With softs unavailable, the quickest plan matches the usual real one at Singapore (one stop) and Spielberg
  (two). Austin splits about evenly between one and two stops.

## Question 2: the data shows no tyre cliff

On 342 clean 2023-2024 laps beyond the assumed cliff (96 stints, seven tracks), lap times rose by
-0.006 ± 0.018 s more per lap than ordinary wear. The model assumes 0.3 s. This is a one-off analysis.

**Caution:** teams keep a set out only when it is still working, so this understates any real cliff. In M4 a
later cliff also made one stop too common at Barcelona. The cliff has not been changed.

## Balance

200 races a strategy, against 1,000 in M4, so ± is about twice as large. Tables: `m5a-balance.md`.

- **Spielberg, Suzuka:** no obvious best plan (best in at most 23% and 27% of races).
- **Austin:** medium-hard leads with 32%, soft-medium-medium has 24%.
- **Singapore:** medium-soft is best in 46%. That rests on the soft described above.
- **Monza:** still a one-stop race, as in M4.

## Realism on the 2024 training races

`m5a-training-check.md`, 400 races each. Lap times pass at all seven tracks. Stop counts match at 5 of 7,
missing Singapore and Austin (two simulated, one real). Overall rank correlation is 0.76, though Spielberg's
is 0.51. Safety car, VSC and retirement rates pass.

- **Suzuka 2024's winning time misses by 25%** because the real time includes a red flag stoppage. The spec
  leaves out only races with a safety car.
- In simulated races the measured wear of softs differs from the model's at four tracks, probably because rivals run them past
  the cliff.

## Old and new parameters

Everything measured only on 2023-2024 at the first three tracks is identical. The rest moved little, and is
listed in `DECISIONS.md`. The 2025 values now leave out the new tracks' 2025 races.
