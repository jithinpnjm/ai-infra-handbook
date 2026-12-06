# Brief: consolidate a volume into a short prelims chapter

Owner is preparing for a Senior SRE prelims interview (11 Dec). He wants a SHORT quick-study book that teaches the basics to advanced of one area in a single understandable flow, built ONLY from his own full chapters in `docs/` (not from memory). The first attempt was written from memory and he rejected it as useless. Do not repeat that.

## Method
1. Read the area's chapter titles and headings first, and the scope rows for your area in `docs/prelim-plan.md` (the "Topic map" table; its subtopics and [MUST] marks reflect what the interview needs).
2. Read the source chapters (selectively by section; they are very long) and consolidate them into a few useful chapters in `docs/prelim-handbook/`.
3. Keep the source's correct wording, mechanisms, commands and numbers. Do not invent facts. If unsure, leave it out.

## Keep
- The mental model and the end-to-end flow, in teaching order: what it is, how it works, how it fails, how you debug it.
- Mechanisms and the "why". Key commands, each with what to look for in the output.
- Tables for comparisons and for failure symptom -> cause -> check.
- Advanced items a senior interviewer asks (the [MUST]/[SHOULD] topics in the prelim-plan map).
- At the end of each chapter: 8-10 closing questions to answer aloud (reuse interview Q&A or checkpoint questions from the source where they exist), then a "Sources" list of the source chapter filenames used.

## Skip (owner was explicit)
Docker/image-building/registry material, Dockerfile content, long YAML/manifest examples and listings (a 3-8 line snippet only when the idea cannot be understood without it), indexes and tables of contents, labs and setup walkthroughs, history, stories and analogies, tool installation, vendor-specific or GPU/ML-specific detail not in the prelim-plan map, long code samples, exhaustive option lists, anything "nice to know".

## Size
Short. Linux, Networking, Kubernetes: about 4,000-5,000 words each (one or two files). Python: about 3,000. Terraform+Ansible: about 3,500. Observability: about 2,000. Dense and plain, short sentences, no filler. Do not pad and do not exceed.

## Files
- Overwrite the existing `docs/prelim-handbook/0N-<area>.md` for your area (keep its frontmatter shape: id `ph-0N-...`, title, sidebar_label, sidebar_position, description). A second file for one area, if needed, uses the next position decimal (e.g. 1.5) and a `-part2` suffix.
- Do not touch other files. Do not commit or deploy.
- MDX safety: no raw angle brackets or curly braces outside code spans and blocks. Run nothing that needs the network.

## Report back (under 120 words)
Files written with word counts, the source chapters used, and anything important you deliberately left out.
