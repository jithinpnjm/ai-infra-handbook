# Brief v3: what stays for the prelims initial round

The owner read the v2 boot-and-processes notes (21,000 words) and said: far too big, with lots of unnecessary parameters and settings for an initial round. Rule he chose: **concepts + debugging + key tunables**.

## KEEP
1. Concepts: how the thing works, in the order a learner needs it, with the "why". Short plain sentences.
2. Debugging: the 10-15 commands an SRE really runs on this topic, each with its sample output (copy from the source) and what the important fields mean. Failure signatures (symptom -> cause -> first check), failure ladders, and "common mistakes".
3. Key tunables: only the few settings an SRE is expected to NAME in an interview (for example swappiness, overcommit, ulimit, cgroup limits, kernel boot parameters like `console=`/`root=`). Each gets one or two lines: what it does and when you would change it.
4. Interview material: checkpoint/drill questions with answer outlines (keep the best 8-12 per source chapter), and worked scenarios reduced to symptom, steps, result.
5. Tables that compare things or map symptoms to causes.

## DROP
Catalogues of parameters, flags, sysctls, config options and file formats; rarely used tools; per-vendor, per-distro, BIOS-vs-UEFI minutiae beyond one comparison; GPU/HPC/fleet-specific tuning; internals no interviewer asks (data-structure layouts, per-kernel-version history); exercise arithmetic; hands-on lab text; figures, analogies, stories; repeated explanations; "AI patterns" and "fleet patterns" sections.

## SIZE
NO word target and no length goal. Do not shorten for the sake of length. Remove only what matches DROP. Everything that is a concept, a debugging step, a key tunable, an interview question or a useful table stays, in full and in its original wording. If a section is half DROP and half KEEP, remove only the DROP lines.

## HOW (for a TRIM task)
The input is an existing detailed notes file (already faithful to the original chapter). Work by EDITING it in place (Read it in chunks, then use Edit to delete the DROP blocks, or rewrite a section only to remove DROP lines). Do not paraphrase or shorten KEEP content, do not add facts, do not invent output. Keep the frontmatter, the H2 per source chapter, `## Practice` and `## Sources`. Keep a short list of what you removed, by category, for your report.

## Output hygiene
No raw angle brackets or curly braces outside code spans and blocks. Do not touch other files. Do not commit or deploy.

## Report (under 100 words)
Path, old and new word count, and the categories you removed with 2-3 examples each.
