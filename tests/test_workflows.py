from pathlib import Path


def test_pages_workflow_configures_git_identity_before_rebase():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")
    prepare_start = workflow.index("- name: Prepare refresh branch")
    prepare_end = workflow.index("- name: Set up Python", prepare_start)
    prepare_step = workflow[prepare_start:prepare_end]

    assert prepare_step.index('git config user.name "github-actions[bot]"') < (
        prepare_step.index("git rebase origin/main")
    )
    assert prepare_step.index(
        'git config user.email "github-actions[bot]@users.noreply.github.com"'
    ) < prepare_step.index("git rebase origin/main")


def test_pages_workflow_updates_existing_refresh_pr_when_data_changes():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")

    assert "- name: Check refresh branch changes" in workflow
    assert "id: refresh_changes" in workflow
    assert "has_tracked_changes=true" in workflow

    update_start = workflow.index("- name: Update refresh branch and PR")
    update_end = workflow.index("- name: No new FEL releases", update_start)
    update_step = workflow[update_start:update_end]

    assert "steps.refresh_changes.outputs.has_tracked_changes == 'true'" in update_step
    assert "steps.release_delta.outputs.pending_release_count != '0'" in update_step
    assert "steps.release_delta.outputs.has_new_releases == 'true'" not in update_step


def test_pages_workflow_regenerates_releases_from_main_data():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")
    prepare_start = workflow.index("- name: Prepare refresh branch")
    prepare_end = workflow.index("- name: Set up Python", prepare_start)
    prepare_step = workflow[prepare_start:prepare_end]

    assert (
        'git show origin/main:data/releases.json > "$RUNNER_TEMP/base-releases.json"'
        in prepare_step
    )
    assert 'cp data/releases.json "$RUNNER_TEMP/previous-releases.json"' in prepare_step
    assert 'cp "$RUNNER_TEMP/base-releases.json" data/releases.json' in prepare_step
    assert "git checkout origin/main -- data/posters" in prepare_step
    assert prepare_step.index(
        'cp data/releases.json "$RUNNER_TEMP/previous-releases.json"'
    ) < prepare_step.index('cp "$RUNNER_TEMP/base-releases.json" data/releases.json')
    assert prepare_step.index(
        'cp "$RUNNER_TEMP/base-releases.json" data/releases.json'
    ) < (prepare_step.index("git checkout origin/main -- data/posters"))


def test_pages_workflow_refreshes_force_with_lease_before_push():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")
    update_start = workflow.index("- name: Update refresh branch and PR")
    update_end = workflow.index("- name: No new FEL releases", update_start)
    update_step = workflow[update_start:update_end]

    fetch_line = 'git fetch origin "$PR_BRANCH:refs/remotes/origin/$PR_BRANCH"'
    assert fetch_line in update_step
    assert update_step.index("git commit -m") < update_step.index(fetch_line)
    assert update_step.index(fetch_line) < update_step.index(
        "git push --force-with-lease"
    )


def test_pages_workflow_dispatches_ci_after_refresh_push():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")
    permissions_start = workflow.index("permissions:")
    permissions_end = workflow.index("concurrency:", permissions_start)
    permissions = workflow[permissions_start:permissions_end]
    update_start = workflow.index("- name: Update refresh branch and PR")
    update_end = workflow.index("- name: No new FEL releases", update_start)
    update_step = workflow[update_start:update_end]

    assert "actions: write" in permissions
    assert 'gh workflow run ci.yml --ref "$PR_BRANCH"' in update_step
    assert update_step.index("git push --force-with-lease") < update_step.index(
        'gh workflow run ci.yml --ref "$PR_BRANCH"'
    )


def test_pages_workflow_prunes_only_added_unreferenced_posters_before_diff_check():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")
    ai_start = workflow.index("- name: Run AI discovery and scraping")
    prune_start = workflow.index("- name: Prune refresh-only stale posters")
    summary_start = workflow.index("- name: Summarize release additions")
    check_start = workflow.index("- name: Check refresh branch changes")
    prune_step = workflow[prune_start:summary_start]

    assert ai_start < prune_start < summary_start < check_start
    assert "python -m main prune-posters" in prune_step
    assert "--base-ref origin/main" in prune_step
    assert "--include-added" in prune_step
    assert "--include-untracked" in prune_step


def test_pages_workflow_does_not_commit_ai_source_registry_churn():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")
    ai_start = workflow.index("- name: Run AI discovery and scraping")
    restore_start = workflow.index("- name: Restore source registry from main")
    prune_start = workflow.index("- name: Prune refresh-only stale posters")
    check_start = workflow.index("- name: Check refresh branch changes")
    restore_step = workflow[restore_start:prune_start]

    assert ai_start < restore_start < prune_start < check_start
    assert "git checkout origin/main -- data/sources_needs_evidence.txt" in restore_step


def test_pages_workflow_uploads_python_and_ai_reconciliation_reviews():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")
    assert (
        '--review-output "$RUNNER_TEMP/python-reconciliation-review.json"' in workflow
    )
    assert '--review-output "$RUNNER_TEMP/ai-reconciliation-review.json"' in workflow
    assert "- name: Upload reconciliation reviews" in workflow
    upload_start = workflow.index("- name: Upload reconciliation reviews")
    upload_end = workflow.index("- name: Restore source registry", upload_start)
    upload_step = workflow[upload_start:upload_end]
    assert "if: always()" in upload_step
    assert "uses: actions/upload-artifact@v7" in upload_step
    assert "name: fel-reconciliation-review" in upload_step
    assert "if-no-files-found: ignore" in upload_step
    assert "retention-days: 14" in upload_step


