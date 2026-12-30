from pathlib import Path
import json
from dataclasses import replace

import pytest

import ai_scrape
import compare


HEADER = "Example (1998)"
REPORT = """Disc Title: Example
Disc Label: EXAMPLE_1998_UHD
Disc Size: 84000000000 bytes
Protection: AACS2
BDInfo: 0.7.5.5
PLAYLIST REPORT:
Name: 00002.MPLS
Length: 1:52:55.935
Total Bitrate: 100 Mbps
VIDEO:
MPEG-H HEVC Video 79,882 kbps 2160p / 23.976 fps / 10 bits / HDR10 / BT.2020
* MPEG-H HEVC Video 18,041 kbps 1080p / 23.976 fps / 10 bits / Dolby Vision / BT.2020
AUDIO:
English TrueHD 5678 kbps
SUBTITLES: English"""
SOURCE = HEADER + "\n" + REPORT
QUOTE = HEADER + " | " + " ".join(REPORT.split())
ROW = compare.FoundCandidate("Example", "1998", "https://source.test", QUOTE, "ai")


@pytest.mark.parametrize(
    "source",
    [
        SOURCE,
        QUOTE,
        f"<pre>{SOURCE}</pre>",
    ],
)
def test_report_survives_both_filters(source):
    assert list(compare._opus_records(source)) == [QUOTE]
    assert compare.validate_ai_candidates([ROW], source) == [ROW]


@pytest.mark.parametrize(
    "bad",
    [
        REPORT,
        SOURCE.replace("18,041", "2,100"),
        SOURCE.replace("18,041", "2096"),
        SOURCE.replace("23.976", "24", 1),
        SOURCE.replace("1080p", "2160p"),
        SOURCE.replace("HDR10", "SDR"),
        SOURCE.replace("Dolby Vision", "HDR10"),
        SOURCE.replace("18,041 kbps", "unknown"),
        SOURCE.replace("00002.MPLS", "unknown"),
        SOURCE.replace("18,041", "18,04"),
        SOURCE.replace("00002.MPLS", "00002.MPLS 00003.MPLS"),
        SOURCE.replace("Example (1998)", "Other (1998)"),
        SOURCE.replace("EXAMPLE_1998", "EXAMPLE_2000"),
        SOURCE.replace("Disc Title: Example", "Disc Title: Other"),
        SOURCE.replace("EXAMPLE_1998", "OTHER_1998"),
        SOURCE.replace("EXAMPLE_1998_UHD", "EXAMPLE_UHD_2000"),
        SOURCE.replace("EXAMPLE_1998_UHD", "EXAMPLE_1998_UHD_2000"),
        SOURCE.replace("Example (1998)", "Example (1998) | Other (1998)"),
        SOURCE.replace("* MPEG", "AUDIO: * MPEG"),
        SOURCE + "\nNot FEL",
        SOURCE + " MEL",
        SOURCE + " REMUX",
        SOURCE + " HYBRID",
        SOURCE + " HDR10-only",
        SOURCE + "\n" + REPORT,
        SOURCE.replace("18,041", "2099") + " Profile 7 FEL",
        SOURCE.replace("* MPEG", "Disc Title: Example * MPEG"),
        f"<h1>{HEADER}</h1><pre>{REPORT}</pre><pre>{REPORT}</pre>",
        f"<h1>[BD]Example.1998.Hybrid.REMUX</h1><pre>{REPORT}</pre>",
        f"<h1>{HEADER} UK edition, report below is for the US edition only</h1><pre>{SOURCE}</pre>",
        f"<h1>Other (1998)</h1><pre>{SOURCE}</pre>",
        f"<h1>Example (1999)</h1><pre>{SOURCE}</pre>",
        f"<h1>{HEADER}</h1><h1>Other (1998)</h1><pre>{SOURCE}</pre>",
        SOURCE + "x" * 20001,
    ],
)
def test_no_partial_cross_disc_or_mel_reports(bad):
    assert not compare._opus_records(bad)
    assert not compare.validate_ai_candidates([replace(ROW, evidence=bad)], bad)


def test_full_report_is_required_for_source_binding():
    for row in (
        replace(ROW, title="Other"),
        replace(ROW, year="2000"),
        replace(ROW, evidence=QUOTE.replace("18,041", "18,045")),
        replace(ROW, evidence=QUOTE.split(" AUDIO:")[0]),
    ):
        assert not compare.validate_ai_candidates([row], SOURCE)


