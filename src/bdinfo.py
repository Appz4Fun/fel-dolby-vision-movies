"""Bind the complete technical report to one film, disc and playlist."""

from dataclasses import dataclass
import re
import unicodedata

from bs4 import BeautifulSoup

RULES = (
    "For BDInfo, a single physical UHD playlist with 2160p HDR10 HEVC and "
    "a separate 1080p Dolby Vision HEVC stream at the same frame rate is "
    "dual-layer Profile 7. Use ONLY that 1080p stream's kbps for the EL. "
    "Under this catalog's rule, above 2100 kbps supports FEL without literal "
    "P7 or FEL words. Reject <= 2100 kbps, missing rates, MEL, hybrids, REMUX, "
    "contradictions, unrelated titles or mixed playlists. A star indicates a "
    "hidden stream, not a different disc. BT.2020 is a color space. "
)
EXCLUDED = re.compile(
    r"(?<![a-z0-9])(?:hybrid|remux|hdr10[\W_]*only|injected (?:dolby vision|dv|rpu))(?![a-z0-9])",
    re.I,
)
_DENIAL = re.compile(
    r"\b(?:MEL|not FEL|no FEL|disputed|correction|FEL denied)\b|\?", re.I
)
_HEADER = re.compile(r"([^|\n]{1,180}?)\s+\(((?:19|20)\d{2})\)\s*(?:\||\n)\s*", re.I)
_DISC = re.compile(r"Disc (?:Title|Label):\s*(.+?)(?= Disc (?:Label|Size):)", re.I)
_PLAYLIST = re.compile(r"\b(?:Name|Playlist):\s*(\d{5}\.MPLS)\b", re.I)
_STREAM = re.compile(
    r"^MPEG-H HEVC Video (?:/ )?([1-9]\d{0,2},\d{3}|[1-9]\d{0,5}) kbps "
    r"(?:\([\d.]+%\) )?(?:/ )?(2160p|1080p) / (\d+(?:\.\d+)?) fps / ",
    re.I,
)


@dataclass(frozen=True)
class Report:
    title: str
    year: str
    playlist: str
    base: int
    enhancement: int
    fps: str

    def summary(self) -> str:
        return (
            f"{self.title} ({self.year}) | BDInfo {self.playlist} | "
            f"2160p HEVC HDR10 {self.base} kbps / {self.fps} fps | "
            f"1080p HEVC Dolby Vision EL {self.enhancement} kbps / {self.fps} fps"
        )


def _words(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.casefold())
    words = " ".join(
        re.findall(
            r"[^\W_]+", "".join(c for c in folded if not unicodedata.combining(c))
        )
    )

    # Align terminal sequel numbers without interpreting ordinary title words.
    return re.sub(
        r" (ii|iii)(?=$| (?:19|20)\d{2}\b)", lambda m: " " + str(len(m[1])), words
    )


# Alternate names are pressing-specific. Match both fields, playlist and
# runtime together. In particular the Slumber Party double feature has
# two films on one disc and Kill Bill's label identifies only disc one.
_PAIRED_DISCS = {
    ("corrective measures", "2022"): (
        "maximum security",
        "corrective measures 2022 complete uhd bluray",
        "00001.MPLS",
        "1:46:50.153",
    ),
    ("didi auf vollen touren", "1986"): (
        "didi auf vollen touren",
        "didi drives me crazy 1986 multi complete uhd bluray",
        "00050.MPLS",
        "1:31:54.416",
    ),
    ("didi der doppelganger", "1984"): (
        "didi der doppelganger",
        "non stop trouble with my double 1984 multi complete uhd bluray",
        "00050.MPLS",
        "1:37:42.375",
    ),
    ("didi und die rache der enterbten", "1985"): (
        "didi und die rache der enterbten",
        "nonstop trouble with the family 1985 multi complete uhd bluray",
        "00050.MPLS",
        "1:31:35.708",
    ),
    ("full circle", "1977"): (
        "the haunting of julia",
        "full circle 1977 complete uhd bluray",
        "00002.MPLS",
        "1:37:06.750",
    ),
    ("kill bill the whole bloody affair", "2011"): (
        "kill bill the whole bloody affair disc 1 ultra hd blu",
        "the whole bloody affair uhd d1",
        "00001.MPLS",
        "1:52:43.840",
    ),
    ("the slumber party massacre", "1982"): (
        "the slumber party massacre slumber party massacre 2",
        "the slumber party massacre 1982 readnfo complete uhd bluray",
        "00002.MPLS",
        "1:16:11.250",
    ),
}


def _paired_disc(title: str, year: str, body: str) -> bool:
    expected = _PAIRED_DISCS.get((_words(title), year))
    labels = _DISC.findall(body)
    playlist = _PLAYLIST.search(body)
    lengths = re.findall(r"\bLength: *(\S+)", body, re.I)
    return bool(
        expected
        and len(labels) == 2
        and playlist
        and len(lengths) == 1
        and (_words(labels[0]), _words(labels[1]), playlist[1].upper(), lengths[0])
        == expected
    )


