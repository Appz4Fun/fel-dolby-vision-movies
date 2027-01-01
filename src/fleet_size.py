"""Size prefilter for independent postings of an already matched disc."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

# A release title can also contain .par2. Prefer the quoted filename.
_RECOVERY = re.compile(r"\.par2(?:\s+yenc\b.*)?$", re.I)


@dataclass(frozen=True)
class PostingSize:
    """Reserve total bytes for transfer. Payload is only a size estimate."""

    total: int
    payload: int

    @classmethod
    def from_files(cls, total: int, files: Iterable[tuple[str, int]]) -> "PostingSize":
        """Use manifest bytes and (subject, segment byte sum) per file."""
        payload = total
        for subject, size in files:
            if size < 0:
                raise ValueError("negative file size")
            quoted = re.findall(r'"([^"]+)"', subject)
            filename = quoted[-1] if quoted else subject.strip()
            if _RECOVERY.search(filename):
                payload -= size
        if payload <= 0:
            raise ValueError("no usable payload")
        return cls(total, payload)

    def matches_disc(self, disc: int) -> bool:
        """Allow for archive and posting overhead against an archived disc."""
        return 96 * disc < 100 * self.payload < 122 * disc

    def matches_peer(self, largest_payload: int) -> bool:
        """Reject short postings relative to the largest surviving candidate."""
        return 5 * self.payload >= 4 * largest_payload