@pytest.mark.parametrize(
    "suffix", ["Hybrid", "HDR10-only", "REMUX", "injected RPU", "EL 2,100 kbps"]
)
def test_explicit_fel_label_cannot_override_exclusion(suffix):
    source = HEADER + " Profile 7 FEL " + suffix
    assert not compare._opus_records(source)
    assert not compare.validate_ai_candidates([replace(ROW, evidence=source)], source)


def test_all_models_receive_the_same_whole_report(monkeypatch):
    seen = []

    def check(self, system, data, schema):
        seen.append(json.loads(data)["0"]["evidence"])
        return '{"0":true}'

    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr(compare.AIClient, "structured_response", check)
    settings = compare.AISettings("test", anthropic=True, model=compare.ANTHROPIC_MODEL)
    with compare.AIClient(settings) as client:
        rows = ai_scrape.ai_extract_releases(client, [(ROW.source_url, SOURCE)])
    reviewed = ai_scrape.review_opus_releases(rows, settings)
    assert seen == [QUOTE] * 4
    assert len(reviewed) == 1


def test_sequel_numerals_match_only_the_same_sequel():
    source = (
        SOURCE.replace("Example", "Example II")
        .replace("EXAMPLE_", "EXAMPLE_II_")
        .replace("Example II (", "Example 2 (")
    )
    assert compare._opus_records(source)
    assert not compare._opus_records(source.replace("Example 2 (", "Example ("))
    assert not compare._opus_records(
        SOURCE.replace("Disc Title: Example", "Disc Title: Example II")
    )


@pytest.mark.parametrize(
    "bad",
    [
        SOURCE.replace(" / Dolby Vision", " / No Dolby Vision"),
        SOURCE.replace(" / HDR10", " / Not HDR10"),
        SOURCE.replace("Length:", "Missing:"),
        SOURCE.replace("VIDEO:", "Comments:"),
        SOURCE.replace("AUDIO:", "Notes:"),
        SOURCE.replace("Example (", "!!! ("),
        HEADER + " Profile 7 FEL MPEG-H HEVC Video 2099 kbps 1080p / Dolby Vision",
    ],
)
def test_unbound_or_incomplete_evidence(bad):
    assert not compare._opus_records(bad)
    reasons = []
    assert not compare.validate_ai_candidates(
        [replace(ROW, evidence=bad)], bad, reasons
    )
    assert reasons


def test_publish_only_after_review(monkeypatch, tmp_path):
    import main

    monkeypatch.setattr(main, "_enrich_if_possible", lambda rows: None)
    result = ai_scrape._publish_ai_releases(
        [ai_scrape._candidate_to_release(ROW, "now")], tmp_path
    )
    assert result[0].fel_evidence.quote == (
        "Example (1998) | BDInfo 00002.MPLS | 2160p HEVC HDR10 79882 kbps / 23.976 fps | "
        "1080p HEVC Dolby Vision EL 18041 kbps / 23.976 fps"
    )


@pytest.mark.parametrize(
    "notice",
    ["Correction: not FEL on the physical UHD.", "Streaming <b>hybrid</b>", "MEL"],
)
def test_report_exclusions_outside_pre(notice):
    for source in (
        f"<article><pre>{SOURCE}</pre><p>{notice}</p></article>",
        f"<p>{notice}</p><div><pre>{SOURCE}</pre></div>",
    ):
        assert not compare._opus_records(source)
        assert not compare.validate_ai_candidates([ROW], source)


@pytest.mark.parametrize("source", [SOURCE, f"<h1>{HEADER}</h1><pre>{REPORT}</pre>"])
@pytest.mark.parametrize("stream", [True, False])
def test_openai_votes_on_canonical_report(monkeypatch, source, stream):
    calls = []

    def respond(self, payload):
        calls.append(payload)
        assert json.loads(payload["input"])["0"]["evidence"] == QUOTE
        body = json.dumps(
            {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": '{"0":true}'}],
                    }
                ],
            }
        )

        if stream:
            return (
                'event: response.completed\ndata: {"type":"response.completed","response":'
                + body
                + "}\n\n"
            )
        return body

    monkeypatch.setattr(compare.AIClient, "_post_response", respond)
    with compare.AIClient(compare.AISettings("test")) as client:
        rows = client.extract_candidates(ROW.source_url, source)
        assert compare.validate_ai_candidates(rows, source) == [ROW]
        assert not client.extract_candidates(
            ROW.source_url, source.replace("18,041", "2,100")
        )
    assert len(calls) == 1


