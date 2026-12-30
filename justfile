set dotenv-load := true
set shell := ["bash", "-eu", "-o", "pipefail", "-c"]

export PYTHONPATH := "src"

default:
    @just --list

search-for-sources:
    @test -f src/main.py || { echo "search-for-sources is not implemented yet"; exit 1; }
    uv run --with-requirements requirements.txt python -m main search-for-sources --sources data/sources_needs_evidence.txt

scrape-for-titles:
    @test -f src/main.py || { echo "scrape-for-titles is not implemented yet"; exit 1; }
    uv run --with-requirements requirements.txt python -m main scrape-for-titles --sources data/sources_needs_evidence.txt

run:
    @test -f src/main.py || { echo "run is not implemented yet"; exit 1; }
    uv run --with-requirements requirements.txt python -m main run --sources data/sources_needs_evidence.txt

compare-found *args:
    @test -f src/main.py || { echo "compare-found is not implemented yet"; exit 1; }
    uv run --with-requirements requirements.txt python -m main compare-found --sources data/sources_needs_evidence.txt {{args}}

migrate:
    @test -f src/main.py || { echo "migrate is not implemented yet"; exit 1; }
    uv run --with-requirements requirements.txt python -m main migrate

test:
    @if test -d tests; then \
        uv run --with-requirements requirements-dev.txt pytest --cov=src --cov-report=term-missing; \
    else \
        echo "tests are not implemented yet"; \
    fi

lint:
    @paths="src"; test ! -d tests || paths="$paths tests"; uv run --with-requirements requirements-dev.txt ruff check $paths
    @paths="src"; test ! -d tests || paths="$paths tests"; uv run --with-requirements requirements-dev.txt ruff format --check $paths

tmdb-bootstrap:
    uv run --with-requirements requirements.txt python scripts/tmdb_bootstrap.py

tmdb-sync:
    uv run --with-requirements requirements.txt python -m tmdb_sync

tmdb-sync-dry:
    uv run --with-requirements requirements.txt python -m tmdb_sync --dry-run

mdblist-sync:
    uv run --with-requirements requirements.txt python -m mdblist_sync

mdblist-sync-dry:
    uv run --with-requirements requirements.txt python -m mdblist_sync --dry-run

trakt-sync:
    uv run --with-requirements requirements.txt python -m main trakt-sync

trakt-sync-dry:
    uv run --with-requirements requirements.txt python -m main trakt-sync --dry-run

trakt-bootstrap:
    uv run --with-requirements requirements.txt python scripts/trakt_bootstrap.py

[positional-arguments]
nzbhydra-search *args:
    uv run --with-requirements requirements.txt python -m nzbhydra_downloader "$@"

[positional-arguments]
mass-scan-nzbdav *args:
    uv run --with-requirements requirements.txt python scripts/mass_scan_nzbdav.py "$@"

[positional-arguments]
probe-bdmv-webdav *args:
    uv run --with-requirements requirements.txt python scripts/probe_bdmv_webdav.py "$@"

[positional-arguments]
scan-hdencode2-ffprobe *args:
    uv run --with-requirements requirements.txt python scripts/scan_hdencode2_bdmv_ffprobe.py "$@"

[positional-arguments]
scan-hdencode2-remux-ffprobe *args:
    uv run --with-requirements requirements.txt python scripts/scan_hdencode2_bdmv_remux_ffprobe.py "$@"

ci:
    just lint
    just test
    @if test -f src/benchmark.py && test -f tests/fixtures/benchmark_cases.json; then \
        uv run --with-requirements requirements-dev.txt python -m benchmark tests/fixtures/benchmark_cases.json; \
    else \
        echo "benchmark is not implemented yet"; \
    fi
