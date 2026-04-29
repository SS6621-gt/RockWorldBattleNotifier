from __future__ import annotations


def resolve_abnormal_battle_state(
    current_state: bool | None,
    *,
    is_abnormal: bool,
    now: float,
    decision_deadline: float,
    abnormal_streak_count: int | None = None,
    required_abnormal_hits: int = 1,
) -> bool | None:
    """Resolve abnormal battle state from the current consecutive hit streak."""
    if current_state is True:
        return True
    if current_state is False:
        return False

    required_hits = max(1, required_abnormal_hits)
    streak_count = abnormal_streak_count if abnormal_streak_count is not None else int(is_abnormal)
    if streak_count >= required_hits:
        return True
    if now < decision_deadline:
        return None
    return False
