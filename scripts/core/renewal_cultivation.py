"""R366+ fixed cultivation lineages, selected only on research evidence."""
from .renewal_layout import CULTIVATION_START, CULTIVATION_ROLES, model_count, ROLES

def cultivation_sources(round_no, parents, boundary):
    """Return next sources by stable A–E slot; absent slots become explorers.

    At migration, None means a fresh cultivation starter (not a previously
    evaluated winner). Thereafter a vacant slot is explicitly absent.
    """
    if round_no < CULTIVATION_START or boundary["round"] != round_no-1:
        raise ValueError("wrong cultivation boundary")
    rows = sorted(boundary["ranked"], key=lambda e: (-e["researchScore"], e["id"]))
    representatives = {}
    for row in rows:
        representatives.setdefault(row["modelId"], row)
    if len(representatives) != model_count(round_no-1):
        raise ValueError("incomplete preceding model allocation")
    occupied = {p["modelId"] for role in ROLES for p in parents[role]}
    if len(occupied) != 3 or not occupied <= set(representatives):
        raise ValueError("invalid retained models")
    models = list(representatives.values())
    eligible = [e for e in models if e["modelId"] not in occupied]
    migration = round_no == CULTIVATION_START
    cultivation = {}
    for row in eligible:
        if row["group"] == "cultivate":
            role = row["role"]
            if migration:
                role = CULTIVATION_ROLES[int(role)-1]
            if role not in CULTIVATION_ROLES or role in cultivation:
                raise ValueError("invalid preceding cultivation slot")
            cultivation[role] = row
    # The normal explorer is always first; additional explorers fill further
    # vacancies without wasting a second comparison. Never use a promoted model.
    explorers = sorted((e for e in eligible if e["group"] == "explore"),
                       key=lambda e: (int(e["role"]), e["id"]))
    vacant = [r for r in CULTIVATION_ROLES if r not in cultivation]
    if vacant:
        for role, row in zip(vacant, explorers):
            cultivation[role] = row
        if migration:
            for role in CULTIVATION_ROLES:
                cultivation.setdefault(role, None)
    elif not migration and explorers:
        # The schedule is absolute, not dependent on wins or promotions.
        role = CULTIVATION_ROLES[(boundary["round"]-CULTIVATION_START) % 5]
        challenger = explorers[0]
        if challenger["researchScore"] > cultivation[role]["researchScore"]:
            cultivation[role] = challenger
    return {r: cultivation[r] for r in CULTIVATION_ROLES if r in cultivation}
