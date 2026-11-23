"""Fixture coverage for M4 source projection and immutable source binding."""

import base64
from io import BytesIO
import unittest
from zipfile import ZipFile

from autoresearch import m4_hourly_adapter as m4
from autoresearch.contracts import ResearchError, canonical, fingerprint


def forecast_archive(ids):
    fields = ",".join(m4.FORECAST_HEADER)
    scores = ",".join(["1.05"] * m4.HORIZON)
    csv = fields + "\n" + "\n".join(f"{series},{scores}" for series in ids) + "\n"
    raw = BytesIO()
    with ZipFile(raw, "w") as archive:
        archive.writestr("submission-118.csv", csv)
    return raw.getvalue()


class M4HourlySourceTests(unittest.TestCase):
    def test_preserve_hourly_values_and_exclude_other_frequencies(self):
        hourly = [f"H{series}" for series in range(1, m4.SERIES + 1)]
        actual = m4._hourly_forecast(forecast_archive(["Y1", *hourly, "M1"]), "submission-118.csv")
        lines = actual.decode().splitlines()
        self.assertEqual([line.split(",")[0] for line in lines[1:]], hourly)
        self.assertEqual(lines[1].split(",")[1:], ["1.05"] * m4.HORIZON)
        with self.assertRaisesRegex(ResearchError, "all 414 Hourly IDs"):
            m4._hourly_forecast(forecast_archive([*hourly[1:], "H2"]), "submission-118.csv")

    def test_changed_captured_file_rejected_even_when_outer_digest_is_refreshed(self):
        arm = "esrnn118"
        fixture = b"synthetic asset bytes"
        body = {"schema_version": "m4-hourly-source-v1", "scope": m4._scope(arm),
                "forecast_archive": {"sha256": m4._sha(fixture), "bytes": len(fixture),
                                     "url": m4.ARMS[arm]["forecast_url"]},
                "assets": {name: m4._asset(fixture) for name in m4.LIMITS}}
        seal = lambda: canonical({**body, "snapshot_sha256": fingerprint(body)}).encode("utf-8")
        self.assertEqual(m4.load_source(seal())["scope"], body["scope"])
        body["assets"][m4.FORECAST]["base64"] = base64.b64encode(b"S" + fixture[1:]).decode("ascii")
        with self.assertRaises(ResearchError) as raised:
            m4.load_source(seal())
        self.assertEqual(raised.exception.code, "EVIDENCE_CHANGED")
