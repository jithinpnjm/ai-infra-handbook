# Brief v2: detailed, source-faithful study notes for the prelims

The owner (an SRE preparing for Nebius prelims, interview 11 Dec) rejected the first rebuilds: they read like a quick walk-through written in the model's own words with no detail. He wants detailed study notes he can LEARN from and PRACTISE with, built from his own original chapters. There is no word limit. Detail and fidelity beat brevity.

## Method (mandatory)
1. For each assigned source chapter: list its headings first (`grep -n "^#"`), then READ THE WHOLE CHAPTER in chunks (Read with offset/limit, about 300-400 lines at a time). Do not write from memory or general knowledge.
2. Write the notes section by section, following the source's own order and headings. Every technical section of the source must appear, condensed but with its specifics.
3. Self-check before finishing: list the source headings and confirm each technical one is represented or deliberately skipped (say which, in your report).

## What to keep (copy faithfully, tightened)
- Every mechanism and the "why", in short plain sentences.
- Every command with its sample output copied from the source in a code block, plus the explanation of what each important field or line means. If the source has no output sample, give the command and what to look for, but never invent output.
- Every table (copy it), every number, threshold, default and formula.
- Failure ladders, symptom -> cause -> check lists, "common mistakes" lists.
- Worked scenarios, shortened to: symptom, steps, result.
- Drill/checkpoint questions with their answer outlines (keep them; they are the practice material).

## What to drop
Figure and image references and captions, analogies and "Suppose you..." story openings, motivational text, cross-reference boilerplate, "Sources and review notes", lab setup walkthroughs, installation steps, Docker/image-building/registry material, manifests or YAML longer than about 10 lines, vendor-specific or GPU/ML detail that is not core to the topic, history.

## Size and style
No word cap. HARD TARGET: keep about 25-30 percent of each source chapter's words, and never more than about 4,500 words per source chapter. (A first attempt kept 60 percent and was far too long to study in two weeks.) Cut by dropping lower-value detail, repeated explanations, exercises' arithmetic and secondary sub-topics; keep mechanisms, commands with real output, tables, ladders and drill questions. One output file with two or three source chapters is therefore about 6,000-10,000 words. Plain short sentences, no filler, no stories, no invented facts. Do not tell the reader what they will learn.

## Output
- Path given in your task, under `docs/prelim-handbook/<area>/`. Frontmatter: `id` (unique, e.g. ph-linux-01), `title`, `sidebar_label`, `sidebar_position`, `description`. Then one H1, then one H2 per source chapter (with H3s for its sections).
- End the file with `## Practice` (the source's drill questions with answer outlines) and `## Sources` (source filenames and the section headings used).
- MDX safety: no raw angle brackets or curly braces outside code spans and code blocks; write them in backticks.
- Do not touch other files. Do not commit or deploy. No network.

## Report (under 120 words)
File path, word count, for each source chapter how many headings were read versus skipped (and which), and anything you were unsure about.