def test_pages_workflow_does_not_stage_reconciliation_review_files():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")
    staging_start = workflow.index("- name: Check refresh branch changes")
    staging_end = workflow.index("- name: Update refresh branch and PR", staging_start)
    staging = workflow[staging_start:staging_end]
    assert "python-reconciliation-review.json" not in staging
    assert "ai-reconciliation-review.json" not in staging


def test_pages_workflow_uploads_reconciliation_reviews_even_after_failure():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")
    start = workflow.index("- name: Upload reconciliation reviews")
    step = workflow[start : workflow.index("- name: Restore source registry", start)]
    assert "if: always()" in step
    assert "actions/upload-artifact@v7" in step
    assert "if-no-files-found: ignore" in step
    assert "retention-days: 14" in step
    assert "python-reconciliation-review.json" in step
    assert "ai-reconciliation-review.json" in step
    assert "staging" not in step.lower()


def test_pages_workflow_closes_existing_refresh_pr_when_no_pending_releases():
    workflow = Path(".github/workflows/pages.yml").read_text(encoding="utf-8")
    cleanup_start = workflow.index("- name: Close empty refresh PR")
    cleanup_end = workflow.index("- name: No new FEL releases", cleanup_start)
    cleanup_step = workflow[cleanup_start:cleanup_end]

    assert "steps.release_delta.outputs.pending_release_count == '0'" in cleanup_step
    assert "steps.prepare_branch.outputs.pr_number != ''" in cleanup_step
    assert 'gh pr close "$PR_NUMBER"' in cleanup_step
    assert "--delete-branch" in cleanup_step


def test_ci_workflow_can_be_dispatched_for_refresh_branch():
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    trigger_start = workflow.index("on:")
    trigger_end = workflow.index("permissions:", trigger_start)
    trigger_block = workflow[trigger_start:trigger_end]

    assert "workflow_dispatch:" in trigger_block


def test_trakt_sync_workflow_has_required_shape():
    workflow = Path(".github/workflows/trakt-sync.yml").read_text(encoding="utf-8")
    for marker in (
        "name: Sync Trakt FEL List",
        "      - data/withheld.json",
        "if: github.ref == 'refs/heads/main'",
        "ref: main",
        "persist-credentials: false",
        "TRAKT_LIST_SLUG: dolby-vision-fel-1",
        "TRAKT_SECOND_LIST_SLUG: dolby-vision-fel-2",
        "paths:\n      - data/releases.json",
        'cron: "53 10,22 * * *"',
        "workflow_dispatch:",
        "concurrency:\n  group: trakt-sync",
        "${{ secrets.TRAKT_APP_CLIENT_ID }}",
        "${{ secrets.TRAKT_APP_CLIENT_SECRET }}",
        "${{ secrets.TRAKT_REFRESH_TOKEN }}",
        "${{ secrets.TRAKT_SYNC_PAT }}",
        "python -m main trakt-sync",
        "gh secret set TRAKT_REFRESH_TOKEN",
    ):
        assert marker in workflow, f"missing: {marker!r}"


def test_trakt_sync_workflow_rotates_on_always_so_invalidated_tokens_are_persisted():
    workflow = Path(".github/workflows/trakt-sync.yml").read_text(encoding="utf-8")
    rotate_start = workflow.index("- name: Rotate refresh-token secret")
    rotate_end = workflow.index("env:", rotate_start)
    rotate_header = workflow[rotate_start:rotate_end]
    assert "if: always()" in rotate_header
    assert "if: success()" not in rotate_header


def test_historical_replay_is_manual_pinned_and_cache_only():
    workflow = Path(".github/workflows/historical-replay.yml").read_text()
    assert (
        workflow.split("on:\n", 1)[1].split("\n\n")[0].strip() == "workflow_dispatch:"
    )
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "permissions:\n  contents: read\n" in workflow
    assert workflow.count("persist-credentials: false") == 3
    assert "ref: 84df0872486791a38dee511cbc711ad212929cef" in workflow
    assert "ref: d80fce98e7382c972bfb0816c5865dd813247e54" in workflow
    assert "PYTHONPATH: filters/src" in workflow
    assert "sudo unshare --net -- runuser" in workflow
    assert "scripts/historical_replay.py evidence/scripts/inputs.json" in workflow
    for forbidden in ("secrets.", "--live", "actions/cache", "API_KEY"):
        assert forbidden not in workflow


def test_renovate_config_and_workflow_track_pinned_dv_analyzer_tag():
    import json
    import re

    config = json.loads(Path("renovate.json").read_text(encoding="utf-8"))
    assert config["enabledManagers"] == ["custom.regex"]
    managers = config["customManagers"]
    assert len(managers) == 1
    manager = managers[0]
    assert manager["customType"] == "regex"

    python_pattern = manager["matchStrings"][0].replace("(?<", "(?P<")
    src_text = Path("src/dv_analyzer.py").read_text(encoding="utf-8")
    match = re.search(python_pattern, src_text)
    assert match is not None
    assert match.group("datasource") == "docker"
    assert match.group("depName") == "xbmc4lyfe/dv-analyzer"
    assert re.fullmatch(
        r"\d{4}-\d{2}-\d{2}-nightly",
        match.group("currentValue"),
    )

    workflow = Path(".github/workflows/renovate.yml").read_text(encoding="utf-8")
    for marker in (
        'cron: "30 7 * * *"',
        "workflow_dispatch:",
        "3d3c42e5aac5ba805825da76410c181273ba90b1",
        "ghcr.io/renovatebot/renovate:45.60.0@sha256:",
        "select(.isCrossRepository | not)",
        "gh workflow run ci.yml",
        "gh workflow run deploy-pages.yml",
    ):
        assert marker in workflow, f"missing: {marker!r}"
