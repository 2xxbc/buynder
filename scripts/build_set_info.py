"""Build set_info.json (repo root): every PokeTrace set's name and, when TCGCSV knows it, its release date.
Why: our database has no release dates, so the Sets page reads them from this file. (PokeTrace's own cardCount counts
each printing separately, e.g. 484 for Base Set, so it is NOT stored.) Nothing is written to the database.
Requests: 5 to PokeTrace /v1/sets (100 per page) + 1 to TCGCSV (groups). Reads POKETRACE_API_KEY from .env itself.
Run:  ~/pokemarket/venv/bin/python scripts/build_set_info.py     then commit set_info.json
"""
import json, os, re, sys, time
import requests
from dotenv import load_dotenv
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the repo root
import pt_alert  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "set_info.json")
load_dotenv(os.path.expanduser("~/pokemarket/.env"))
KEY = os.getenv("POKETRACE_API_KEY")
if not KEY:
    sys.exit("POKETRACE_API_KEY not found")


def norm(name):
    """Same idea as tcgcsv_sync.norm_set: drop a leading 'SV01: ' style code, punctuation and case."""
    name = re.sub(r"^[a-z0-9]+: ", "", (name or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", name.replace("&", "and")).strip()


sets, cursor = [], None
for _ in range(10):
    params = {"game": "pokemon", "limit": 100}
    if cursor:
        params["cursor"] = cursor
    r = requests.get("https://api.poketrace.com/v1/sets", headers={"X-API-Key": KEY}, params=params, timeout=60)
    pt_alert.note(r)
    body = r.json()
    sets += body.get("data") or []
    page = body.get("pagination") or {}
    if not (page.get("hasMore") and page.get("nextCursor")):
        break
    cursor = page["nextCursor"]
    time.sleep(0.3)

groups = requests.get("https://tcgcsv.com/tcgplayer/3/groups", headers={"User-Agent": "buynder-set-info"}, timeout=60).json().get("results") or []
dates = {}
for g in groups:
    day = (g.get("publishedOn") or "")[:10]
    if day:
        dates.setdefault(norm(g["name"]), day)

# TCGCSV stamps old catch-all groups (POP Series 1-9, promos, trainer kits) with the day they were added, not a real
# release date. A date shared by many sets is that kind of stamp, so don't show it.
import collections
shared = {d for d, n in collections.Counter(dates.values()).items() if n > 8}
dates = {k: v for k, v in dates.items() if v not in shared}

out = {s["slug"]: {"name": s.get("name"), "released": dates.get(norm(s.get("name")))} for s in sets}
with open(OUT, "w") as f:
    json.dump(out, f, indent=0, sort_keys=True)
print(f"{len(out)} sets, {sum(1 for v in out.values() if v['released'])} with a release date -> {OUT}")
