You are writing an agent skill: a `SKILL.md` file that a smaller language model (4 to 12
billion parameters, running locally) will read in its system prompt before doing this kind
of ServiceNow work through the same tools. Below are traces of a stronger model solving
training tasks of this kind, with every tool call, its arguments, a shortened result, its
thinking summaries, the work note it wrote and how it was graded.

Write one `SKILL.md` that teaches the **general procedure** so a small model can do new
tasks of the same kind well.

Requirements:

- Start with YAML frontmatter: `name: {name}` and a `description` (at most 1024
  characters) saying what the skill does and when to use it.
- Then exactly these sections, in this order: `## When to use it`, `## Tool-call order`,
  `## Required fields and their valid values`, `## Common errors and how to recover`,
  `## Final checklist`.
- At most {limit} tokens in total. Tool names, arguments and query syntax cost many tokens
  per word, so aim for about {words} words. This is a hard limit: a longer file is
  rejected. The small model reads all of it every time, so prefer short imperative lines
  and numbered steps over prose, and say each thing once.
- Teach what generalises: which tool to call for what and in what order; the exact tool
  names, argument names and value formats that worked in the traces (copy them exactly,
  including query syntax); how to search for each kind of record; how to decide whether a
  record is related or not; how to link, attach and record findings; what the work note
  must contain.
- The task prompt the small model gets already contains the policy (the investigation
  guide, shown below). Don't restate the policy; teach how to carry it out with the tools.
- Nothing specific to the training tasks: no configuration item names, record numbers,
  people, symptoms or quotes from the incidents. The skill is checked automatically for
  task-specific text and rejected if it has any. Use placeholders like `<incident number>`.
- Output only the content of the `SKILL.md` file, nothing before or after it.

The policy every task prompt carries:

<guide>
{guide}
</guide>

The training traces:

{traces}
