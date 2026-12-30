# Supporting evidence

Run `python -B review_evidence.py` from the repository root. The audit checks the bundled file fingerprints and cross-checks the following datasets against the planning inputs or physical observations.

| Directory | Evidence and checks |
| --- | --- |
| [retrieval](retrieval/) | Original request, answer and fingerprint for all 600 planning-query decompositions. A separate set of 400 retrieval queries includes A/B rankings and their cutoffs. The C/D candidate lists have provisional routing and applicability annotations. Independent relevance judgments for that cohort are pending. |
| [compilation](compilation/) | Compilation inputs and outputs, per-window records, source bindings, stability, costs and failures. The compilation manifest covers 280 windows across four manuals and the automatic inventory contains 1,214 IR records. |
| [rule_review](rule_review/) | Candidate dispositions and regression examples across four devices. The register records 107 candidates, 105 accepted and 321 trace reviews. Engine cooldown and laser electrostatic protection remain open in that register. |
| [supplement](supplement/) | Original ordering inputs and paired outputs, deterministic edit traces, and post-hoc feedback mechanism records. All 10,736 revision receipts are matched to the corresponding group, task, round and model request in the comparison archive. Use [studies/replay.py](../studies/replay.py) to regenerate the supplementary statistics. |
| [physical](physical/) | Final roster, 17 benchmark planning records, trial logs and action reports for 20 VFD missions including three supplementary missions. There are 26 recorded sessions. Fourteen tasks reached the physical completion criterion, eleven on the first attempt and three on retest. The audit uses the result and timestamps in each original trial log. |
| [physical/measurements](physical/measurements/) | Primitive tests, reference workbooks, paired dimension measurements and manuscript results. The audit checks 36 confirmed button activations and 23 confirmed knob cycles out of 24 attempted (one unknown). It recomputes 16 dimension-by-round groups on matched views with both estimators and depth sources. |

## Sensor frames, videos and full run archives

The [Zenodo data deposit](https://zenodo.org/records/25760817) includes four ZIPs. Their published sizes and checksums match the authors’ local distribution copies. The [archive index](companion_archives.json) provides direct download links, sizes, file counts and SHA-256 fingerprints. It also identifies the local combined archive separately.

| Public archive | Contents |
| --- | --- |
| `experiments.zip` | Historical experiment files for E01–E12, supplementary experiments and software snapshots, including the perception pipeline in `experiments/software/perception/`. Use the trajectories in the GitHub package for the final manuscript scoring cohorts. |
| `perception.zip` | Sensor frames, stereo pairs, calibration, pose records, depth estimates and measurement tables. The paper's dimension comparison uses `perception/capture_04/` and `perception/capture_05/`. |
| `raw_records.zip` | Original compressed experiment records. The deposit also contains the standalone `trace_index.json` and `recompute_summary.py`. |
| `Video.zip` | Eighteen physical task and primitive-test videos. |

The code ZIP includes the tabular measurements, trial event logs and action reports needed for the offline checks above. Repeating the physical trials requires the physical panel, sensors and robot.
