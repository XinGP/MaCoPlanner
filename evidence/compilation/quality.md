# Automatic compilation and repeatability

The frozen automatic representation contains 1,214 retained items from 1,246 decoded items across 280 compilation windows. The audit verified the four source PDF hashes, the frozen text windows, 840 request, response and result files, and 1,607 source references in the retained items.

| Device | Windows | Full nonempty | Empty | Partial | Truncated | Retained / decoded |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Engine | 122 | 38 | 73 | 11 | 0 | 287 / 305 |
| Generator | 52 | 20 | 29 | 3 | 0 | 164 / 167 |
| Laser | 38 | 28 | 8 | 2 | 0 | 195 / 197 |
| VFD | 68 | 55 | 5 | 7 | 1 | 568 / 577 |

The source audit followed up 22 numerical flags affecting 20 retained items. Fourteen were consistent with the cited numerical value after normalizing notation or units. Five VFD rows shared a split upper limit. The compiled value was 655, and the original table shows 6553.5 across two printed lines. One additional VFD value matched the PDF table, although its attached text span contained only whitespace.

The manual lists a green standby indicator in Generator Figure 2.1-1. The corresponding source window yielded no compiled item. The VFD permission audit flags 325 parameter entries linked to table rows carrying explicit editability markers. The available manual evidence and flags are in the diagnostic records.

Across 345 motor-drive table rows with one Fxx.xx code, 324 rows matched a single parameter by code and source ID. All 238 directly comparable numeric defaults agreed. Of 226 ranges, 211 matched both structured bounds, ten appeared in the observation field alone, and five had an incorrect upper bound. See parameter_source_check.json and source_binding_checks.json for the individual records.

The repeat used the same 68 motor-drive requests. The two compilations agreed on all normalized fields for 312 of 415 matched parameter pairs. These checks measure retention, source linkage and repeatability. They do not estimate overall semantic accuracy.
