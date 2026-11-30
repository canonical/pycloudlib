"""Integration tests validating daily_image and released_image offerings per cloud."""

from __future__ import annotations

import shutil
import subprocess
from contextlib import contextmanager
from typing import Iterator

import pytest
import requests
from azure.core.exceptions import ClientAuthenticationError, HttpResponseError
from botocore.exceptions import BotoCoreError
from google.auth.exceptions import GoogleAuthError
from ibm_cloud_sdk_core import ApiException
from oci.exceptions import ConfigFileNotFound, InvalidConfig, ProfileNotFound

import pycloudlib
from pycloudlib.azure.cloud import (
    UBUNTU_DAILY_IMAGES,
    UBUNTU_DAILY_PRO_FIPS_IMAGES,
    UBUNTU_DAILY_PRO_FIPS_UPDATES_IMAGES,
    UBUNTU_DAILY_PRO_IMAGES,
    UBUNTU_RELEASE_IMAGES,
)
from pycloudlib.azure.util import parse_image_id
from pycloudlib.cloud import BaseCloud, ImageType
from pycloudlib.errors import CloudSetupError, MissingPrerequisiteError
from pycloudlib.ibm_classic.errors import IBMClassicException
from pycloudlib.util import UBUNTU_RELEASE_VERSION_MAP
from pycloudlib.vmware.cloud import SERIES_TO_TEMPLATE

_SETUP_ERRORS = (
    ApiException,
    BotoCoreError,
    ClientAuthenticationError,
    CloudSetupError,
    ConfigFileNotFound,
    FileNotFoundError,
    GoogleAuthError,
    IBMClassicException,
    InvalidConfig,
    KeyError,
    MissingPrerequisiteError,
    ProfileNotFound,
    RuntimeError,
    ValueError,
)

ACTIVE_RELEASES = ["bionic", "focal", "jammy", "noble", "resolute", "stonking"]
STANDARD_LTS_RELEASES = ["jammy", "noble", "resolute"]


@contextmanager
def _cloud_or_skip(cloud_cls: type[BaseCloud]) -> Iterator[BaseCloud]:
    """Instantiate cloud_cls or skip the test if credentials/prerequisites are absent."""
    try:
        cloud = cloud_cls(tag="pycl-img-check", timestamp_suffix=True)
    except _SETUP_ERRORS as exc:
        pytest.skip(f"Skipping {cloud_cls.__name__}: {exc}")
    with cloud:
        yield cloud


@pytest.mark.ci
@pytest.mark.main_check
def test_azure_image_offerings():
    """Verify Azure daily and release image URNs resolve to non-deprecated Marketplace offerings."""
    with _cloud_or_skip(pycloudlib.Azure) as cloud:
        daily_maps = {
            ImageType.GENERIC: UBUNTU_DAILY_IMAGES,
            ImageType.PRO: UBUNTU_DAILY_PRO_IMAGES,
            ImageType.PRO_FIPS: UBUNTU_DAILY_PRO_FIPS_IMAGES,
            ImageType.PRO_FIPS_UPDATES: UBUNTU_DAILY_PRO_FIPS_UPDATES_IMAGES,
        }
        checks = [
            (image_type, release, cloud.daily_image(release, image_type=image_type))
            for image_type, image_map in daily_maps.items()
            for release in image_map
        ]
        checks.extend(
            (ImageType.GENERIC, release, cloud.released_image(release))
            for release in UBUNTU_RELEASE_IMAGES
        )

        for image_type, release, urn in checks:
            parsed = parse_image_id(urn)
            assert parsed, f"Invalid Azure URN for {release} ({image_type.name}): {urn}"
            try:
                versions = cloud.compute_client.virtual_machine_images.list(
                    location=cloud.location,
                    publisher_name=parsed["publisher"],
                    offer=parsed["offer"],
                    skus=parsed["sku"],
                    top=1,
                )
                assert versions, f"No Azure offering for {release} ({image_type.name}): {urn}"
                version = (
                    versions[-1].name
                    if parsed.get("version") in (None, "latest")
                    else parsed["version"]
                )
                img = cloud.compute_client.virtual_machine_images.get(
                    location=cloud.location,
                    publisher_name=parsed["publisher"],
                    offer=parsed["offer"],
                    skus=parsed["sku"],
                    version=version,
                )
            except HttpResponseError as exc:
                pytest.fail(f"Unresolvable Azure URN {urn} ({release}, {image_type.name}): {exc}")

            dep = getattr(img, "image_deprecation_status", None)
            assert not (
                dep and dep.image_state == "Deprecated"
            ), f"Deprecated Azure URN {urn} ({release}, {image_type.name})"


