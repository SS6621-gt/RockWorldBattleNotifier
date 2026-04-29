import unittest

from battle_notifier.abnormal_logic import resolve_abnormal_battle_state


class ResolveAbnormalBattleStateTests(unittest.TestCase):
    def test_false_negative_stays_pending_before_deadline(self) -> None:
        state = resolve_abnormal_battle_state(
            None,
            is_abnormal=False,
            now=10.0,
            decision_deadline=11.5,
        )
        self.assertIsNone(state)

    def test_later_abnormal_hit_promotes_pending_battle(self) -> None:
        state = resolve_abnormal_battle_state(
            None,
            is_abnormal=True,
            now=10.5,
            decision_deadline=11.5,
        )
        self.assertTrue(state)

    def test_pending_battle_becomes_normal_after_deadline(self) -> None:
        state = resolve_abnormal_battle_state(
            None,
            is_abnormal=False,
            now=11.5,
            decision_deadline=11.5,
        )
        self.assertFalse(state)

    def test_abnormal_hit_can_require_multiple_frames(self) -> None:
        state = resolve_abnormal_battle_state(
            None,
            is_abnormal=True,
            now=10.5,
            decision_deadline=11.5,
            abnormal_streak_count=1,
            required_abnormal_hits=2,
        )
        self.assertIsNone(state)

        state = resolve_abnormal_battle_state(
            None,
            is_abnormal=True,
            now=10.75,
            decision_deadline=11.5,
            abnormal_streak_count=2,
            required_abnormal_hits=2,
        )
        self.assertTrue(state)

    def test_non_consecutive_abnormal_hits_do_not_accumulate(self) -> None:
        state = resolve_abnormal_battle_state(
            None,
            is_abnormal=True,
            now=10.25,
            decision_deadline=11.5,
            abnormal_streak_count=1,
            required_abnormal_hits=2,
        )
        self.assertIsNone(state)

        state = resolve_abnormal_battle_state(
            None,
            is_abnormal=False,
            now=10.5,
            decision_deadline=11.5,
            abnormal_streak_count=0,
            required_abnormal_hits=2,
        )
        self.assertIsNone(state)

        state = resolve_abnormal_battle_state(
            None,
            is_abnormal=True,
            now=10.75,
            decision_deadline=11.5,
            abnormal_streak_count=1,
            required_abnormal_hits=2,
        )
        self.assertIsNone(state)


if __name__ == "__main__":
    unittest.main()
