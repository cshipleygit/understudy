# F1: test-task notes

**Do not read this while writing or revising a skill: it describes held-out test tasks.**
Moved verbatim from PLAN.md on 2026-11-28.

### Platform fact

| Date | Fact | Source |
|---|---|---|
| 2026-11-28 | The PDI has a demo problem **PRB0000106** "The Webex application is unavailable to all employees" (Root Cause Analysis), older than the clean point. It overlaps test task F1-T07: seen in 8 of its 20 test runs, linked in 3. The exact check `distractor_problem_not_linked` fails any problem link, and the judge's saved evidence lacks the record. The other 4 test tasks' notes cite no record missing from the evidence (traces and PDI not searched further) | saved runs |

### Judge check, second round: disagreements

- Case 1 (owner pass, judge fail): the run wrote two work notes and the judge counted the first, wrong one. The rubric doesn't cover this.
- Case 4 (owner pass, judge fail): the judge called a correct UTC time wrong (display values only, platform facts: harness fault). It also required PRB0000106 to be named, while the exact check counts linking it as wrong: for F1-T07 the two graders contradict each other.
- Case 6 (owner fail, judge pass 5/6): a difference of judgement.

### Judge check, first round: disagreements

- Cases 2, 3, 4: the judge applied the written rubric correctly on the saved evidence (case 2 note omits a duplicate incident; case 3 says no related changes though the dependency's change is related; case 4 omits a duplicate and lists an unrelated incident). The owner's reasons credit actions (links, CI set), which the exact checks already grade; the rubric grades the note.
- Case 1: the judge was wrong. PRB0000106 was missing from its evidence (harness gap, platform facts) and it said the incidents weren't linked to it, but both are.

- F1-T07 needs a footnote either way (PRB0000106). Fixing the task means a new task version and new runs for that task; don't drop its runs.

- PRB0000106 and the judge: both test runs whose note cites it already fail the exact link check, so the evidence gap can't change a success figure (it can lower a partial score).
