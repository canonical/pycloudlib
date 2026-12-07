"""Integration tests validating Ubuntu release metadata in pycloudlib.util."""

from __future__ import annotations

import csv
import datetime
import io
import urllib.request
from pathlib import Path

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
def active_releases_fixture() -> (
    tuple[dict[str, str], list[str], dict[str, str], list[str], list[str], list[str]]
):
    """Return active releases as of today, oldest first, read from the CSV once per module.

    Returns:
        (active_version_map, active_lts_list, all_version_map,
         standard_support_list, standard_support_lts_list, esm_lts_list)
    """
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

    return (
        active_map,
        active_lts,
        all_map,
        standard_support,
        standard_support_lts,
        esm_lts,
    )


@pytest.mark.main_check
def test_ubuntu_release_version_map_up_to_date(active_releases):
    """Verify UBUNTU_RELEASE_VERSION_MAP covers all active Ubuntu releases accurately."""
    active_map, _, all_map, _, _, _ = active_releases

    missing = {k: v for k, v in active_map.items() if UBUNTU_RELEASE_VERSION_MAP.get(k) != v}
    assert (
        not missing
    ), f"UBUNTU_RELEASE_VERSION_MAP missing or mismatched active releases: {missing}"

    mismatched = {
        k: (v, all_map.get(k)) for k, v in UBUNTU_RELEASE_VERSION_MAP.items() if all_map.get(k) != v
    }
    assert not mismatched, f"UBUNTU_RELEASE_VERSION_MAP has invalid versions: {mismatched}"


@pytest.mark.main_check
def test_lts_releases_active_support(active_releases):
    """Verify LTS_RELEASES matches the currently active Ubuntu LTS releases."""
    _, active_lts, _, _, _, _ = active_releases
    assert LTS_RELEASES == active_lts


@pytest.mark.main_check
def test_standard_support_releases(active_releases):
    """Verify STANDARD_SUPPORT_RELEASES matches releases receiving standard updates."""
    _, _, _, standard_support, _, _ = active_releases
    assert STANDARD_SUPPORT_RELEASES == standard_support


@pytest.mark.main_check
def test_lts_releases_split_by_support(active_releases):
    """Verify the LTS lists match LTS releases split by standard versus Pro (ESM) support."""
    _, _, _, _, standard_support_lts, esm_lts = active_releases
    assert STANDARD_SUPPORT_LTS_RELEASES == standard_support_lts
    assert ESM_LTS_RELEASES == esm_lts
