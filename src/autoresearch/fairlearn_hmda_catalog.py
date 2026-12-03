"""Approved local materials for the Fairlearn cross-population evidence check."""
from base64 import b64decode, b64encode
from dataclasses import dataclass
from binascii import Error as Base64Error
from hashlib import sha256
import re

from . import fairlearn_hmda_adapter as hmda
from . import fairlearn_holdout_objective as bounded
from .contracts import ResearchError
from .research_project import require
from .research_recipe import parse_json


ENTRY_ID = 'fairlearn-delaware-hmda-2019'
SCHEMA = 'local-oks-fairlearn-hmda-resolution-v1'
SCOPE = 'fairlearn_cross_dataset_evidence'
PACKET = 'assets/fairlearn-delaware-hmda-2019.json'
PACKET_SHA = '8f68a6341b2f2cb15060fe4ac1cf7a9b1d8f0051713e70826428236f927b9342'
PACKET_BYTES = 1_037_400
PRIOR = 'assets/fairlearn-uci-credit-holdout-metrics.json'
PRIOR_SHA = '96cf4843a666d9ee3809be99e4fb68008dcf41135468c38c191a5aeee5dc8469'
PRIOR_BYTES = 3248
PRIOR_URL = ('https://github.com/open-agent-power/auto-research-agentarts/blob/' + hmda.STUDY_GIT
             + '/docs/project/workbuddy/w04-fairlearn-credit-loan-20261122.md')
RAW_PATH = 'raw/fairlearn-hmda-cross-dataset.md'
HEADING = '# Fairlearn 2019 Delaware HMDA held-out predictions and prior Taiwan UCI credit'
RAW_BYTES = (HEADING + '\n\nCompare the preserved prediction arms, missed denials, equalized odds gap and balanced accuracy '
             'on the 2019 Delaware HMDA holdout. Use Taiwan UCI credit results only for the comparison protocol and historical scope.\n').encode()
RECIPES = ('fairlearn-hmda-saved-score', 'cited-document-source-review')
REMAINING = (hmda.REMAINING, 'Recompute balanced accuracy, FPR, FNR and group gaps on any independent population.')


@dataclass(frozen=True)
class Entry:
    native_packet_path: str
    native_packet_sha256: str
    prior_path: str
    prior_sha256: str
    raw_reference_path: str
    raw_reference_sha256: str
    recipe_cards: tuple


def digest(raw):
    return sha256(raw).hexdigest()


def card_path(recipe):
    return f'wiki/fairlearn/strategies/{recipe}.md'


def card_bytes(recipe):
    return (f'---\ntitle: Fairlearn Delaware HMDA 2019 Taiwan UCI prior {recipe}\ntype: strategy\narea: fairlearn\n'
            f'status: provisional\nsource_type: auto\ncreated: "2026-11-24"\n---\nReviewed native recipe {recipe}. '
            'Separate Taiwan credit default from Delaware mortgage denials. Recompute holdout aggregate errors and read exact archived validation and old aggregate metrics.\n').encode()


def configured(entry):
    return (entry.native_packet_path == PACKET and entry.native_packet_sha256 == PACKET_SHA and entry.prior_path == PRIOR
            and entry.prior_sha256 == PRIOR_SHA and entry.raw_reference_path == RAW_PATH and entry.raw_reference_sha256 == digest(RAW_BYTES)
            and tuple((card.recipe_id, card.wiki_path, card.sha256) for card in entry.recipe_cards)
            == tuple((recipe, card_path(recipe), digest(card_bytes(recipe))) for recipe in RECIPES))


def matches(question):
    return (re.search(r'(?<![0-9])2019(?![0-9])', question) and re.search(r'\b(?:delaware|hmda)\b|特拉华|房贷披露', question, re.I)
            and re.search(r'\bfairlearn\b|\btaiwan\b|分组公平|两组误差|台湾|舊案|旧案', question, re.I)
            and set(re.findall(r'(?<![0-9])(?:19|20)\d{2}(?![0-9])', question)) <= {'2005', '2019'})


def prior_summary(raw):
    require(len(raw) == PRIOR_BYTES and digest(raw) == PRIOR_SHA, 'OKS_ASSET_CHANGED', 'The checked Taiwan credit holdout differs.')
    record = parse_json(raw, maximum=PRIOR_BYTES, code='OKS_WRONG_SOURCE')
    scores = record['metrics']
    return {'population': 'Taiwan UCI credit clients, next-month default', 'rows': record['test_rows'],
            'dataset_sha256': record['data_sha256'], 'selected_arm': record['selected_arm'], 'source_sha256': PRIOR_SHA,
            'scores': {name: {'balanced_accuracy': scores[name]['overall'][hmda.BA], 'equalized_odds_difference': scores[name][hmda.EO]}
                       for name in ('unmitigated', record['selected_arm'])}}


def reference(raw):
    return {'native_packet_sha256': PACKET_SHA, 'archive_url': hmda.DATA_ORIGIN['url'], 'archive_sha256': hmda.DATA_ORIGIN['sha256'],
            'source_sha256': hmda.VALIDATION_SHA, 'uri': 'oks://' + RAW_PATH, 'historical_uci': prior_summary(raw)}


