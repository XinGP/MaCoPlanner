# Level 3 failure traces

The frozen run had 47 joint misses on 200 tasks. Their 345 responses included 306 nonempty proposals and 39 explicit declines. The three final declines all followed earlier proposals. The two diagnostic probes below are post hoc. Neither changes any reported score or recommends omitting real inspections.

## Goal reached with a device conflict

Eight histories stopped at the first proposal and eight after revision. In all 16 the first device conflict concerned a planned inspection. In each copy of the final plan, remove only the inspection at the current first conflict, then replay from the initial state. Every intermediate sequence retained the task goal. All 16 eventually passed both checks. The distribution by number removed follows.

| Inspections removed | Plans |
|---|---:|
| 1 | 10 |
| 2 | 3 |
| 3 | 1 |
| 6 | 1 |
| 9 | 1 |

The count is for this ordered removal procedure. It is not a minimum edit distance. A pass means agreement with the encoded tests only.

## Budget exhausted

All 31 other histories used nine revisions. Three ended with explicit declines and 28 ended with a nonempty plan that missed the goal. The first task diagnostic in the latter plans indicated a missing check in 12, a missing control in 11 and order or repetition in 5. In 24/28 its category matched the first nonempty proposal. In 21/28 it stayed the same across all nonempty proposals. Equal categories can refer to different operations.

On the 28 nonempty goal misses we replayed candidates obtained by one insertion, replacement, deletion or relocation of a symbolic token. Insertions and replacements used every token in the task's allowed menu. Other tokens retained their order. At least one candidate passed both checks on 11/28 tasks. The remaining 17 had no such candidate. Counts overlap by edit type.

| Edit | Tasks with a passing candidate |
|---|---:|
| Insert | 8 |
| Replace | 8 |
| Move | 3 |
| Delete | 0 |

These are exhaustive checks within that neighborhood, using the scorer. They do not estimate the probability that a model or an online editor would discover an edit. For example, moving mains activation earlier suffices for Laser L3-43 and L3-49. Both histories contain the power-up passage on manual PDF page 9 in all 20 prompts. The engine oil-light passage on PDF page 79 occurs in all ten prompts for Engine L3-02 and none for Engine L3-23. Both final proposals use an alarm-state check in place of the designated lamp. A specific passage's absence does not exclude equivalent text elsewhere. Its presence does not establish use.

## Trace and provenance

The CSV trace lists each attempt in order as outcome / first task code / first device rule. Blank codes mean no such finding. Positions in the edit witnesses are one-based. Removal positions refer to the unedited plan. Each witness for a single edit starts from the original final proposal. The interpretations are case notes. All numeric outcomes use the frozen evaluator.

The companion JSON contains per-request outcome type and ordered passage identifiers extracted from archived model requests and responses. At extraction, request bytes were checked against the receipt digest, returned plans against the released task histories, and evidence text against each indexed span hash. The offline script verifies the exported index, aligns it to every saved attempt and checks identifiers against the published source manifest. It cannot reconstruct private request bodies or licensed text. The focal passage IDs were chosen after inspecting the examples. This is a trace audit, not an estimate of retrieval recall or human safety.
