"""Bind the complete technical report to one film, disc and playlist."""

from dataclasses import dataclass
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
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
    ("queen budapesten", "1986"): (
        "queen budapest",
        "queen budapesten 1986 uhd bluray 2160p hevc atmos truehd7 1",
        "00000.MPLS",
        "1:31:19.083",
    ),
    ("aces go places 4", "1986"): (
        "aces go places iv",
        "aces go places 4 1986 uhd bluray 2160p hevc dts hd ma2 0",
        "00003.MPLS",
        "1:29:01.210",
    ),
    ("aces go places 3", "1984"): (
        "aces go places iii our man from bond street",
        "aces go places 3 1984 uhd bluray 2160p hevc dts hd ma2 0",
        "00003.MPLS",
        "1:35:51.245",
    ),
    ("aces go places 5", "1989"): (
        "aces go places v the terracotta hit",
        "aces go places 5 1989 uhd bluray 2160p hevc dts hd ma2 0",
        "00003.MPLS",
        "1:42:36.525",
    ),
    ("saw the final chapter", "2010"): (
        "saw vii ultra hd blu ray",
        "saw the final chapter 2010 complete uhd bluray",
        "00010.MPLS",
        "1:30:16.953",
    ),
    ("playtime tatis herrliche zeiten", "1967"): (
        "",
        "playtime tatis herrliche zeiten 1967 4k remastered dual complete uhd bluray",
        "00010.MPLS",
        "2:03:34.208",
    ),
    ("oss 117 rio ne repond plus", "2009"): (
        "oss117 rio ne repond plus",
        "oss 117 rio ne repond plus 2009 multi vof 2160p uhd bluray bdmv dv hdr10 dts hd ma 5 1 hevc",
        "00003.MPLS",
        "1:40:36.416",
    ),
    ("oss 117 le caire nid d espions", "2006"): (
        "oss117 le caire nid d espions",
        "oss 117 le caire nid d espions 2006 multi vof 2160p uhd bluray bdmv dv hdr10 dts hd ma 5 1 hevc",
        "00003.MPLS",
        "1:39:15.166",
    ),
    ("hostel part 2", "2007"): (
        "hostel part ii unrated",
        "hostel part 2 2007 uhd bluray 2160p hevc dts hd ma5 1",
        "00002.MPLS",
        "1:34:40.257",
    ),
    ("fall 2 deadpoint", "2026"): (
        "fall 2",
        "fall 2 deadpoint 2026 complete uhd bluray",
        "00000.MPLS",
        "1:37:07.000",
    ),
    ("blue is the warmest color", "2013"): (
        "",
        "blue is the warmest colour 2013 2160p kor uhd blu ray dovi hdr10 hevc dts hd ma 5 1",
        "00002.MPLS",
        "2:59:48.778",
    ),
    ("death line", "1972"): (
        "",
        "death line aka raw meat 1972 2160p usa uhd blu ray dv hdr hevc truehd 7 1 atmos",
        "00000.MPLS",
        "1:27:22.070",
    ),
    ("escape from mogadishu", "2021"): (
        "escape to mogadishu 4k uhd blu ray",
        "escape from mogadishu 2021 complete uhd bluray",
        "00002.MPLS",
        "2:01:09.720",
    ),
    ("good fortune", "2025"): (
        "good fortune ultra hd blu rayt",
        "good fortune 2025 complete uhd bluray",
        "00800.MPLS",
        "1:37:34.848",
    ),
    ("le cercle rouge", "1970"): (
        "",
        "le cercle rouge 1970 complete uhd bluray internal",
        "00010.MPLS",
        "2:20:30.208",
    ),
    ("port of shadows", "1938"): (
        "",
        "port of shadows aka le quai des brumes 1938 2160p uhd blu ray dv hdr hevc dts hd ma 2 0",
        "00010.MPLS",
        "1:30:59.125",
    ),
    ("the expendables", "2010"): (
        "blu ray uhd",
        "expendables 2010 complete uhd bluray",
        "00000.MPLS",
        "1:43:36.168",
    ),
    ("the expendables 3", "2014"): (
        "blu ray uhd",
        "expendables 3 2014 complete uhd bluray",
        "00000.MPLS",
        "2:06:26.537",
    ),
    ("the hunger games", "2012"): (
        "hungergames uhd",
        "the hunger games 2012 2160p ita uhd blu ray hevc hdr10 dovi truehd 7 1",
        "00004.MPLS",
        "2:22:30.667",
    ),
    ("the tall t", "1957"): (
        "the ranown westerns disc one",
        "the tall t 1957 2160p uhd blu ray dovi hdr10 hevc lpcm 1 0",
        "00001.MPLS",
        "1:17:46.453",
    ),
    ("total recall", "1990"): (
        "",
        "total recall die totale erinnerung 1990 multi complete uhd bluray",
        "00010.MPLS",
        "1:53:16.708",
    ),
    ("a shaun the sheep movie farmageddon", "2019"): (
        "a shaun the sheep movie farmageddon",
        "shaun the sheep 2",
        "00000.MPLS",
        "1:26:51.250",
    ),
    ("bud abbott and lou costello meet the invisible man", "1951"): (
        "abbott and costello meet the invisible man",
        "abbott and costello meet the invisible man 1951 2160p complete uhd blu ray dv hdr hevc dts hd ma 2 0",
        "00002.MPLS",
        "1:22:19.225",
    ),
    ("expend4bles", "2023"): (
        "the expendables 4 ultra hd blu ray",
        "expend4bles 2023 complete uhd bluray",
        "00800.MPLS",
        "1:43:34.207",
    ),
    ("first blood", "1982"): (
        "rambo first blood ultra hd blu ray",
        "first blood 1982 2160p usa uhd blu ray dv hdr hevc truehd 7 1 atmos",
        "00800.MPLS",
        "1:33:09.375",
    ),
    ("gamera 2 attack of legion", "1996"): (
        "gamera advent of legion 4k ultra hd",
        "gamera 2 assault of legion 1996 2160p jpn uhd blu ray dovi hdr10 hevc truehd 7 1",
        "00800.MPLS",
        "1:39:31.882",
    ),
    ("gamera guardian of the universe", "1995"): (
        "gamera the guardian of the universe 4k ultra hd",
        "gamera 1 the guardian of the universe 1995 2160p jpn uhd blu ray dovi hdr10 hevc truehd 7 1",
        "00800.MPLS",
        "1:35:20.464",
    ),
    ("guillermo del toro s pinocchio", "2022"): (
        "pinocchio",
        "guillermo del toro s pinocchio 2022 2160p criterion collection uhd blu ray hevc truehd atmos 7 1",
        "00003.MPLS",
        "1:57:45.516",
    ),
    ("gunfight at the o k corral", "1957"): (
        "gunfight at teh o k corral",
        "gunfight at the o k corral 1957 2160p usa uhd blu ray dv hdr hevc dts hd ma 5 1",
        "00002.MPLS",
        "2:02:39.185",
    ),
    ("hitman s wife s bodyguard", "2021"): (
        "hitman s wife s bodyguard ultra hd blu ray",
        "the hitman s wife s bodyguard 2021 uhd bluray 2160p hevc atmos truehd7 1",
        "00800.MPLS",
        "1:39:42.017",
    ),
    ("john wick chapter 3 parabellum", "2019"): (
        "john wick 3 parabellum ultra hd blu ray",
        "john wick chapter 3 parabellum 2019 uhd bluray 2160p hevc truehd atmos 7 1",
        "00800.MPLS",
        "2:10:46.296",
    ),
    ("jurassic world fallen kingdom", "2018"): (
        "jurassic world fallen kingdom",
        "jwfk upk75",
        "00800.MPLS",
        "2:08:17.690",
    ),
    ("mission impossible dead reckoning", "2023"): (
        "mission impossible dead reckoning part one",
        "mission impossible dead reckoning part one 2023 complete uhd bluray",
        "00040.MPLS",
        "2:43:25.795",
    ),
    ("mission impossible rogue nation", "2015"): (
        "mission impossible rogue nation",
        "mission impossible 5",
        "00800.MPLS",
        "2:11:33.844",
    ),
    ("mousehunt", "1997"): (
        "mouse hunt",
        "mousehunt 1997 complete uhd bluray",
        "00002.MPLS",
        "1:37:40.354",
    ),
    ("mr monk s last case a monk movie", "2023"): (
        "mr monks letzter fall",
        "mr monks last case a monk movie 2023 complete uhd bluray",
        "00002.MPLS",
        "1:37:20.251",
    ),
    ("mulholland drive", "2001"): (
        "mulholland dr",
        "mulholland dr 2001 2160p uhd blu ray hevc dts hd ma 5 1",
        "00001.MPLS",
        "2:27:20.289",
    ),
    ("notre dame on fire", "2022"): (
        "blu ray uhd",
        "notre dame brule 2022 french complete uhd bluray",
        "00000.MPLS",
        "1:49:33.958",
    ),
    ("raiders of the lost ark", "1981"): (
        "indiana jones and the raiders of the lost ark",
        "raiders of the lost ark 1981 2160p uhd blu ray hevc truehd 7 1",
        "00801.MPLS",
        "1:55:18.077",
    ),
    ("ride on", "2023"): (
        "ride on die zweite chance",
        "ride on 2023 2160p ger uhd blu ray dovi hdr10 hevc dts hd ma 5 1",
        "00000.MPLS",
        "2:05:37.666",
    ),
    ("scott pilgrim vs the world", "2010"): (
        "scott pilgrim vs the world",
        "scottpilgrim upk75",
        "00800.MPLS",
        "1:52:15.103",
    ),
    ("somewhere in time", "1980"): (
        "somewhere in time",
        "somwhere in time 1980 uhd bluray 2160p hevc dts hd ma2 0",
        "00002.MPLS",
        "1:43:26.575",
    ),
    ("south park bigger longer and uncut", "1999"): (
        "south park bigger longer uncut",
        "south park bigger long uncut 1999 2160p usa uhd blu ray dv hdr hevc truehd 5 1",
        "00100.MPLS",
        "1:21:13.243",
    ),
    ("star trek the motion picture", "1979"): (
        "star trek i the motion picture",
        "star trek the motion picture 1979 2160p eur uhd blu ray hevc truehd 7 1",
        "00800.MPLS",
        "2:12:00.162",
    ),
    ("sunset boulevard", "1950"): (
        "sunset boulevard",
        "sunset blvd 1950 complete uhd bluray",
        "00100.MPLS",
        "1:50:18.737",
    ),
    ("tales from the darkside the movie", "1990"): (
        "geschichten aus der schattenwelt",
        "tales from the darkside the movie 1990 2160p ger uhd blu ray hevc dts hd ma 5 1",
        "00004.MPLS",
        "1:33:24.223",
    ),
    ("the count of monte cristo", "2024"): (
        "blu ray uhd",
        "le comte de monte cristo 2024 2160p uhd blu ray dovi hdr10 hevc truehd 7 1 atmos",
        "00000.MPLS",
        "2:57:48.166",
    ),
    ("the double life of veronique", "1991"): (
        "la double vie de veronique",
        "the double life of veronique 1991 2160p fra uhd blu ray hevc dts hd ma 5 1",
        "00000.MPLS",
        "1:36:50.500",
    ),
    ("the fantastic 4 first steps", "2025"): (
        "marvel studios the fantastic four first steps ultra hd",
        "the fantastic four first steps 2025 2160p usa uhd blu ray dv hdr hevc truehd 7 1 atmos",
        "00004.MPLS",
        "1:54:42.125",
    ),
    ("the naked gun from the files of police squad", "1988"): (
        "the naked gun remastered",
        "the naked gun from the files of police squad 1988 complete uhd bluray",
        "00100.MPLS",
        "1:25:00.887",
    ),
    ("the twilight saga breaking dawn part 1", "2011"): (
        "twilight breaking dawn part 1 ultra hd",
        "the twilight saga breaking dawn part 1 2011 complete uhd bluray",
        "00001.MPLS",
        "1:57:05.852",
    ),
    ("the twilight saga breaking dawn part 2", "2012"): (
        "twilight breaking dawn part 2 ultra hd",
        "the twilight saga breaking dawn part 2 2012 complete uhd bluray",
        "00001.MPLS",
        "1:55:11.070",
    ),
    ("the twilight saga eclipse", "2010"): (
        "twilight eclipse ultra hd",
        "the twilight saga eclipse 2010 complete uhd bluray",
        "00001.MPLS",
        "2:03:55.302",
    ),
    ("the twilight saga new moon", "2009"): (
        "twilight new moon ultra hd",
        "the twilight saga new moon 2009 complete uhd bluray",
        "00001.MPLS",
        "2:10:36.453",
    ),
    ("three days of the condor", "1975"): (
        "3 days of the condor",
        "3 days of the condor 1975 2160p blu ray dv hdr hevc dts hd ma 5 1",
        "00002.MPLS",
        "1:57:13.818",
    ),
    ("valerian and the city of a thousand planets", "2017"): (
        "valerian and the city of a thousand planets ultra hd blu ray",
        "valerian",
        "00802.MPLS",
        "2:17:04.466",
    ),
    ("violet evergarden the movie", "2020"): (
        "violet evergarden",
        "violet evergarden the movie 2020 2160p usa uhd blu ray dovi hdr10 hevc truehd atmos 7 1",
        "00800.MPLS",
        "2:20:11.444",
    ),
    ("wicked part i", "2024"): (
        "wicked part 1",
        "wicked 2024 uhd bluray 2160p hevc atmos truehd7 1",
        "00040.MPLS",
        "2:40:10.600",
    ),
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
    # A label-only fingerprint must never match a disc title or a conflicting pair.
    if len(labels) == 1 and body.lstrip().lower().startswith("disc label: "):
        labels.insert(0, "")
    playlist = _PLAYLIST.search(body)
    lengths = re.findall(r"\bLength: *(\S+)", body, re.I)
    return bool(
        expected
        and len(labels) == 2
        and playlist
        and len(lengths) == 1
        and (
            _words(labels[0]),
            _words(re.sub(_GROUP + "$", "", labels[1], flags=re.I)),
            playlist[1].upper(),
            lengths[0],
        )
        == expected
    )


