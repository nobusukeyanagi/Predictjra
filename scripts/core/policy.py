"""Shared, stable research policy constants.

Values are operational contracts. Change them deliberately, with regression
tests and a new research snapshot when a change affects predictions.
"""
from datetime import timedelta

BASE_RESEARCH_START = 2022
VALIDATION_START = 2025
# Storage boundary, not the current calendar year. All later years remain live.
LIVE_HISTORY_START = 2026
BASE_RESEARCH_YEARS = tuple(range(BASE_RESEARCH_START, VALIDATION_START))
METRICS = ("winROI", "triROI", "winCappedROI", "triCappedROI")
MIN_TRAIN_RACES = 180
REFIT_DATES = 12
RETRY_INTERVAL = timedelta(hours=6)
RESEARCH_CATEGORIES = ("selection-evolve", "selection-explore", "index-evolve", "index-explore")
CATEGORY_SIZE = 24
GROUP_SIZE = 8
ELITE_LIMIT = 8
NINE_PARENT_START = 292  # Public R184
SPLIT_INDEX_EVOLUTION_START = 297  # Public R189
PAIRED_INDEX_START = 299  # Public R191

def category_size(round_no):
    return 27 if round_no >= NINE_PARENT_START else CATEGORY_SIZE

def group_size(round_no):
    return 9 if round_no >= NINE_PARENT_START else GROUP_SIZE

def research_year(year):
    return int(year) < VALIDATION_START

def validation_year(year):
    return int(year) >= VALIDATION_START


def category_counts(round_no):
    size = category_size(round_no)
    return dict(zip(RESEARCH_CATEGORIES, (27,27,36,18) if round_no >= PAIRED_INDEX_START else (size,)*4))