def materials(packet, prior):
    require(len(packet) == PACKET_BYTES and digest(packet) == PACKET_SHA, 'OKS_WRONG_PACKET', 'The checked Delaware holdout packet differs.')
    verified = hmda.load_source(packet)
    prior_summary(prior)
    sources = [{'id': 'hmda-validation', 'file_name': hmda.VALIDATION_FILE, 'bytes_base64': verified['archive_base64'][hmda.VALIDATION_FILE],
                'url': hmda.STUDY_URL, 'media_type': 'text/plain', 'license_note': 'Archived validation summary derived from the public CFPB disclosure.'},
               {'id': 'uci-credit-historical', 'file_name': 'uci-credit-holdout-metrics.json', 'bytes_base64': b64encode(prior).decode(),
                'url': PRIOR_URL, 'media_type': 'text/plain', 'license_note': 'Historical aggregate metrics for the archived Taiwan UCI credit experiment.'}]
    selections = [{'id': label, 'source_id': src, 'locator': {'kind': 'text_lines', 'value': lines}, 'claim': claim}
                  for label, src, lines, claim in (('hmda-criteria', sources[0]['id'], '2-19', 'Archived HMDA validation comparators.'),
                      ('hmda-selected-arm', sources[0]['id'], '166-172', 'Original selection from the Delaware validation split.'),
                      ('uci-selected-summary', sources[1]['id'], '9-33', 'Historical Taiwan UCI selected-arm rates.'),
                      ('uci-baseline-summary', sources[1]['id'], '60-89', 'Historical UCI baseline, held-out row count and selected-arm identity.'))]
    return {'source': {'sha256': PACKET_SHA, 'packet_base64': b64encode(packet).decode()}, 'knowledge_scope': None,
            'evidence': {'sources': sources, 'selections': selections,
                         'remaining_questions': list(REMAINING)}}


def retained(body):
    try:
        packet = b64decode(body['source']['packet_base64'], validate=True)
        prior = b64decode(body['evidence']['sources'][1]['bytes_base64'], validate=True)
    except (Base64Error, KeyError, IndexError, TypeError, ValueError):
        raise ResearchError('EVIDENCE_CHANGED', 'The retained Fairlearn aggregate materials are malformed.') from None
    require(all(body.get(key) == value for key, value in materials(packet, prior).items()), 'EVIDENCE_CHANGED',
            'The two retained aggregate original records do not match the catalog.')
    return reference(prior)


def outcome(state, plan, reads):
    score = next((action for action in state['actions'] if action['command'] == hmda.TOOL_ID and action['status'] == 'completed'), None)
    if score is None:
        return None
    observations = [ref for read in reads for observation in read['observations'] if observation['kind'] == 'source_observed'
                    for ref in observation['evidence_refs']]
    required = {'hmda-validation': (hmda.VALIDATION_SHA, {'2-19', '166-172'}),
                'uci-credit-historical': (PRIOR_SHA, {'9-33', '60-89'})}
    if any({ref['locator']['value'] for ref in observations if ref['source_id'] == identifier and ref['source_sha256'] == digest} != positions
           for identifier, (digest, positions) in required.items()):
        return None
    summary = next(obs['values'] for obs in score['observations'] if obs['kind'] == 'fairlearn_hmda_saved_score')
    findings = {'historical_uci': plan['catalog_source']['historical_uci'],
                'hmda_held_out': {'rows': summary['test_rows'], 'group_counts': summary['group_counts'], 'native_scores': summary['native_scores'],
                                  'validation_selected_contrast': summary['validation_selected_contrast'], 'score_action_id': score['id'],
                                  'score_result_sha256': score['result_sha256'], 'validation_selection': summary['archived_selection']},
                'originals': observations,
                'transfer': {'retained_for_method_only': ['Descriptive confusion-rate definitions and train/validation/test separation.',
                                                         'Predeclared candidate comparison, accuracy floor and held-out subgroup reporting.'],
                             'requires_independent_recomputation': ['All group and overall denominators, confusion rates, FPR/FNR gaps, balanced accuracy and uncertainty intervals.',
                                                                     'Candidate selection and thresholds for a different outcome, population or year.'],
                             'new_population_validated': False}}
    goal = plan.get('holdout_objective')
    if goal and goal == bounded.objective(plan['question']):
        comparison = bounded.compare(goal, summary, reads, findings['historical_uci'], PRIOR_SHA)
        if comparison:
            findings['holdout_comparison'] = comparison
            findings['questions_for_other_populations'] = list(REMAINING)
    return {'schema_version': 'workbench-study-outcome-v1', 'status': 'answered' if 'holdout_comparison' in findings else 'checkpoint', 'scope': SCOPE,
            'action_ids': [score['id'], *(item['id'] for item in reads)], 'findings': findings,
            'limitations': ['The old outcome is Taiwan credit default. The new archived outcome is Delaware mortgage denial.',
                            'These saved aggregate comparisons do not support individual credit decisions or other populations.']}
