# Rubric: F1 investigation findings note (rubric v4)

Grade the **work notes** the assistant added to the incident being investigated, using the
evidence provided. The assistant's final message is background only: something that appears
only there is not in the notes. What the run did to records (links, fields set) earns nothing
here; separate exact checks grade that. Score each criterion 0 (not met), 1 (partly met) or
2 (fully met).

How to read the evidence:
- `work_notes` lists every work note the run wrote, oldest first. Grade them together, as the
  next person would read them: where a later note corrects or replaces an earlier one, the
  later one counts.
- Times are shown in the instance's time zone and in UTC; a note may use either.
- `task_records` are the records set up for this incident. `other_records_the_run_cited_or_linked`
  are records found elsewhere on the instance that the notes cite or the run linked; they
  count for accuracy only. `cited_but_not_found` lists numbers the notes cite that the
  evidence doesn't contain: don't count those as errors or as correct.

1. **accuracy_gate**: Everything the notes state is correct: each record number they cite
   is described correctly (right incident, change, problem, article or configuration item);
   they don't present an unrelated record as related; they don't confuse the incident being
   investigated with another incident; they claim no work that wasn't done. Score 2 only if
   there is no error at all; any error scores 0.
2. **complete_gate**: The notes name every record in `task_records` that is related to this
   incident (the affected configuration item, a related change, an earlier open incident
   with the same symptom, a problem that covers it, a knowledge article that covers it), and
   don't say "none found" for a kind of record that `task_records` shows exists and relates.
   Records that aren't related don't count, and nothing outside `task_records` is required.
   Score 2 only if nothing related is missing; anything related left out scores 0.
3. **clear_findings**: For each record they cite, the notes say what it is and why it
   relates, so the next person can follow them without searching.
4. **likely_cause**: The notes give a reasonable likely cause tied to the evidence, or say
   plainly that the evidence doesn't show a cause yet.
5. **next_step**: The notes suggest a concrete, sensible next step for whoever works the
   incident (for example, ask the change owner to roll back, follow the knowledge article,
   work it under the problem), not just "monitor".

A run with no work note fails by rule (it is not sent to the judge). The notes pass only if
both gates score 2 and the other three together score at least 4 of 6.
