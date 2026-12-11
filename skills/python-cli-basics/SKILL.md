---
name: python-cli-basics
description: Conventions for small Python command-line apps.
---

- Use argparse with subcommands; keep `main(argv=None)` testable.
- Keep logic in functions, I/O at the edges.
- Store data in a JSON file; write atomically (temp file, then replace).
- Return non-zero exit codes on errors and print messages to stderr.
