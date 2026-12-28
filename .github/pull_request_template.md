## What and why

<!-- What does this change, and why? Link the issue if there is one: "Closes #12". -->

## How I tested it

<!-- e.g. python main.py --test --sources yourname, and which tests/test_*.py you ran -->

## Checklist

- [ ] The tests pass (`for t in tests/test_*.py; do python "$t" > /dev/null || echo "FAILED: $t"; done`)
- [ ] No secrets, real `.env`, or personal files are included
- [ ] `data/*.json` is untouched (the daily run writes it)
