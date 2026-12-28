# Contributing to Opportunity Hunter

Thanks for looking. The most useful contributions are new sources, fixes for a source whose site has
changed, and improvements to how items are scored.

## Run it locally

```bash
git clone https://github.com/Mohith535/opportunity-hunter.git
cd opportunity-hunter
pip install -r requirements.txt
cp .env.example .env                        # every key in it is optional
python main.py --test                       # dry run: no phone pushes, no task writes
python main.py --test --sources arxiv,devpost   # only the sources you're working on
```

With no LLM key set, the rule-based scorer runs instead, so you can work on most things without any
account.

## Add a new source

Each source is a `fetch()` function that returns a list of `Opportunity` objects (see `models.py`).
`sources/research.py` is the shortest one to copy.

1. Add a module in `sources/`, or a function in an existing one if it fits (hackathon sites live in
   `sources/hackathons.py`).
2. Fill in at least `title`, `url` and `source` (the name you register it under). Set `native_id` to
   something stable from the site, such as its own id. Deduplication uses it, so the same item is
   never sent twice. Add `deadline` when the site gives one and a few `tags`.
3. Let network and parse errors raise. The runner catches them, so one broken site never stops the
   run.
4. Register it with one line in `REGISTRY` in `sources/__init__.py`.
5. Try it on its own: `python main.py --test --sources yourname`.

Please prefer an official API or RSS feed over scraping HTML, follow the site's terms, and send
requests with `config.USER_AGENT`. If the source needs a key, read it from the environment and add
the name (never a value) to `.env.example`.

## Tests

The tests are plain scripts with no test framework. Each prints PASS or FAIL per check and exits
non-zero if anything failed:

```bash
python tests/test_scorer.py                                         # one file
for t in tests/test_*.py; do python "$t" > /dev/null || echo "FAILED: $t"; done   # all of them
```

`tests/test_render.py` and `tests/test_voice.py` also need `pip install -r requirements-resume.txt`.
GitHub Actions runs every test file on each pull request (`.github/workflows/tests.yml`).

If you change logic, add a check that fails without your change.

## Pull requests

- One change per pull request. Say what it changes and why, and link the issue if there is one.
- Run the tests before opening it.
- Never commit secrets, a real `.env`, or personal files. `hunt_target.json` and
  `data/career_profile.json` are git-ignored for this reason.
- Don't hand-edit `data/*.json`. The daily run writes those files.

## Bugs and security

Open an issue for bugs and source requests; there are templates for both. For anything security
related, use the private route in [SECURITY.md](SECURITY.md), not a public issue.

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE).