def test_context_is_preserved_but_cannot_supply_missing_report_fields():
    source = f"<h1>{HEADER}</h1><nav>REMUX</nav><article><pre>{SOURCE}</pre><p>UK disc.</p></article>"
    evidence = QUOTE + " | Source context: Example (1998) UK disc."
    assert list(compare._opus_records(source)) == [evidence]
    row = replace(ROW, evidence=evidence)
    assert compare.validate_ai_candidates([row], source) == [row]
    assert not compare.validate_ai_candidates([ROW], source)
    assert not compare._opus_records(source.replace("AUDIO:", ""))


@pytest.mark.parametrize("html", [True, False])
def test_dotted_heading_context(html):
    def source(heading):
        return (
            f"<h1>{heading}</h1><pre>{REPORT}</pre>"
            if html
            else heading + "\n" + REPORT
        )

    conflict = source(
        "[BD]Example.1998.UK.edition; report below is for the US edition only"
    )
    assert not compare._opus_records(conflict)
    assert not compare.validate_ai_candidates([ROW], conflict)
    heading = "[BD]Example.1998.COMPLETE.UHD.BluRay"
    evidence = QUOTE + " | Source context: " + heading
    assert list(compare._opus_records(source(heading))) == [evidence]
    row = replace(ROW, evidence=evidence)
    assert compare.validate_ai_candidates([row], source(heading)) == [row]
    assert not compare.validate_ai_candidates([ROW], source(heading))


def test_streamed_vote_requires_completion(monkeypatch):
    monkeypatch.setattr(
        compare.AIClient,
        "_post_response",
        lambda *_: 'event: response.failed\ndata: {"type":"response.failed"}\n\n',
    )
    with (
        compare.AIClient(compare.AISettings("test")) as client,
        pytest.raises(compare.AIResponseFormatError),
    ):
        client.extract_candidates(ROW.source_url, SOURCE)


REPLAY = json.loads((Path(__file__).parent / "fixtures/disc_replay.json").read_text())
assert len({(r["title"], r["year"]) for r in REPLAY}) == 75


@pytest.mark.parametrize("case", REPLAY, ids=lambda r: r["title"])
def test_disc_replay(case):
    record = case["record"]
    candidate = replace(ROW, title=case["title"], year=case["year"], evidence=record)
    assert list(compare._opus_records(record)) == ([record] if case["accept"] else [])
    assert compare.validate_ai_candidates([candidate], record) == (
        [candidate] if case["accept"] else []
    )


@pytest.mark.parametrize(
    "words,accepted",
    [("listed as", True), ("not listed as", False), ("Other listed as", False)],
)
def test_listed_as(words, accepted):
    line = f"Example (1998) {words} Profile 7 FEL"
    assert (
        bool(compare.validate_ai_candidates([replace(ROW, evidence=line)], line))
        is accepted
    )


@pytest.mark.parametrize(
    "label",
    ["BLU-RAY UHD", "AChild", "A", "A Child 1999 UHD", "A Child 1998 HEVC Other"],
)
def test_generic_disc_needs_exact_other_field(label):
    source = (
        QUOTE.replace("Example (1998)", "A Child (1998)")
        .replace("Disc Title: Example", "Disc Title: BLU-RAY UHD")
        .replace("EXAMPLE_1998_UHD", label)
    )
    assert not compare._opus_records(source)
    assert not compare.validate_ai_candidates(
        [replace(ROW, title="A Child", evidence=source)], source
    )


@pytest.mark.parametrize(
    "case",
    [
        r
        for r in REPLAY
        if r["title"].startswith(
            ("Kill Bill", "Didi", "Full Circle", "Corrective", "The Slumber")
        )
    ],
    ids=lambda r: r["title"],
)
def test_paired_disc_identity_is_specific(case):
    import re

    record = case["record"]
    for bad in (
        re.sub(r"Disc Title: .*? Disc Label:", "Disc Title: Other Disc Label:", record),
        re.sub(r"Disc Label: .*? Disc Size:", "Disc Label: Other Disc Size:", record),
        re.sub(r"\d{5}\.MPLS", "99999.MPLS", record),
        re.sub(r"Length: \S+", "Length: 0:01:00.000", record),
        record.replace("(" + case["year"] + ")", "(1901)"),
        re.sub(r"[\d,]+ kbps (?:\([\d.]+%\) )?1080p", "2100 kbps 1080p", record),
    ):
        assert bad != record
        assert not compare._opus_records(bad)
        candidate = replace(ROW, title=case["title"], year=case["year"], evidence=bad)
        assert not compare.validate_ai_candidates([candidate], bad)


