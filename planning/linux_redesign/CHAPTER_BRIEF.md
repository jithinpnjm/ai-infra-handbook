# Chapter rewrite brief (troubleshooting-round book)

Template chapter, already approved by the owner: `docs/prelim-handbook/troubleshooting-round/linux/01-boot-and-processes.md`. Read its structure first and copy it.

## Task
Take the SOURCE Prelims chapter, copy it into the new book path, and rewrite it so it is a complete self-contained study chapter. The owner has limited study time: cover what the next interview round needs, but each topic in FULL (no pointers like "see the other book").

## Rules
1. Keep every existing concept, command, table, code block and `<details>` checkpoint question from the source. Do not delete content now (trimming happens later).
2. Add a "Basics before you start" section at the start of each part, in plain beginner language (what it is, why it exists, one tiny example), then theory, then interview depth. Define each term the first time it is used.
3. Add or extend content only when needed for a Linux/Kubernetes/GPU-node troubleshooting round for an SRE (Nebius Token Factory SRE): common failure modes, the commands in order, what the output means.
4. Keep the "### How it fails" section per part and the "### Console troubleshooting practice" section at the end of the chapter, with 4 inline cases (#### Case N: title) each having: Situation, What you check first, What the output tells you, The fix.
5. Remove every image reference to `/img/linux-prelims/` or Gemini images. Do NOT add images; the owner's figures are inserted later. Where a figure would help, leave NO placeholder text, just a normal section heading.
6. Voice: simple words, short sentences, warm, no hype. No self-correction text in the chapter (never write "I checked" or "note to self"). No bold lead-ins in paragraphs; use headings.
7. MDX safety: raw `<` or `{` outside code fences breaks the build; put them in backticks. No HTML comments.
8. Front matter: keep id style `tr-linux-NN`, set `sidebar_position` to the chapter number.
9. Length: quality over brevity. It is fine if the chapter grows.

## Gates (run before reporting)
- `python3 tools/rewrite_guard.py HEAD <new file>` style check if available, and `python3 tools/restore/chain_gate.py <new file>` (target at most 1.5, ideally 0.2 or lower).
- Count of `<details>` blocks must be at least the source count.
- Do not run `npm run build`, do not commit, do not touch the original source file.

## Report
Word count before/after, number of checkpoint blocks, chain_gate score, list of sections added, anything uncertain.
