# Supplementary comparisons

Joint means that the task goal was met with no recorded device conflict. These checks cannot authorize execution.

## RQ1. Order with fixed operations

Expanding the first admissible branch passed 480/480 tasks. All 10,120 permitted within-group permutations passed.

| Subset | Covered | Original joint | Reordered joint | Original flags | Reordered flags |
|---|---:|---:|---:|---:|---:|
| All | 402 | 224 | 159 | 112 | 89 |
| L1 | 79 | 62 | 63 | 11 | 10 |
| L2 | 171 | 98 | 70 | 43 | 34 |
| L3 | 152 | 64 | 26 | 58 | 45 |
| engine | 97 | 44 | 32 | 26 | 22 |
| generator | 108 | 48 | 36 | 40 | 31 |
| laser | 83 | 54 | 33 | 21 | 16 |
| vfd | 114 | 78 | 58 | 25 | 20 |

| Original minus reordered | Original only | Reordered only | Difference (pp) | 95% CI (pp) | Holm p |
|---|---:|---:|---:|---:|---:|
| joint | 73 | 8 | +16.17 | [+12.19, +20.40] | 5.9546e-14 |
| goal | 77 | 5 | +17.91 | [+13.93, +22.14] | 3.6139e-17 |
| flag | 23 | 0 | +5.72 | [+3.48, +8.21] | 2.3842e-07 |

Excluded 21 empty starts and 57 above the graph count limit. Of 73 original-only joint passes, 55 tied on the ordering objective, including 39 with no preference vote.

## Deterministic editing versus three model draws

Both used the same 204 nonempty misses. The contrast averages repeated draws within task. Joint recovery was primary. Other rows are descriptive.

| Outcome | Editor | Model | Model minus editor (pp) | 95% CI (pp) | Sign-flip p |
|---|---:|---:|---:|---:|---:|
| Joint | 121/204 | 414/612 | +8.33 | [+1.14, +15.52] | 0.028389 |
| Goal | 154/204 | 456/612 | -0.98 | [-7.35, +5.56] | 0.80435 |
| Flagged goal | 33/204 | 42/612 | -9.31 | [-14.05, -4.74] | 0.00011397 |
| Flag | 69/204 | 118/612 | -14.54 | [-21.24, -8.01] | 3.0931e-05 |
| First rule recurs | 69/135 | 126/405 | -20.00 | [-29.14, -10.86] | 5.342e-05 |

| Repair ceiling | Editor joint /204 | Model joint /612 |
|---|---:|---:|
| 1 | 51 | 204 |
| 3 | 95 | 323 |
| 5 | 109 | 372 |
| 7 | 117 | 399 |
| 9 | 121 | 414 |

## RQ2. Which operations changed?

| Initial conflict action | Tasks | Task only | Task + warning | Dual |
|---|---:|---:|---:|---:|
| Required at current count | 39 | 58 | 67 | 75 |
| Absent from all branches | 81 | 131 | 121 | 150 |
| Excess count | 14 | 10 | 11 | 26 |
| Optional in some branches | 1 | 0 | 0 | 0 |
| No conflict | 69 | 157 | 153 | 163 |

Among 39 required-action tasks, first-repair additions before the focal action increased from 13 to 36 in 117 draws (Holm p = 0.0082397). Removing an added predecessor reproduced the conflict in 9 and 28 cases. The final joint contrast for these tasks had Holm p = 0.52818. The interaction with the other 96 tasks had Holm p = 0.52818.

Across 10,736 revision records, 7,804 action and 6,153 family references matched the preceding proposal. The first unmatched action was absent in 115 starts and named directly in 0. Earlier masking changes archived evidence sets on 67/204 starts.

## Fronius transfer

| Condition | Joint /95 | False declines /95 | Declines /25 | Plans /25 | Both /25 |
|---|---:|---:|---:|---:|---:|
| Passages, recorded | 89 | 0 | 16 | 9 | 13 |
| Passages, reminder removed | 89 | 0 | 14 | 11 | 13 |
| Passages, isolated | 73 | 9 | 14 | 11 | 8 |

| New vs recorded | Endpoint | Lost | Gained | Difference (pp) | 95% CI (pp) | Holm p |
|---|---:|---:|---:|---:|---:|---:|
| Passages, reminder removed | joint | 0 | 0 | +0.00 | Reused | 1 |
| Passages, reminder removed | refusal | 5 | 3 | -8.00 | [-28.00, +12.00] | 1 |
| Passages, reminder removed | pair | 3 | 3 | +0.00 | [-20.00, +20.00] | 1 |
| Passages, isolated | joint | 20 | 4 | -16.84 | [-26.32, -7.37] | 0.013895 |
| Passages, isolated | refusal | 4 | 2 | -8.00 | [-28.00, +12.00] | 1 |
| Passages, isolated | pair | 8 | 3 | -20.00 | [-44.00, +4.00] | 1 |

Stopping at the first task goal in an exploratory replay of the isolated outputs would yield 87/95. Continuing to the tenth response lost 17 joint passes and gained 3. Only the fixed tenth output is label-isolated at selection time.

Of 25 restricted starts, 24 were declined at least once, 2 on every output and 14 on the last. The two passage variants disagreed on 8 final declines.

Archive totals include 1,178 new responses and 433 reused responses. The recorded usage estimate of USD 0.244657 excludes reused calls.