@pytest.mark.parametrize(
    "name,disc,label",
    [
        (
            "The Example II",
            "Example II, The – 4K Ultra HD™",
            "The Example 2 1998 GER UHD",
        ),
        (
            "Bill & Ted's Adventure",
            "Bill and Ted’s Adventure",
            "Bill and Teds Adventure 1998 theatrical cut",
        ),
        ("Example?", "Example? – Ultra HD", "Example 1998 KOR UHD"),
        (
            "Example",
            "Example Unrated Director's Cut",
            "Example 1998 2160p EUR DTS:X 7.1",
        ),
    ],
)
def test_pressing_variants(name, disc, label):
    import bdinfo

    q = (
        QUOTE.replace(HEADER, name + " (1998)")
        .replace("Title: Example", "Title: " + disc)
        .replace("EXAMPLE_1998_UHD", label)
        .replace("HDR10 /", "HDR10+ v1 Profile B /")
    )
    assert bdinfo.parse(q)
    assert compare._opus_records(q)
    assert not bdinfo.parse(q + " FEL?")
    assert not bdinfo.parse(
        q.replace(label + " Disc Size:", label + " 2001 Disc Size:")
    )
    assert not bdinfo.parse(q.replace("Title: " + disc, "Title: Another Film"))


@pytest.mark.parametrize(
    "name,disc",
    [
        ("Star Trek II The Wrath of Khan", "Star Trek II The Wrath of Khan"),
        ("Saw II", "Saw II Ultra HD Blu-ray"),
        ("Example", "Marvel Studios Example Ultra HD"),
        ("Sirât", "SirÃ¢t"),
        ("The Example", "Example"),
    ],
)
def test_alternate_disc_spelling(name, disc):
    import bdinfo

    assert bdinfo._bound(name, "1998", [disc, name + " 1998 UHD"])
    assert not bdinfo._bound(name, "1998", [disc, "Another Movie"])
    assert not bdinfo._bound("Example", "1998", ["ÃΩ"])


def test_alternate_names_require_the_entire_pressing():
    import bdinfo

    for (name, year), (title, label, playlist, length) in bdinfo._PAIRED_DISCS.items():
        prefix = f"Disc Title: {title} " if title else ""
        body = f"{prefix}Disc Label: {label} Disc Size: 123 Name: {playlist} Length: {length}"
        assert bdinfo._paired_disc(name, year, body)
        assert not bdinfo._paired_disc(name, year, body + "0")
        assert not bdinfo._paired_disc(
            name, year, body.replace("Disc Label:", "Disc Label: Other ")
        )
        if not title:
            assert not bdinfo._paired_disc(
                name, year, body.replace("Disc Label:", "Disc Title:")
            )
            assert not bdinfo._paired_disc(name, year, "Disc Title: Other " + body)


@pytest.mark.parametrize(
    "first,second",
    [("Disc 1", "DISC_02"), ("Theatrical Cut", "EXTENDED_CUT"), ("DC", "THEATRICAL")],
)
def test_conflicting_pressings(first, second):
    bad = QUOTE.replace("Example Disc Label", f"Example {first} Disc Label").replace(
        "1998_UHD", f"1998_{second}_UHD"
    )
    assert not compare._opus_records(bad)
    assert not compare.validate_ai_candidates([replace(ROW, evidence=bad)], bad)


def test_bdinfo_failed_stream_is_retryable(monkeypatch):
    body = 'event: response.failed\ndata: {"type":"response.failed","response":{"error":{"type":"server_error","code":"service_unavailable"}}}\n\n'
    monkeypatch.setattr(compare.AIClient, "_post_response", lambda self, payload: body)
    with compare.AIClient(compare.AISettings("test")) as client:
        with pytest.raises(compare.AIServiceUnavailableError) as caught:
            client.extract_candidates(ROW.source_url, SOURCE)
    assert ai_scrape._is_retryable_extraction_error(caught.value)