def _disc_words(text: str) -> str:
    if "Ã" in text or "â€" in text:
        try:
            text = text.encode("cp1252").decode("utf8")
        except UnicodeError:
            pass
    text = re.sub(r"(?<=\w)['’](?=s\b)", "", text, flags=re.I)
    return _words(text.replace("&", " and ").replace("™", ""))


_GROUP = r"-(?:MTeam|B0MBARDiERS|4KDVS|SURCODE|TMT|BLoz|MONUMENT|HYPERION|PDFL|12GaugeShotgun|MAMA|BlocHEAD|SharpHD|ARiN|RCDiVX|Badboy|FULLBRUTALiTY|Tux|Wh0uR|CHDBits)"


def _bound(title: str, year: str, labels: list[str]) -> bool:
    name = _disc_words(title)
    if not name:
        return False
    # Match the complete suffix. Free text or a second film/year in
    # either field must veto even when the other field is a perfect match.
    qualifier = (
        rf"(?:{year}|disc|uhd|ultra hd|4k|blu(?: ray)?|bluray|remastered|directors cut|director s cut|extended(?: version)?"
        r"|special edition|criterion(?: collection)?|complete|multi|2in1|2160p|hevc|dv|hdr10|hdr|dovi"
        r"|theatrical(?: cut| version| vers)?|unrated(?: version)?|uncut|bootleg cut|original"
        r"|reconstructed (?:cut|version)|(?:ultimate )?collectors edition|anniversary edition"
        r"|producers cut|the naughty cut|scream factory|v2|dc|unrated cut|french|35th anniversary edition|proper|rerip|dual|multi2|50th anniversary|disc ?(?:one|1|01|02)|hdr10hevc|hdr10p|kl|sf|ra"
        r"|ger|eur|chn|kor|hkg|can|cee|nor|cz|usa|gbr|ita|aus|jpn|fra|upk1"
        r"|(?:truehd|dd|dts hd ?ma|dts hd|dts x|lpcm|atmos)(?: ?(?:1 0|2 0|4 0|5 1|7 1))?)"
    )
    exact = False
    discs: set[str] = set()
    cuts: set[str] = set()
    for raw in labels:
        label = _disc_words(re.sub(_GROUP + "$", "", raw, flags=re.I))
        # A studio prefix or omitted article needs a second, full identifier.
        shortened = False
        if not label.startswith(name + " ") and label != name:
            label = re.sub(
                r" (ii|iii)(?= (?:the|4k|uhd|ultra hd)\b)",
                lambda m: " " + str(len(m[1])),
                label,
            )
            if (
                name.startswith("the ")
                and label == name[4:] + " the"
                and raw.casefold().endswith(", the")
            ):
                label = name
                shortened = True
            elif name.startswith("the ") and label.startswith(name[4:] + " the "):
                label = name + label[len(name) :]
            elif name.startswith("the ") and (
                label == name[4:] or label.startswith(name[4:] + " ")
            ):
                label = "the " + label
                shortened = True
            elif (name, year) == (
                "the godfather coda the death of michael corleone",
                "1990",
            ) and label == "mario puzos " + name:
                label = name
                shortened = True
            elif label.startswith(("marvel studios ", "dr seuss ", "john carpenters ")):
                label = label.split(" ", 2)[2]
                shortened = True
        if label == "blu ray uhd":
            continue
        # A pressing label can join adjacent title words only if another
        # field preserves the full title with its original word boundaries.
        remaining = name.split()
        joined = shortened
        while remaining:
            token, _, label = label.partition(" ")
            if not token:
                return False
            joined |= token != remaining[0]
            while token:
                if not remaining or not token.startswith(remaining[0]):
                    return False
                token = token[len(remaining.pop(0)) :]
        if label == "feature" and len(labels) == 2:
            # "Film Feature" needs an independent, complete disc label.
            joined = True
            label = ""
        if label and not re.fullmatch(rf"{qualifier}(?: {qualifier})*", label):
            return False
        # Compare only suffixes so numbers and cut names in a film title
        # cannot be mistaken for pressing metadata.
        discs.update(
            "1" if n == "one" else str(int(n))
            for n in re.findall(r"\bdisc ?(one|0?[12])\b", label)
        )
        label = label.replace("director s cut", "directors cut").replace(
            "dc", "directors cut"
        )
        label = label.replace("unrated directors cut", "directors cut")
        if (name, year) == ("almost famous", "2000"):
            label = label.replace("bootleg cut", "extended")
        cuts.update(
            re.findall(
                r"\b(?:theatrical|extended|directors cut|unrated|producers cut|reconstructed|bootleg cut|the naughty cut)\b",
                label,
            )
        )
        if len(discs) > 1 or len(cuts) > 1:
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
    # Ignore punctuation only on a repeated film name, never on a stream.
    checked = record
    if title.endswith("?") and re.match(
        r"^Disc Title: " + re.escape(title) + " ", body, re.I
    ):
        checked = title[:-1] + " " + body.replace("?", "", 1)
    if (
        not _DISC.match(body)
        or len(re.findall(r"Disc Size:", body, re.I)) != 1
        or len(re.findall(r"Disc Title:", body, re.I)) > 1
        or len(re.findall(r"Disc Label:", body, re.I)) > 1
        or not (
            _bound(title, year, _DISC.findall(body)) or _paired_disc(title, year, body)
        )
        or _DENIAL.search(checked)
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
        or not re.search(r"/ HDR10(?:\+(?: v1 Profile B)?)? /", streams[1], re.I)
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
        for node in page.select("head, nav, script, style, .imdb-plot"):
            node.decompose()
        # Reader requests for other formats are not part of the post.
        # Only exempt standalone requests. A longer message may disclose
        # an excluded release even when it also requests another format.
        for comment in page.select(".wc-comment-text"):
            message = " ".join(comment.get_text(" ", strip=True).split())
            request = re.fullmatch(
                r"(?:please remux|remux please) *[?.!]*", message, re.I
            )
            if request or not (
                EXCLUDED.search(message)
                or re.search(
                    r"\b(?:FEL|MEL|BDInfo|correction|hybrid|disputed|EL|layer)\b",
                    message,
                    re.I,
                )
            ):
                comment.decompose()
        context = " ".join(page.get_text(" ", strip=True).split())
    text = text.strip()
    # Some single-disc pages put the release name and film year in a dotted h1.
    dotted = re.match(r"^\[BD\](.+?)[. ]((?:19|20)\d{2})[. ][^\n]+\n", text, re.I)
    if dotted:
        # Only format tags can be separated from the identity safely.
        # Retain the complete heading for every downstream reviewer.
        suffix = text[dotted.end(2) : dotted.end()].rstrip()
        if not re.fullmatch(
            r"(?:[. ](?:theatrical[. ]cut|complete|uhd|blu-?ray|2160p|4k|hevc|hdr10[+p]?|hdr|dv|dovi|bd66|bd100"
            r"|multi|vof|bdmv|remastered|dual|usa|fra|gbr|eur|aus|kor|chn|atmos|(?:truehd[.]atmos|truehd|dts[.-]hd[. ]ma|dd|lpcm)(?:[. ]?[1257]\.[01])?))+"
            rf"(?:{_GROUP})?(?: [–-] [0-9]+(?:\.[0-9]+)? GB)?",
            suffix,
            re.I,
        ):
            return None
        context = (dotted[0].strip() + " " + context).strip()
        name = dotted[1].replace(".", " ").strip()
        body = text[dotted.end() :]
        if re.search(r"theatrical[. ]cut", suffix, re.I):
            labels = _DISC.findall(" ".join(body.split()))
            if len(labels) != 2 or not all(
                "theatrical cut" in _words(label) for label in labels
            ):
                return None
        if re.match(
            r"Disc Title:\s*" + re.escape(name) + r"\?\s+Disc Label:", body, re.I
        ):
            name += "?"
            context = context.replace(name, name[:-1])
        text = f"{name} ({dotted[2]})\n{body}"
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


def report_digest(record: str) -> str:
    """Bind the title, disc label and entire normalized table, excluding page chrome."""
    return sha256(record.partition(" | Source context: ")[0].encode()).hexdigest()


@cache
def verified_reports() -> dict[str, str]:
    """Only repository-reviewed disc samples can override the bitrate heuristic."""
    path = Path(__file__).resolve().parents[1] / "data/disc_evidence.json"
    return {
        item["bitstream"]["report_sha256"]: item["url"]
        for item in json.loads(path.read_text()).values()
        if item.get("report")
        and item.get("disc")
        and item.get("bitstream", {}).get("classification") == "P7 FEL"
    }


def verified_fel(record: str, url: str | None = None) -> bool:
    source = verified_reports().get(report_digest(record))
    return bool(source and (url is None or url == source))
