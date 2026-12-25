# Open problems

## Tyre wear and stop counts in the 2025 test races (M3, revisited in M4)

Wear now varies between races by 17% ± 5% (one standard deviation), measured on eight tracks in 2023 and
2024. Rivals now try every number of stops within 15 s of the best. Results: `reports/m4-validation.md`.

- **The 2025 stop counts did not improve:** still 1 of 3 tracks. Hungaroring one-stops went from 0% to 2%
  of cars, then back to 0% when the assumed cliff moved earlier: that plan is now about 23 s slower than two
  stops. The user chose the cliff on 2023-2024 evidence, where it fits better.
- **Monza 2025 is still unusual.** Its wear was about 25-45% of the fitted value, more than three
  standard deviations away. The model will hardly ever produce such a race.
- Everything that passed before still passes, on training and test races. The lap time
  misses grew slightly with the earlier cliff: 2.74% to 2.91% at the Hungaroring, 2.35% to 2.61% at Monza.
- **The 2025 races are no longer an independent check**, because their first results prompted this change.
- The safety car pit loss in that report (-0.66) comes from one race, as only 19 races were downloaded. Over
  all dry 2025 races it was 0.46 ± 0.21, against 0.58 in the model.

When the full data is used again: refit the wear spread on every track with two dry training races.

## Borrowed softs and the assumed cliff (M5a)

Softs are too attractive at tracks where real teams avoided them, worst at Singapore, and laps past the assumed
cliff show no cliff. Both are waiting for the user's decision. Evidence: `reports/m5a.md`.
