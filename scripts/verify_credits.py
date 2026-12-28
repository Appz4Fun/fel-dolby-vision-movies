"""Exercise the daily CLI against live metadata without touching the catalog."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def verify_after_hours(original, recovered):
    # For this film only, TMDB uses the short form of the catalog's AFI credit.
    # https://catalog.afi.com/Catalog/moviedetails/67023
    expected = dict(
        original, film_studio="Warner Bros.", studio="The Criterion Collection"
    )
    if recovered not in (
        dict(expected, production_company="Double Play"),
        dict(expected, production_company="Double Play Productions"),
    ):
        raise SystemExit("Unexpected After Hours credits or unrelated metadata changes")


def main():
    catalog = json.loads(Path("data/releases.json").read_text())
    original = next(
        row
        for row in catalog
        if row["movie_title"] == "After Hours" and str(row["tmdb_id"]) == "10843"
    )
    fields = ("film_studio", "studio", "production_company")
    with TemporaryDirectory() as folder:
        root = Path(folder)
        base = root / "base-releases.json"
        base.write_text("[]")
        path = root / "data/releases.json"
        path.parent.mkdir()
        path.write_text(json.dumps([dict(original, **dict.fromkeys(fields, ""))]))
        subprocess.run(
            [sys.executable, "-m", "metadata_recovery", str(base), "--require-credits"],
            check=True,
            cwd=root,
            env={
                **os.environ,
                "PYTHONPATH": str(Path("src").resolve()),
                "FEL_CREDIT_CACHE": str(root / "cache"),
            },
        )
        [recovered] = json.loads(path.read_text())
        print("After Hours (studio, disc distributor, production company)")
        print(json.dumps([recovered[key] for key in fields]))
        verify_after_hours(original, recovered)


if __name__ == "__main__":
    main()
