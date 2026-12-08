from app.config import APPROVAL_LIMITS, MIN_RELIABILITY

LEVELS = ["manager", "finance_manager", "director"]
RANK = {level: i + 1 for i, level in enumerate(LEVELS)}


def stricter(a: str, b: str) -> str:
    return a if RANK[a] >= RANK[b] else b


def can_approve(role: str, needed: str) -> bool:
    return RANK.get(role, 0) >= RANK[needed]


def minimum_approval_level(total_cost: float, reliability_score: float) -> str:
    if total_cost <= APPROVAL_LIMITS["manager"]:
        level = "manager"
    elif total_cost <= APPROVAL_LIMITS["finance_manager"]:
        level = "finance_manager"
    else:
        level = "director"
    if reliability_score < MIN_RELIABILITY:
        level = stricter(level, "finance_manager")
    return level