# Open problems

## Tyre wear and stop counts in the 2025 test races (M3, revisited in M4)

Wear now varies between races by 17% ± 5% (one standard deviation), measured on eight tracks in 2023 and
2024. Rivals now try every number of stops within 15 s of the best. Results: `reports/m4-validation.md`.

- **The 2025 stop counts did not improve:** still 1 of 3 tracks. Hungaroring one-stops went from 0% to 2%
  of cars, because that plan is still 13 s slower than two stops at normal wear.
- **Monza 2025 is still unusual.** Its wear was about 25-45% of the fitted value, more than three
  standard deviations away. The model will hardly ever produce such a race.
- Everything that passed before still passes, on training and test races. The lap time misses are unchanged.
- **The 2025 races are no longer an independent check**, because their first results prompted this change.
- The safety car pit loss in that report (-0.66) comes from one race, as only 19 races were downloaded. Over
  all dry 2025 races it was 0.46 ± 0.21, against 0.58 in the model.

When the full data is used again: refit the wear spread on every track with two dry training races.

## For the M4 balance check

- **Rivals nearly always finish on hards.** Stint order makes no difference on an empty track, and the
  planner keeps the first of equal plans, which puts softer tyres first. Seen in the first full race.
- **Always pushing is about 1 s quicker than never pushing at Barcelona**, and conserving early then pushing
  late gains 5-8 s at every track. Both are estimates for an empty track. Modes should matter less.
