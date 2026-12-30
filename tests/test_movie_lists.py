import json

from build_pages import build_pages


def test_render_joins_only_matching_scores_and_exports_distinct_movies(tmp_path):
    data = tmp_path / "releases.json"
    movie = {
        "movie_title": "An older edition",
        "release_date": "2001",
        "tmdb_id": "1",
        "imdb_id": "tt0000001",
    }
    rows = [
        movie,
        dict(movie, movie_title="Same film", media_type="movie"),
        dict(movie, movie_title="TV", media_type="tv", imdb_id="tt0000003"),
        dict(movie, movie_title="Missing", tmdb_id="", imdb_id=""),
        dict(movie, movie_title="Invalid", tmdb_id="-1", imdb_id="=1+1"),
        dict(
            movie,
            movie_title="Excluded",
            tmdb_id="4",
            imdb_id="tt0000004",
            fel_confirmed=False,
        ),
        dict(
            movie,
            movie_title="Newer film",
            tmdb_id="2",
            imdb_id="tt0000002",
            release_date="2025",
        ),
    ]
    data.write_text(json.dumps(rows))
    (tmp_path / "ratings.json").write_text(
        json.dumps(
            {
                "tt0000001": {
                    "media_type": "movie",
                    "imdb": 7.1,
                    "tomatoes": 0,
                    "metacritic": 97,
                    "extra": "omit me",
                },
                "tt0000002": {"media_type": "tv", "imdb": 9},
                "tt0000003": {"media_type": "tv", "imdb": 8},
                "": {"media_type": "movie", "imdb": 10},
            }
        )
    )
    dist = tmp_path / "dist"
    build_pages(data, dist, tmp_path / "posters")
    assert json.loads(data.read_text()) == rows
    public = json.loads((dist / "releases.json").read_text())
    assert public[0]["movie_title"] == "Newer film"
    assert [r["ratings"] for r in public] == [
        {},
        *[{"imdb": 7.1, "tomatoes": 0, "metacritic": 97}] * 2,
        {"imdb": 8},
        {},
        {},
        {},
    ]
    assert (dist / "imdb.txt").read_text().splitlines() == ["tt0000002", "tt0000001"]
    assert (dist / "letterboxd.csv").read_text().splitlines() == ["tmdbID", "2", "1"]
    assert json.loads((dist / "tmdb.json").read_text()) == {
        "items": [
            {"media_type": "movie", "media_id": 2},
            {"media_type": "movie", "media_id": 1},
        ]
    }
    html = (dist / "dashboard.html").read_text()
    assert "omit me" not in html
    for key in ("imdb", "tomatoes", "metacritic"):
        assert f'data-rating="{key}"' in html
    for name in ("letterboxd.csv", "tmdb.json", "imdb.txt"):
        assert f'href="{name}" download' in html
    assert (
        'href="https://www.themoviedb.org/list/8744334-dolby-vision-profile-7-fel-blu-rays"'
        in html
    )
    assert "TMDB list ↗" in html
