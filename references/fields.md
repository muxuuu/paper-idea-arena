# Discipline & Research-Design Rubrics

Select the single row matching the study's **research design** (not merely its department name — for example, a randomized classroom intervention and an interview study in education use different rows). Send the selected row verbatim to all drafters and judges without revealing reference identities.

| Research Design | `setup` (Where evidence comes from) | `results` (What was actually found) | `limits` (Boundary of explanation) | Judge Focus |
|---|---|---|---|---|
| **Computational & Engineering Experiments** | Task, splits, compute/data budget, seeds/repeats, strong baselines, metric direction | Method vs baseline values and variance under matched conditions | Key ablations, failure regimes, resource/assumption gaps | Fair baselines; causal link between mechanism and gain |
| **Quantitative Empirical** | Sample & selection process, measurements, comparison groups, identification strategy | Primary effects or associations, units, and uncertainty intervals | Confounding, bias, missingness, external validity scope | Whether the design supports the claimed causal or correlational inference |
| **Qualitative & Interpretive** | Cases, interviews, or archival corpus selection; analytical & interpretive method | Concrete evidence-backed findings with explicit source types | Counterexamples, rival explanations, corpus gaps, context bounds | Traceability from primary material to interpretation and handling of disconfirming cases |
| **Theoretical & Formal** | Premises, definitions, prior results, and comparison conditions | Proved propositions, core proof ideas, or explicit constructions | Required assumptions, counterexamples, unproved steps | Validity of reasoning and what assumptions were relaxed or solved relative to prior work |

**General rule:** In `idea` mode, include only the problem, gap, target hypothesis/proposition, insight, mechanism/argument path, and rationale — omit observed findings, proof outcomes, or planned evaluation scale. In `results` mode, report only existing traceable evidence; never force numbers into designs where numbers do not belong. If a study falls outside the four rows, synthesize one shared evidence standard from the four verified peer papers first, or report a comparability gap.

**Non-CS Example:** An education interview study comparing how students interpret peer feedback can be blind-ranked against four published qualitative papers on the same question. Writing "interviews showed the approach works" is non-verifiable; the card must trace what interview patterns support the interpretation and what conflicting cases remain, while the coordinator keeps raw transcript locators private.
