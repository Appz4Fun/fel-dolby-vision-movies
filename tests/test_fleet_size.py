import pytest

from fleet_size import PostingSize


def test_extra_recovery_files_do_not_disqualify_a_repost():
    mb = 10**6
    disc = 85000 * mb
    copies = [
        PostingSize.from_files(85300 * mb, []),
        PostingSize.from_files(87300 * mb, []),
        PostingSize.from_files(
            103950 * mb,
            [
                ('[1/2] "disc.PAR2" yEnc (1/1)', 70 * mb),
                ("disc.vol000+001.par2", 18000 * mb),
            ],
        ),
    ]
    assert copies[-1].total > disc * 1.22
    assert copies[-1].payload == 85880 * mb
    assert all(c.matches_disc(disc) for c in copies)
    largest = max(c.payload for c in copies)
    assert all(c.matches_peer(largest) for c in copies)
    assert max(c.total for c in copies) == 103950 * mb


def test_ignore_mentions_and_keep_boundaries():
    size = PostingSize.from_files(
        100,
        [
            ('"disc.par2.rar" yEnc', 10),
            ('disc.par2 "video.iso" yEnc', 10),
            ("disc.par2 yEnc 20 (1/1)", 20),
        ],
    )
    assert size.payload == 80
    assert size.matches_peer(100)
    assert not size.matches_peer(101)
    for n in (96, 122):
        assert not PostingSize.from_files(n, []).matches_disc(100)


@pytest.mark.parametrize("amount", [-1, 100, 101])
def test_invalid_or_recovery_only(amount):
    with pytest.raises(ValueError):
        PostingSize.from_files(100, [("only.par2", amount)])