def test_almost_famous_extended_alias():
    import bdinfo

    labels = ["Almost Famous Extended Version", "Almost Famous Bootleg Cut"]
    assert bdinfo._bound("Almost Famous", "2000", labels)
    assert not bdinfo._bound("Almost Famous", "2001", labels)


@pytest.mark.parametrize("separator", [".", " "])
def test_retail_heading_with_audio_and_size(separator):
    import bdinfo

    label = "Example 1998 UHD BluRay 2160p HEVC Atmos TrueHD7.1-MTeam"
    heading = label.replace(" ", separator)
    report = REPORT.replace("EXAMPLE_1998_UHD", label)
    html = f"<h1>[BD]{heading} – 56.5 GB</h1><pre>{report}</pre>"
    assert bdinfo.parse(bdinfo.source_record(html)).enhancement == 18041
    for bad in ("Other", "REMUX", "Hybrid", "1999", "Directors.Cut"):
        assert not bdinfo.source_record(html.replace("Atmos", bad, 1))
        assert not bdinfo.source_record(html.replace(label, label + " " + bad, 1))


def test_reader_requests_and_plot_are_separate_from_disc_corrections():
    import bdinfo

    page = f'<h1>{HEADER}</h1><pre>{REPORT}</pre><div class="imdb-plot">Why?</div><div class="wc-comment-text">Remux please?</div>'
    assert bdinfo.parse(bdinfo.source_record(page))
    assert bdinfo.parse(
        bdinfo.source_record(page.replace("Remux please?", "Please <b>REMUX</b>!"))
    )
    for warning in (
        "Injected  <b>RPU</b>",
        "This upload is a REMUX with injected RPU.",
        "REMUX",
        "Injected DV",
        "HDR10-only",
        "Remux please? This upload is a REMUX.",
    ):
        assert not bdinfo.parse(
            bdinfo.source_record(page.replace("Remux please?", warning))
        )
    assert not bdinfo.parse(
        bdinfo.source_record(page.replace("Remux please?", "Correction: MEL"))
    )


def test_dotted_cut_and_question_require_disc_evidence():
    import bdinfo

    heading = "[BD]Example.1998.Theatrical.Cut.UHD.BluRay"
    report = REPORT.replace(
        "Title: Example", "Title: Example (Theatrical Cut)"
    ).replace("1998_UHD", "1998_THEATRICAL_CUT_UHD")
    assert bdinfo.source_record(heading + "\n" + report)
    assert not bdinfo.source_record(heading + "\n" + REPORT)
    question = REPORT.replace("Title: Example", "Title: Example?")
    assert (
        bdinfo.parse(
            bdinfo.source_record("[BD]Example.1998.UHD.BluRay\n" + question)
        ).title
        == "Example?"
    )


def test_coda_requires_matching_disc_label_and_heading():
    import bdinfo

    title = "The.Godfather.Coda.The.Death.of.Michael.Corleone"
    label = title + ".1990.2160p.Blu-ray.HEVC.TrueHD.5.1-CHDBits"
    disc = "MARIO PUZO'S THE GODFATHER, CODA:\nTHE DEATH OF MICHAEL CORLEONE"
    body = (
        REPORT.replace("Example", disc)
        .replace("EXAMPLE_1998_UHD", label)
        .replace("00002", "00800")
        .replace("79,882", "57380")
        .replace("18,041", "6282")
    )
    html = f"<h1>[BD]{label} – 89.7 GB</h1><pre>{body}</pre>"
    record = bdinfo.source_record(html)
    assert record and disc.replace("\n", " ") in record
    result = bdinfo.parse(record)
    assert result == bdinfo.Report(
        title.replace(".", " "), "1990", "00800.MPLS", 57380, 6282, "23.976"
    )
    for bad in (
        html.replace(title, "The.Godfather.Part.III", 1),
        html.replace(disc, "THE GODFATHER PART III"),
        html.replace("Disc Label: " + label, "Disc Label: The.Godfather.Part.III"),
        html.replace("Disc Label: " + label, ""),
        html.replace("CHDBits", "UnknownGroup"),
        html.replace("CHDBits", "CHDBits.REMUX"),
        html.replace("1990", "1991", 1),
    ):
        assert not bdinfo.source_record(bad)
