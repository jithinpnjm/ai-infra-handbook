# Part 3 Python rewrite (started 2026-12-06)
User verdict: old Part 3 (17 chapters, ~420k words) is unreadable, code unexplained. Wants a complete rewrite, all diagrams as SVG.

Rules for new chapters (files docs/part-03-python/nNN-*.md, ids py-NN, sidebar_position NN):
- Beginner-first. One idea at a time. Every code block followed by what each line does + exact output (run it first).
- 2-4k words. Practice with answers, check-yourself with answers, "what you learned".
- 2-4 hand-made SVGs per chapter: planning/image_tools/svgkit.py, figure scripts planning/image_tools/py_figs_chNN.py, output docs/part-03-python/img/pyNN-*.svg. Preview: headless Chrome screenshot (/tmp/prev.sh).
- Old chapters kept as "Reference ..." (sidebar_position 101+), to be mined, not deleted.

Planned: 1 first programs (DONE) | 2 text+numbers | 3 lists/tuples/dicts/sets | 4 decisions+loops | 5 functions | 6 files/paths/JSON/CSV |
7 errors | 8 modules/venv/pip | 9 classes+dataclasses | 10 comprehensions/generators | 11 running commands (subprocess/argparse/logging) |
12 HTTP/APIs | 13 concurrency | 14 testing pytest | 15 numpy/pandas intro | 16 capstone infra tools.