@pytest.mark.ci
@pytest.mark.main_check
def test_ec2_image_offerings():
    """Verify EC2 daily_image and released_image resolve for supported image types."""
    matrix = {
        ImageType.GENERIC: [*STANDARD_LTS_RELEASES, "stonking"],
        ImageType.PRO: ["bionic", "focal", *STANDARD_LTS_RELEASES],
        ImageType.PRO_FIPS: ["bionic", "focal"],
        ImageType.PRO_FIPS_UPDATES: ["focal", "jammy"],
    }
    with _cloud_or_skip(pycloudlib.EC2) as cloud:
        for image_type, releases in matrix.items():
            for release in releases:
                assert cloud.daily_image(release, image_type=image_type).startswith("ami-")
                assert cloud.released_image(release, image_type=image_type).startswith("ami-")


@pytest.mark.ci
@pytest.mark.main_check
def test_gce_image_offerings():
    """Verify GCE daily_image and released_image resolve to non-deprecated images."""
    matrix = {
        ImageType.GENERIC: [*STANDARD_LTS_RELEASES, "stonking"],
        ImageType.PRO: ["focal", "jammy", "noble"],
        ImageType.PRO_FIPS: ["focal"],
        ImageType.PRO_FIPS_UPDATES: ["jammy"],
    }
    with _cloud_or_skip(pycloudlib.GCE) as cloud:
        for image_type, releases in matrix.items():
            for release in releases:
                for image_path in (
                    cloud.daily_image(release, image_type=image_type),
                    cloud.released_image(release, image_type=image_type),
                ):
                    _, project, _, _, image_id = image_path.split("/")
                    img = cloud._images_client.get(project=project, image=image_id)
                    state = getattr(getattr(img, "deprecated", None), "state", "")
                    assert state not in (
                        "DEPRECATED",
                        "OBSOLETE",
                        "DELETED",
                    ), f"Deprecated GCE image for {release} ({image_type.name}): {image_path}"


@pytest.mark.ci
@pytest.mark.main_check
@pytest.mark.parametrize("cloud_cls", [pycloudlib.LXDContainer, pycloudlib.LXDVirtualMachine])
def test_lxd_image_offerings(cloud_cls: type[BaseCloud]):
    """Verify LXD daily_image and released_image resolve for active Ubuntu releases."""
    if not shutil.which("lxc"):
        pytest.skip("Skipping LXD: 'lxc' CLI not installed")
    with _cloud_or_skip(cloud_cls) as cloud:
        for release in ACTIVE_RELEASES:
            for image_type in (ImageType.GENERIC, ImageType.MINIMAL):
                assert cloud.daily_image(release, image_type=image_type)
                assert cloud.released_image(release, image_type=image_type)


@pytest.mark.ci
@pytest.mark.main_check
@pytest.mark.parametrize("cloud_cls", [pycloudlib.IBM, pycloudlib.IBMClassic, pycloudlib.OCI])
def test_generic_cloud_image_offerings(cloud_cls: type[BaseCloud]):
    """Verify IBM, IBMClassic, and OCI daily_image and released_image resolve."""
    with _cloud_or_skip(cloud_cls) as cloud:
        for release in STANDARD_LTS_RELEASES:
            assert cloud.daily_image(release)
            assert cloud.released_image(release)


@pytest.mark.ci
@pytest.mark.main_check
def test_qemu_image_offerings():
    """Verify QEMU cloud-image URLs exist for active Ubuntu releases."""
    with _cloud_or_skip(pycloudlib.Qemu):
        for release in ACTIVE_RELEASES:
            ver = UBUNTU_RELEASE_VERSION_MAP[release]
            urls = (
                f"https://cloud-images.ubuntu.com/{release}/current/{release}-server-cloudimg-amd64.img",
                f"https://cloud-images.ubuntu.com/releases/{release}/release/ubuntu-{ver}-server-cloudimg-amd64.img",
            )
            for url in urls:
                resp = requests.head(url, allow_redirects=True, timeout=10)
                assert resp.ok, f"Unavailable QEMU image URL {url}: HTTP {resp.status_code}"


@pytest.mark.ci
@pytest.mark.main_check
def test_vmware_image_offerings():
    """Verify VMWare template names resolve in vSphere."""
    with _cloud_or_skip(pycloudlib.VMWare) as cloud:
        for release in SERIES_TO_TEMPLATE:
            for template in (cloud.daily_image(release), cloud.released_image(release)):
                subprocess.run(["govc", "vm.info", template], env=cloud.env, check=True)
