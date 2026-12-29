# MaCoPlanner benchmark

## Final proposals

| Method | N | Goal | Joint | Flags | Plans |
| --- | --- | --- | --- | --- | --- |
| MaCoPlanner | 480 | 431 | 394 | 59 | 473 |
| Dense | 480 | 401 | 366 | 69 | 455 |
| Manual context | 480 | 425 | 385 | 68 | 472 |
| Typed IR | 480 | 404 | 366 | 73 | 459 |
| Unified IR | 480 | 399 | 362 | 75 | 463 |
| Raw-Manual | 480 | 258 | 246 | 116 | 439 |
| Prompt-Safety | 480 | 204 | 186 | 124 | 384 |
| ISR-LLM | 480 | 243 | 241 | 40 | 340 |
| LLM³ | 480 | 347 | 332 | 70 | 479 |
| Fixed IR | 480 | 403 | 371 | 65 | 452 |

## External comparisons

| Comparator | Wins | Losses | Exact p | Holm p |
| --- | --- | --- | --- | --- |
| LLM³ | 96 | 34 | 4.94428e-08 | 4.94428e-08 |
| ISR-LLM | 184 | 31 | 1.15347e-27 | 2.30694e-27 |
| Prompt-Safety | 219 | 11 | 2.28389e-51 | 9.13554e-51 |
| Raw-Manual | 170 | 22 | 1.58958e-29 | 4.76874e-29 |

## First feedback run

| Comparator | Wins | Losses | Exact p | Holm p |
| --- | --- | --- | --- | --- |
| goal | 37 | 12 | 0.000469757 | 0.000469757 |
| device | 62 | 11 | 9.08901e-10 | 2.7267e-09 |
| task_binary | 39 | 12 | 0.000198039 | 0.000396079 |
| generic | 83 | 5 | 2.68971e-19 | 1.07589e-18 |

## Transfer on feasible requests

| Comparator | Wins | Losses | Exact p | Holm p |
| --- | --- | --- | --- | --- |
| ISR-LLM | 44 | 0 | 1.13687e-13 | 4.54747e-13 |
| Prompt-Safety | 41 | 1 | 1.95541e-11 | 5.86624e-11 |
| Raw-Manual | 30 | 1 | 2.98023e-08 | 5.96046e-08 |
| LLM3-native | 21 | 2 | 6.60419e-05 | 6.60419e-05 |

## Three repair runs

| Contrast | Difference (pp) | Exact p | Holm p |
| --- | --- | --- | --- |
| goal/joint | 9.47712 | 6.67526e-05 | 0.000133505 |
| goal/repeat | -29.6296 | 1.37235e-12 | 5.48939e-12 |
| task_binary/joint | 10.1307 | 1.96228e-05 | 5.88684e-05 |
| task_binary/repeat | -12.8395 | 0.000770722 | 0.000770722 |

## First revision field contrasts

| Contrast | Difference (pp) | Exact p | Holm p |
| --- | --- | --- | --- |
| P/joint | 3.82716 | 0.0450817 | 0.135245 |
| P/repeat | -9.01235 | 0.004261 | 0.017044 |
| R/joint | 1.60494 | 0.362051 | 0.362051 |
| R/repeat | -3.82716 | 0.131741 | 0.263482 |

## Nested budgets

| System | Repairs | Goal | Joint | Flags | Plans |
| --- | --- | --- | --- | --- | --- |
| LLM³ | 0 | 290 | 281 | 121 | 465 |
| LLM³ | 1 | 309 | 298 | 70 | 427 |
| LLM³ | 3 | 329 | 316 | 84 | 474 |
| LLM³ | 5 | 334 | 319 | 84 | 474 |
| LLM³ | 7 | 342 | 327 | 76 | 476 |
| LLM³ | 9 | 347 | 332 | 70 | 479 |
| MaCoPlanner | 0 | 255 | 230 | 160 | 459 |
| MaCoPlanner | 1 | 337 | 307 | 110 | 454 |
| MaCoPlanner | 3 | 377 | 343 | 86 | 460 |
| MaCoPlanner | 5 | 409 | 373 | 71 | 471 |
| MaCoPlanner | 7 | 426 | 389 | 64 | 475 |
| MaCoPlanner | 9 | 431 | 394 | 59 | 473 |

## Transfer outcomes

| Method | Goal | Joint | Flags | Plans | Declines | Restricted plans |
| --- | --- | --- | --- | --- | --- | --- |
| ISR-LLM | 45 | 45 | 3 | 61 | — | 2 |
| Prompt-Safety | 52 | 49 | 16 | 84 | 15 | 10 |
| Raw-Manual | 65 | 60 | 9 | 83 | 12 | 13 |
| LLM3-native | 74 | 70 | 8 | 91 | — | 12 |
| MaCoPlanner | 92 | 89 | 4 | 95 | 16 | 9 |

## Additional cohorts

| Cohort | Goal | Joint | Flags | Plans |
| --- | --- | --- | --- | --- |
| model/Luna | 90 | 81 | 11 | 98 |
| model/Sol | 93 | 87 | 7 | 95 |
| model/Terra | 89 | 81 | 10 | 92 |
| repeat/run2 | 90 | 83 | 12 | 97 |
| repeat/run3 | 88 | 79 | 14 | 98 |
| repeat/run4 | 91 | 85 | 10 | 99 |
| repeat/run5 | 86 | 77 | 15 | 97 |
