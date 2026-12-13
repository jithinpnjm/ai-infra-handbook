# Trim rules (owner decision, 2026-12-14)

Goal: the owner has little study time. Keep ONLY what a Senior infra/AI-infra SRE needs for the Nebius (Token Factory) next round: Linux + networking + Kubernetes (incl. bare metal) troubleshooting console tasks, GPU node / GPU pod problems end to end, Slurm basics (Nebius runs Slurm and K8s), observability and incident handling, coding later. Quality of kept content stays full: simple beginner-first words.

KEEP (never cut):
- front matter (id, title, sidebar_label, sidebar_position, description), the H1, 'Basics before you start'
- core concepts explained plainly; the canonical command for each task and what its output means
- decision trees, symptom-to-command tables, 'How it fails', 'Console troubleshooting practice' (all cases), common mistakes
- figure lines (`![...](...)` and the italic caption after it): never remove or reorder
- the first heading line of each part so ids/anchors stay sane

CUT (remove whole sections or paragraphs):
- Hands-on lab, Exercises, Practice exercises, Sources / Sources and review notes / 'What was checked and what was not' / 'Not verified here' lists inside chapters
- deep tuning (long sysctl/kernel/NIC parameter catalogues, firmware-level, per-vendor switch CLI blocks), byte-level protocol anatomy (headers, opcodes, packet fields), math derivations and unit-conversion worked arithmetic, benchmarking methodology beyond one example
- history, vendor/product marketing, version-by-version release notes, capacity-planning and procurement discussion
- long worked scenarios beyond the best 2-3 per part; duplicated explanations that another chapter already gives (keep the one in the most relevant chapter)
- rarely-used features and edge cases an SRE would not hit in an interview console round
- checkpoint questions: keep the ~8-10 best per part (practical, troubleshooting, 'what do you check first', core concept); delete trivia/number-recall questions. Use `cut.py FILE --pick 1,2,5,...` (index over all <details> blocks in file)

TARGET SIZE (words after trim, of the current size):
- GPU 4,5,9,10,11 (very large): 15-22%
- all other GPU, Nebius, observability, K8s 3,5,6,7: 30-40%
- Linux, Networking, K8s 1,2,4: 35-45%
A chapter must still read as a complete, connected, beginner-friendly chapter after cutting (no dangling references to removed sections: fix or delete such sentences).

TOOLS: planning/trim/outline.py FILE [minwords] prints heading outline with word counts and line numbers. planning/trim/cut.py FILE LINE... deletes whole sections by heading line number (ORIGINAL numbering, all applied together). Backup of untouched originals: planning/trim/backup_before_trim/. Work by section-level deletion first (cheap, safe), then condense remaining paragraphs only where needed; do NOT rewrite entire files (too large to output).

CHECKS after trimming each file: python3 tools/restore/chain_gate.py FILE (<=0.5 ok); no raw < or { outside code/backticks; balanced code fences and <details> tags; every image path still exists; report words before/after and the list of removed section titles.
