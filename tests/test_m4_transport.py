import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import unittest

from autoresearch import m4_hourly_adapter as m4, m4_transport as codec
from autoresearch.contracts import ResearchError, canonical, fingerprint


_LOCAL_RECEIPTS = os.environ.get("M4_REVIEWED_LOCAL_RECEIPTS")
_DIGEST_118 = "47c2c808cb8c34f9d596286cdfdcac90a5a5999327a64904ec5227b062b785f3"


def descriptor(compressed, digest=_DIGEST_118):
    return {"encoding": codec.ENCODING, "sha256": digest, "gzip_sha256": sha256(compressed).hexdigest(),
            "packet_base64": base64.b64encode(compressed).decode("ascii")}


class M4TransportTests(unittest.TestCase):
    def rejected(self, code, fn, *args):
        with self.assertRaises(ResearchError) as raised:
            fn(*args)
        self.assertEqual(code, raised.exception.code)

    def test_encoding_and_member_bounds(self):
        compressed = codec._gzip(b"example")
        self.assertEqual(b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff", compressed[:10])
        self.assertEqual(compressed, codec._gzip(b"example"))
        self.assertEqual(b"example", codec._inflate_single_member(compressed, 7))
        self.rejected("SOURCE_TOO_LARGE", codec._inflate_single_member, compressed, 6)
        oversized = codec._gzip(b"0" * (codec.MAX_EXPANDED_BYTES + 1))
        self.assertLess(len(oversized), codec.MAX_COMPRESSED_BYTES)
        self.rejected("SOURCE_TOO_LARGE", codec.unpack, descriptor(oversized))

    def test_incomplete_invalid_or_multiple_members(self):
        member = codec._gzip(b"example")
        bad_checksum = member[:-8] + bytes([member[-8] ^ 1]) + member[-7:]
        for invalid in (member[:-1], bad_checksum, member + b"\0", member + b"more", member + codec._gzip(b"second")):
            with self.subTest(compressed=invalid):
                self.rejected("INVALID_GZIP", codec.unpack, descriptor(invalid))

    def test_digest_and_base64_fail_closed(self):
        member = codec._gzip(b"not the reviewed bytes")
        self.rejected("UNREVIEWED_SOURCE", codec.pack, b"not the reviewed bytes")
        self.rejected("UNREVIEWED_SOURCE", codec.unpack, descriptor(member, sha256(b"unreviewed").hexdigest()))
        self.rejected("EVIDENCE_CHANGED", codec.unpack, descriptor(member))
        self.rejected("EVIDENCE_CHANGED", codec.unpack, {**descriptor(member), "gzip_sha256": "0" * 64})
        self.rejected("INVALID_SOURCE", codec.unpack, {**descriptor(member), "packet_base64": "+?=="})
        self.rejected("INVALID_SOURCE", codec.unpack, {**descriptor(b"\xff"), "packet_base64": "/x=="})
        oversized = b"x" * (codec.MAX_COMPRESSED_BYTES + 1)
        self.rejected("SOURCE_TOO_LARGE", codec.unpack, descriptor(oversized))

    @unittest.skipUnless(_LOCAL_RECEIPTS, "Set M4_REVIEWED_LOCAL_RECEIPTS to the retained private M4 runs.")
    def test_both_original_packets_and_native_score_binding(self):
        root = Path(_LOCAL_RECEIPTS)
        hashes = {
            "esrnn118": ("57699fd10541de211f74da9787098180bcfba599dde4f11cedbd61c14c239e64",
                         "e852621905623c3f126b34ecad75719222501e1889dde7cb3696ccb770716594"),
            "fforma245": ("5a29677471ad8b69f89b4e9bc8ed9e3aeda03e25ff419625dc7b22c625cc33cd",
                          "7ba833d9e898cbeec50df77f159d2470d63165f9128ff89a53d7303c212ca9e9"),
        }
        for digest, (arm, size, snapshot) in codec.REVIEWED.items():
            with self.subTest(arm=arm):
                home = root / (arm + "-project")
                raw = (home / "source.json").read_bytes()
                packed = codec.pack(raw)
                compressed = base64.b64decode(packed["packet_base64"], validate=True)
                self.assertGreater(size, codec.MAX_COMPRESSED_BYTES)
                self.assertEqual(size, len(raw))
                self.assertEqual(digest, packed["sha256"])
                self.assertLess(len(compressed), codec.MAX_COMPRESSED_BYTES)
                self.assertLess(len(canonical({"source": packed}).encode("utf-8")), 12 * 1024 * 1024)
                self.assertEqual(raw, codec.unpack(packed))
                self.assertEqual(codec.pack(raw), packed)
                payload = m4.load_source(raw)
                read, = (home / "artifacts").glob("*.json")
                artifact_raw = read.read_bytes()
                saved = json.loads(artifact_raw)
                identity = saved.pop("sha256")
                self.assertEqual(hashes[arm], (sha256(artifact_raw).hexdigest(), identity))
                self.assertEqual(identity, fingerprint(saved))
                self.assertEqual(snapshot, saved["source_snapshot_sha256"])
                receipt = saved["tool_result"]
                self.assertEqual(payload["scope"], receipt["result"]["scope"])
                self.assertEqual(payload["forecast_archive"]["sha256"], receipt["evidence_refs"][0]["forecast_archive_sha256"])
                self.assertTrue(receipt["result"]["upstream_assertions_held"])
                self.assertEqual([metric["metric"] for metric in receipt["result"]["metrics"]], ["SMAPE", "MASE", "OWA"])
                tampered = codec._gzip(raw[:-1] + bytes([raw[-1] ^ 1]))
                self.rejected("EVIDENCE_CHANGED", codec.unpack, descriptor(tampered, digest))


if __name__ == "__main__":
    unittest.main()
