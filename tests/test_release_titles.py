import pytest

from release_titles import AmbiguousTitle, check_one_movie, release_kind, same_movie


@pytest.mark.parametrize(
    ("title", "release", "same"),
    [
        ("Home 2015", "Home.2015.2160p.BluRay", True),
        ("Home 2015", "Daddys.Home.2015.2160p.BluRay", False),
        ("Home 2015", "Home.2009.2160p.BluRay", False),
        ("It", "It.Follows.2014.2160p.BluRay", False),
        ("It", "It.2017.2160p.BluRay", True),
        ("1917", "1917.2019.2160p.BluRay", True),
        ("Blade Runner 2049", "Blade.Runner.2049.2017.2160p.BluRay", True),
        ("Blade Runner 2049 2017", "Blade.Runner.2049.2017.2160p.BluRay", True),
        ("Home.2015.2160p.UHD.BluRay-GRP", "Home.2015.REPACK.2160p.BluRay", True),
        ("Home", "Home.2160p.BluRay", False),
        ("Schindler's List", "Schindlers.List.1993.2160p.BluRay", True),
        ("Schindler’s List", "Schindler.s.List.1993.2160p.BluRay", True),
        ("Amélie", "Amelie.2001.2160p.BluRay", True),
        ("Smørrebrød 2020", "Smorrebrod.2020.2160p.BluRay", True),
        ("Fast & Furious", "Fast.and.Furious.2009.2160p.BluRay", True),
    ],
)
def test_same_movie_compares_the_whole_title(title, release, same):
    assert same_movie(title, release) is same


def test_a_title_without_a_year_must_not_match_remakes():
    remakes = ["Home.2015.2160p.BluRay", "Home.2009.1080p.WEB"]

    with pytest.raises(AmbiguousTitle, match="Home: add a year, one of 2009, 2015"):
        check_one_movie("Home", remakes)
    check_one_movie("Home 2015", remakes[:1])


def test_a_number_at_the_end_of_a_title_is_not_a_second_movie():
    releases = ["Wonder.Woman.1984.2020.2160p.BluRay", "Wonder.Woman.1984.2160p.BluRay"]

    check_one_movie("Wonder Woman 1984", releases)
    assert all(same_movie("Wonder Woman 1984", release) for release in releases)


@pytest.mark.parametrize(
    ("release", "kind"),
    [
        ("Home.2015.2160p.UHD.BluRay.HEVC.TrueHD-A", "bdmv"),
        ("Home.2015.COMPLETE.UHD.BLURAY-A", "bdmv"),
        ("Home.2015.2160p.UHD.Blu-ray-A", "bdmv"),
        ("Home.2015.2160p.BDMV-A", "bdmv"),
        ("Home.2015.2160p.UHD.BluRay.REMUX-B", "remux"),
        ("Home.2015.2160p.BluRay.REMUX.DV.H.265-B", "remux"),
        ("Home.2015.1080p.BluRay-A", ""),
        ("Home.2015.1080p.UHD.BluRay.HDR.HEVC-A", ""),
        ("Home.2015.2160p.WEB-DL-A", ""),
        ("Home.2015.2160p.UHD.BluRay.x265-A", ""),
        ("Home.2015.2160p.BluRay.H.265.10bit-A", ""),
        ("Home.2015.2160p.UHD.BluRay.AV1-A", ""),
        ("Home.2015.2160p.HEVC-A", ""),
        ("Madame.Web.2024.2160p.UHD.BluRay-A", "bdmv"),
        ("Madame.Web.2024.2160p.WEB.H265-A", ""),
        ("Home.2015.UHD.BD66-A", "bdmv"),
        ("Home.2015.2160p.UHD.BDRemux-B", "remux"),
        ("Home.2015.2160p.UHD.BluRay.x.265-A", ""),
        ("Home.2015.2160p.UHD.BluRay.Rip.HEVC-A", ""),
        ("Home.2015.2160p.UHDRip.BluRay-A", ""),
    ],
)
def test_release_kind(release, kind):
    assert release_kind(release) == kind
