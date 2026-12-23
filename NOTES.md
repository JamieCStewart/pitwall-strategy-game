# Open problems

## Tyre wear in the 2025 test races (M3)

Results are in `reports/m3-validation.md`. The model has not been changed since that run.

- Monza tyres wore less in 2025 than the model says: medium 0.028 against 0.063 s per lap, hard 0.017
  against 0.065. Hungaroring hards point the same way (0.057 against 0.078) but one race cannot settle it.
- The other dry 2025 races show no general drop from 2023-2024: medium -0.001 ± 0.007, hard
  -0.006 ± 0.007, over 14 and 15 tracks. So this looks like races differing, not an outdated model.
- The engine gives every race at a track the same wear, which makes strategy more predictable than it is.
- Hungaroring: one stop was the most common in 2025, and no simulated rival tries it. The model puts it
  13 s behind two stops on an empty track, or 5 s with the wear measured in 2025. It is also crowded out
  because six two-stop plans are quicker and only six plans are kept.

Proposed, needing a user decision because it follows from the test result: draw a race-day wear factor from
the spread between training races, and keep at least one plan for each stop count within 15 s of the best.
