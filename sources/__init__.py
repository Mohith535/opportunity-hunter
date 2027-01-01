"""
Source registry.

Each source module exposes a `fetch() -> list[Opportunity]`. They are registered
here by name. main.py iterates the registry; `--sources a,b` filters it; adding a
new source later is "write the module + add one line here".
"""

from . import ats, contests, github, hackathons, internships, kaggle, news, programs, remote, research

# name -> fetch callable
REGISTRY = {
    "arxiv": research.fetch,
    "github": github.fetch,
    "hackernews": news.fetch_hackernews,
    "devpost": hackathons.fetch_devpost,
    "devfolio": hackathons.fetch_devfolio,
    "hackerearth": hackathons.fetch_hackerearth,  # HackerEarth hackathons + hiring challenges
    "hack2skill": hackathons.fetch_hack2skill,    # Hack2Skill (many Google-backed builds in India)
    "clist": contests.fetch_clist,
    "kaggle": kaggle.fetch,            # official Kaggle competitions (free token)
    "mlh": hackathons.fetch_mlh,
    "unstop": hackathons.fetch_unstop,
    "programs": programs.fetch,        # curated flagship-programs watchlist
    "internships": internships.fetch,  # SimplifyJobs aggregator (verified)
    "ats": ats.fetch,                  # company career boards (Greenhouse/Ashby/Lever)
    "remote": remote.fetch,            # remote jobs open to India/worldwide (Himalayas, credited)
    "unstop_jobs": hackathons.fetch_unstop_jobs,  # hourly watcher only: "unstop" already covers these daily
}


# Not in the default (daily) set: the daily already reads these through a wider source.
FRESH_ONLY = {"unstop_jobs"}


def available_sources() -> list[str]:
    return list(REGISTRY)


def get_sources(names: list[str] | None = None) -> dict:
    """Return the subset of the registry to run.

    `names=None` -> all registered sources. Unknown names are ignored.
    """
    if not names:
        return {n: f for n, f in REGISTRY.items() if n not in FRESH_ONLY}
    return {n: REGISTRY[n] for n in names if n in REGISTRY}
