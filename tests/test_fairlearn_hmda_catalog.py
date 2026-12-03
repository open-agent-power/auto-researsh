"""The optional Fairlearn catalog does not authorize a different cohort or archive."""
from dataclasses import replace
from unittest import TestCase

from autoresearch import fairlearn_hmda_catalog as fairlearn
from autoresearch.contracts import ResearchError
from autoresearch.oks_source_entry import RecipeCard


class FairlearnCatalogTests(TestCase):
    def test_catalog_pins_both_originals_and_recipes(self):
        cards = tuple(RecipeCard(recipe, fairlearn.card_path(recipe), fairlearn.digest(fairlearn.card_bytes(recipe)))
                      for recipe in fairlearn.RECIPES)
        entry = fairlearn.Entry(fairlearn.PACKET, fairlearn.PACKET_SHA, fairlearn.PRIOR, fairlearn.PRIOR_SHA,
                                fairlearn.RAW_PATH, fairlearn.digest(fairlearn.RAW_BYTES), cards)
        self.assertTrue(fairlearn.configured(entry))
        self.assertFalse(fairlearn.configured(replace(entry, prior_sha256=fairlearn.hmda.VALIDATION_SHA)))
        self.assertFalse(fairlearn.configured(replace(entry, recipe_cards=cards[::-1])))
        with self.assertRaises(ResearchError) as rejected:
            fairlearn.retained({'source': {}, 'evidence': {}})
        self.assertEqual(rejected.exception.code, 'EVIDENCE_CHANGED')

    def test_scope_is_limited_to_2019_delaware(self):
        question = 'What can the 2019 Delaware HMDA Fairlearn balanced accuracy tell us about a Taiwan UCI result?'
        self.assertTrue(fairlearn.matches(question))
        self.assertFalse(fairlearn.matches(question.replace('2019', '2020')))
        self.assertFalse(fairlearn.matches('Can Fairlearn Taiwan UCI results prove accuracy in 2019 New York?'))
