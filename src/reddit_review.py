"""Read-only comparison of discovery leads with independently accepted movies."""

from collections import Counter, defaultdict
import json
from pathlib import Path
import re

from merge import canonical_title_key
from models import release_from_dict


def keys(row):
    return {
        (canonical_title_key(t), row.release_date[:4])
        for t in re.split(r"(?i)\s+aka\s+", row.movie_title)
        if canonical_title_key(t)
    }


def compare(candidates, base, head, output):
    def load(path):
        return [
            release_from_dict(item)
            for item in json.loads(Path(path).read_text(encoding="utf-8"))
        ]

    existing, final = load(base), load(head)
    known = {r.tmdb_identity for r in existing if r.tmdb_identity}
    index = defaultdict(set)
    for r in existing + final:
        if r.media_type == "movie":
            for key in keys(r):
                index[key].add(r.tmdb_identity)
    raw = json.loads(Path(candidates).read_text(encoding="utf-8"))
    policy = json.loads(
        (Path(__file__).resolve().parents[1] / "data/withheld.json").read_text(
            encoding="utf-8"
        )
    )
    held = [
        *policy["excluded"].values(),
        *(entry["release"] for entry in policy["quarantined"].values()),
    ]
    held_keys = set().union(*(keys(release_from_dict(item)) for item in held))
    held_ids = {release_from_dict(item).tmdb_identity for item in held} - {""}
    available = held_ids | {
        r.tmdb_identity for r in existing + final if r.tmdb_identity
    }
    aliases = json.loads(
        (Path(__file__).resolve().parents[1] / "data/reddit_aliases.json").read_text()
    )
    # Reviewed film identities never authorize a new pressing or change metadata.
    mapped = {
        (canonical_title_key(a["title"]), a["year"]): a
        for a in aliases
        if a["identity"] in available
    }
    report = []
    for entry in raw:
        row = release_from_dict(entry)
        ids = set().union(*(index[k] for k in keys(row)))
        alias = mapped.get((canonical_title_key(row.movie_title), row.release_date[:4]))
        if alias:
            ids.add(alias["identity"])
        if row.tmdb_identity:
            ids.add(row.tmdb_identity)
        if row.media_type != "movie":
            result = "ambiguous"
        elif keys(row) & held_keys or ids & held_ids:
            result = "withheld"
        elif not ids:
            result = "needs_evidence"
        elif (
            len(ids) != 1
            or not ids <= available
            or (alias and alias.get("edition_review"))
        ):
            result = "ambiguous"
        elif ids & known:
            result = "existing"
        else:
            result = "eligible"
        report.append(
            dict(
                origin=entry.get("origin", "post"),
                title=row.movie_title,
                year=row.release_date,
                result=result,
                possible_matches=sorted(ids - {""}),
            )
        )
    counts = Counter(item["result"] for item in report)
    print(
        "CoreElecOS film comparison "
        + " ".join(
            f"{k}={counts[k]}"
            for k in ("existing", "withheld", "ambiguous", "needs_evidence", "eligible")
        )
    )
    Path(output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