def _bound(title: str, year: str, labels: list[str]) -> bool:
    name = _words(title)
    if not name:
        return False
    # Match the complete suffix. Free text or a second film/year in
    # either field must veto even when the other field is a perfect match.
    qualifier = (
        rf"(?:{year}|disc|uhd|ultra hd|4k|blu(?: ray)?|bluray|remastered|director s cut|extended"
        r"|special edition|criterion collection|complete|multi|2in1|2160p|hevc|dv|hdr10|hdr|dovi"
        r"|usa|gbr|ita|aus|jpn|fra|upk1"
        r"|(?:truehd|dts hd ma|lpcm|atmos)(?: ?(?:1 0|2 0|5 1|7 1))?)"
    )
    exact = False
    for raw in labels:
        label = _words(raw)
        if label == "blu ray uhd":
            continue
        # A pressing label can join adjacent title words only if another
        # field preserves the full title with its original word boundaries.
        remaining = name.split()
        joined = False
        while remaining:
            token, _, label = label.partition(" ")
            if not token:
                return False
            joined |= token != remaining[0]
            while token:
                if not remaining or not token.startswith(remaining[0]):
                    return False
                token = token[len(remaining.pop(0)) :]
        if label and not re.fullmatch(rf"{qualifier}(?: {qualifier})*", label):
            return False
        exact |= not joined
    return exact


def parse(record: str) -> Report | None:
    """A bitrate is meaningful only inside the correct stream description."""
    header = _HEADER.match(record)
    if not header or len(record) > 20000 or EXCLUDED.search(record):
        return None
    title, year = header.groups()
    body = record[header.end() :]
    if (
        not _DISC.match(body)
        or len(re.findall(r"Disc Size:", body, re.I)) != 1
        or len(re.findall(r"Disc Title:", body, re.I)) > 1
        or len(re.findall(r"Disc Label:", body, re.I)) > 1
        or not (
            _bound(title, year, _DISC.findall(body)) or _paired_disc(title, year, body)
        )
        or _DENIAL.search(record)
        or len(re.findall(r"\.MPLS\b", body, re.I)) != 1
    ):
        return None
    playlist = _PLAYLIST.search(body)
    if not playlist or not re.search(r"\bLength: *\d+:\d\d:\d\d", body, re.I):
        return None
    section = re.search(r"\bVIDEO: (.+?)\bAUDIO:", body[playlist.end() :], re.I)
    if not section:
        return None
    video = section[1]
    streams = re.split(r"(?=MPEG-H HEVC Video )", video, flags=re.I)
    if len(streams) != 3 or len(re.findall("HEVC Video", body, re.I)) != 2:
        return None
    base, el = (_STREAM.match(stream) for stream in streams[1:])
    if (
        not base
        or not el
        or base[2] != "2160p"
        or el[2] != "1080p"
        or base[3] != el[3]
        or not re.search(r"/ HDR10\+? /", streams[1], re.I)
        or not re.search(r"/ Dolby Vision(?: FEL)? /", streams[2], re.I)
    ):
        return None
    return Report(
        title,
        year,
        playlist[1],
        int(base[1].replace(",", "")),
        int(el[1].replace(",", "")),
        el[3],
    )


def source_record(text: str) -> str | None:
    """Read a single report. Never stitch HTML cells, posts or separate pre blocks."""
    if not re.search(r"Disc (?:Title|Label):", text, re.I):
        return None
    context = ""
    if re.search(r"<[a-z]", text, re.I):
        page = BeautifulSoup(text, "html.parser")
        blocks = page.find_all("pre")
        if len(blocks) != 1:
            return None
        text = blocks[0].extract().get_text(" ", strip=True)
        headings = page.find_all("h1")
        if len(headings) > 1:
            return None
        if headings:
            heading = headings[0].get_text(" ", strip=True)
            if EXCLUDED.search(heading) or _DENIAL.search(heading):
                return None
            if header := _HEADER.match(text):
                # The report cannot establish any extra edition claims in
                # the page heading. Keep matching headings in source context.
                if _words(heading) != _words(f"{header[1]} ({header[2]})"):
                    return None
            else:
                headings[0].extract()
                text = heading + "\n" + text
        # Keep surrounding disclosures, but never let them supply missing
        # report fields. Navigation and script text are not release evidence.
        for node in page.select("head, nav, script, style"):
            node.decompose()
        context = " ".join(page.get_text(" ", strip=True).split())
    text = text.strip()
    # Some single-disc pages put the release name and film year in a dotted h1.
    dotted = re.match(r"^\[BD\](.+?)\.((?:19|20)\d{2})\.[^\n]+\n", text, re.I)
    if dotted:
        # Only format tags can be separated from the identity safely.
        # Retain the complete heading for every downstream reviewer.
        suffix = text[dotted.end(2) : dotted.end()].strip()
        if not re.fullmatch(
            r"(?:\.(?:complete|uhd|blu-?ray|2160p|4k|hevc|hdr10|dv|bd66|bd100))+",
            suffix,
            re.I,
        ):
            return None
        context = (dotted[0].strip() + " " + context).strip()
        text = (
            dotted[1].replace(".", " ")
            + " ("
            + dotted[2]
            + ")\n"
            + text[dotted.end() :]
        )
    header = _HEADER.match(text)
    if not header:
        return None
    body = " ".join(text[header.end() :].split())
    record = f"{header[1]} ({header[2]}) | {body}"
    if context:
        if not parse(record):
            return None
        record += " | Source context: " + context
    return record
