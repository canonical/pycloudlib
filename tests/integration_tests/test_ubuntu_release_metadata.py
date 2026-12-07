"""Integration tests validating Ubuntu release metadata in pycloudlib.util."""

from __future__ import annotations

import csv
import datetime
import io
import urllib.request
from pathlib import Path
from typing import NamedTuple

import pytest

from pycloudlib.util import (
    ESM_LTS_RELEASES,
    LTS_RELEASES,
    STANDARD_SUPPORT_LTS_RELEASES,
    STANDARD_SUPPORT_RELEASES,
    UBUNTU_RELEASE_VERSION_MAP,
)

DISTRO_INFO_CSV = Path("/usr/share/distro-info/ubuntu.csv")
DISTRO_INFO_URL = "https://git.launchpad.net/ubuntu/+source/distro-info-data/plain/ubuntu.csv"


class ActiveReleases(NamedTuple):
    """Ubuntu releases as of today, oldest first."""

    # Released and supported series mapped to "XX.YY"
    active_versions: dict[str, str]
    # Supported LTS series
    active_lts: list[str]
    # Every known series mapped to "XX.YY"
    all_versions: dict[str, str]
    # Released series whose standard support has not ended
    standard_support: list[str]
    # Standard-support series that are LTS
    standard_support_lts: list[str]
    # Supported LTS series whose standard support has ended (Pro/ESM only)
    esm_lts: list[str]


def _load_ubuntu_csv() -> list[dict[str, str]]:
    """Load Ubuntu release support matrix from upstream or local distro-info CSV."""
    try:
        with urllib.request.urlopen(DISTRO_INFO_URL, timeout=10) as resp:
            return list(csv.DictReader(io.StringIO(resp.read().decode("utf-8"))))
    except OSError:
        if DISTRO_INFO_CSV.exists():
            with DISTRO_INFO_CSV.open(encoding="utf-8") as fh:
                return list(csv.DictReader(fh))
    pytest.skip("Unable to load Ubuntu distro-info support matrix")


@pytest.fixture(scope="module", name="active_releases")
def active_releases_fixture() -> ActiveReleases:
    """Return active releases as of today, read from the CSV once per module."""
    today = datetime.date.today().isoformat()
    active_map: dict[str, str] = {}
    active_lts: list[str] = []
    all_map: dict[str, str] = {}
    standard_support: list[str] = []
    standard_support_lts: list[str] = []
    esm_lts: list[str] = []

    for row in _load_ubuntu_csv():
        series = row["series"]
        version = row["version"].split()[0]
        all_map[series] = version

        release_date = row.get("release") or ""
        eol = row.get("eol-server") or row.get("eol") or ""
        eol_esm = row.get("eol-esm") or ""
        is_released = bool(release_date and release_date <= today)
        is_active = bool((eol and eol > today) or (eol_esm and eol_esm > today))
        in_standard_support = bool(is_released and row.get("eol", "") > today)

        if in_standard_support:
            standard_support.append(series)
        if is_released and is_active:
            active_map[series] = version
            if "LTS" in row["version"]:
                active_lts.append(series)
                if in_standard_support:
                    standard_support_lts.append(series)
                else:
                    esm_lts.append(series)

    return ActiveReleases(
        active_map,
        active_lts,
        all_map,
        standard_support,
        standard_support_lts,
        esm_lts,
    )


@pytest.mark.ci
@pytest.mark.main_check
def test_ubuntu_release_version_map_up_to_date(active_releases: ActiveReleases):
    """Verify UBUNTU_RELEASE_VERSION_MAP covers all active Ubuntu releases accurately."""
    missing = {
        k: v
        for k, v in active_releases.active_versions.items()
        if UBUNTU_RELEASE_VERSION_MAP.get(k) != v
    }
    assert (
        not missing
    ), f"UBUNTU_RELEASE_VERSION_MAP missing or mismatched active releases: {missing}"

    all_versions = active_releases.all_versions
    mismatched = {
        k: (v, all_versions.get(k))
        for k, v in UBUNTU_RELEASE_VERSION_MAP.items()
        if all_versions.get(k) != v
    }
    assert not mismatched, f"UBUNTU_RELEASE_VERSION_MAP has invalid versions: {mismatched}"


@pytest.mark.ci
@pytest.mark.main_check
def test_lts_releases_active_support(active_releases: ActiveReleases):
    """Verify LTS_RELEASES matches the currently active Ubuntu LTS releases."""
    assert LTS_RELEASES == active_releases.active_lts


@pytest.mark.ci
@pytest.mark.main_check
def test_standard_support_releases(active_releases: ActiveReleases):
    """Verify STANDARD_SUPPORT_RELEASES matches releases receiving standard updates."""
    assert STANDARD_SUPPORT_RELEASES == active_releases.standard_support


@pytest.mark.ci
@pytest.mark.main_check
def test_lts_releases_split_by_support(active_releases: ActiveReleases):
    """Verify the LTS lists match LTS releases split by standard versus Pro (ESM) support."""
    assert STANDARD_SUPPORT_LTS_RELEASES == active_releases.standard_support_lts
    assert ESM_LTS_RELEASES == active_releases.esm_lts
