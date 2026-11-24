"""Keep the public Job Shop entry inside its reviewed question and source scope."""

from copy import deepcopy
import unittest

from autoresearch import jobshop_catalog as catalog
from autoresearch.contracts import ResearchError, canonical, fingerprint


ENGLISH = ("In the OR-Tools minimal Job Shop example, if machine 1 is only available from time 2, "
           "can the saved schedule be kept and what is the optimal makespan?")
CHINESE = "在 OR-Tools 官方最小作业车间示例，若机器 1 从时刻 0 起可用，原排程能否沿用，以及最优总工期为多少？"


class JobShopCatalogTests(unittest.TestCase):
    def test_only_one_machine_in_the_official_example(self):
        cases = ((ENGLISH, {"1": 2}), (CHINESE, {"1": 0}),
                 (ENGLISH.replace("machine 1", "machine 3"), None),
                 (ENGLISH.replace("time 2", "time 100"), None),
                 (ENGLISH.replace("Job Shop example", "Job Shop FT06 instance"), None),
                 (ENGLISH + " Does this transfer to my factory?", None))
        for question, expected in cases:
            with self.subTest(question=question):
                self.assertEqual(catalog.scenario(question), expected)

    def test_reviewed_packet_rejects_a_different_feasible_baseline(self):
        raw = catalog._packet({"1": 2})
        packet = catalog.load_source(raw)
        changed = deepcopy(packet)
        for starts in changed["input"]["initial_starts"]:
            for index, start in enumerate(starts):
                starts[index] = start + 1
        changed.pop("snapshot_sha256")
        changed["snapshot_sha256"] = fingerprint(changed)
        with self.assertRaisesRegex(ResearchError, "approved Job Shop instance"):
            catalog.load_source(canonical(changed).encode())
