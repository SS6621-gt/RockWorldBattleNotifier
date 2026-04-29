from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from .models import AppConfig, FrameAssessment, GameState, Region, RelativeRegion, TemplateSpec
from .resolution import BASE_HEIGHT, BASE_WIDTH, scale_relative_region

WORLD_MINIMAP_REGION = RelativeRegion(0.87, 0.02, 0.12, 0.19)


@dataclass(frozen=True)
class LoadedTemplate:
    spec: TemplateSpec
    raw_image: np.ndarray
    image: np.ndarray


@dataclass(frozen=True)
class AbnormalBattleAssessment:
    capture_locked: bool
    avatar_abnormal: bool
    recovery_prompt_visible: bool
    capture_red_ratio: float
    avatar_purple_ratio: float

    @property
    def is_abnormal(self) -> bool:
        return self.capture_locked and self.avatar_abnormal

    @property
    def is_recovered(self) -> bool:
        return self.recovery_prompt_visible or (not self.capture_locked and not self.avatar_abnormal)


class TemplateDetector:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.templates: dict[str, LoadedTemplate] = {}
        for name, spec in config.templates.items():
            raw_image, processed_image = self._load_template(spec)
            self.templates[name] = LoadedTemplate(
                spec=spec,
                raw_image=raw_image,
                image=processed_image,
            )
        self.template_groups: dict[str, list[str]] = {}
        for name, spec in config.templates.items():
            self.template_groups.setdefault(spec.group, []).append(name)

    def _load_template(self, spec: TemplateSpec) -> tuple[np.ndarray, np.ndarray]:
        source = cv2.imread(str(spec.source))
        if source is None:
            raise FileNotFoundError(f"无法读取模板图：{spec.source}")
        roi = self._crop(source, scale_relative_region(spec.relative_region, BASE_WIDTH, BASE_HEIGHT))
        return roi, self._preprocess(roi)

    def _crop(self, image: np.ndarray, region: Region) -> np.ndarray:
        return image[region.y : region.bottom, region.x : region.right]

    def _preprocess(self, image: np.ndarray) -> np.ndarray:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (3, 3), 0)
        return cv2.Canny(blur, 60, 180)

    def score_frame(self, frame: np.ndarray) -> dict[str, float]:
        scores: dict[str, float] = {}
        frame_height, frame_width = frame.shape[:2]
        for name, template in self.templates.items():
            region = scale_relative_region(template.spec.relative_region, frame_width, frame_height)
            roi = self._crop(frame, region)
            if roi.shape[:2] != template.image.shape[:2]:
                roi = cv2.resize(roi, (template.image.shape[1], template.image.shape[0]), interpolation=cv2.INTER_LINEAR)
            processed = self._preprocess(roi)
            score = cv2.matchTemplate(processed, template.image, cv2.TM_CCOEFF_NORMED)[0][0]
            scores[name] = float(score)
        return scores

    def count_group_hits(self, scores: dict[str, float], group: str) -> int:
        return sum(
            1
            for name in self.template_groups.get(group, [])
            if scores.get(name, -1.0) >= self.config.templates[name].threshold
        )

    def template_matches(self, name: str, scores: dict[str, float]) -> bool:
        if name not in self.config.templates:
            return False
        return scores.get(name, -1.0) >= self.config.templates[name].threshold

    def confirm_exit_visible(self, scores: dict[str, float]) -> bool:
        return (
            self.template_matches("confirm_exit_dialog", scores)
            or self.template_matches("confirm_yes_button", scores)
        )

    def handhold_visible(self, scores: dict[str, float]) -> tuple[bool, float]:
        names = self.template_groups.get("handhold", [])
        if not names:
            return False, 0.0
        best_score = max(scores.get(name, -1.0) for name in names)
        return self.count_group_hits(scores, "handhold") > 0, max(0.0, best_score)

    def red_pixel_ratio(self, frame: np.ndarray, template_name: str) -> float:
        if template_name not in self.config.templates:
            return 0.0
        frame_height, frame_width = frame.shape[:2]
        region = scale_relative_region(self.config.templates[template_name].relative_region, frame_width, frame_height)
        roi = self._crop(frame, region)
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        red_mask = (
            ((hsv[:, :, 0] < 10) | (hsv[:, :, 0] > 170))
            & (hsv[:, :, 1] > 80)
            & (hsv[:, :, 2] > 80)
        )
        return float(red_mask.mean())

    def purple_pixel_ratio(self, frame: np.ndarray, template_name: str) -> float:
        if template_name not in self.config.templates:
            return 0.0
        frame_height, frame_width = frame.shape[:2]
        region = scale_relative_region(self.config.templates[template_name].relative_region, frame_width, frame_height)
        roi = self._crop(frame, region)
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        purple_mask = (
            (hsv[:, :, 0] >= 135)
            & (hsv[:, :, 0] <= 170)
            & (hsv[:, :, 1] > 70)
            & (hsv[:, :, 2] > 70)
        )
        return float(purple_mask.mean())

    def world_minimap_visible(self, frame: np.ndarray) -> tuple[bool, float]:
        frame_height, frame_width = frame.shape[:2]
        region = scale_relative_region(WORLD_MINIMAP_REGION, frame_width, frame_height)
        roi = self._crop(frame, region)
        if roi.size == 0:
            return False, 0.0

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        bright_ratio = float(((hsv[:, :, 1] < 80) & (hsv[:, :, 2] > 150)).mean())

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 60, 180)
        edge_ratio = float((edges > 0).mean())

        bright_threshold = max(0.0001, self.config.detector.world_minimap_bright_ratio_threshold)
        edge_threshold = max(0.0001, self.config.detector.world_minimap_edge_ratio_threshold)
        confidence = min(bright_ratio / bright_threshold, edge_ratio / edge_threshold)
        return confidence >= 1.0, min(confidence, 1.0)

    def assess_abnormal_battle(self, frame: np.ndarray, scores: dict[str, float] | None = None) -> AbnormalBattleAssessment:
        current_scores = scores if scores is not None else self.score_frame(frame)
        capture_red_ratio = self.red_pixel_ratio(frame, "abnormal_capture_locked")
        avatar_purple_ratio = self.purple_pixel_ratio(frame, "abnormal_enemy_avatar")
        return AbnormalBattleAssessment(
            capture_locked=capture_red_ratio >= self.config.detector.abnormal_red_ratio_threshold,
            avatar_abnormal=avatar_purple_ratio >= self.config.detector.abnormal_avatar_purple_ratio_threshold,
            recovery_prompt_visible=self.template_matches("abnormal_recovery_prompt", current_scores),
            capture_red_ratio=capture_red_ratio,
            avatar_purple_ratio=avatar_purple_ratio,
        )

    def assess_abnormal_battle_frames(self, frames: Sequence[np.ndarray]) -> AbnormalBattleAssessment:
        if not frames:
            raise ValueError("frames must not be empty")
        assessments = [self.assess_abnormal_battle(frame) for frame in frames]
        for assessment in assessments:
            if assessment.is_abnormal:
                return assessment
        for assessment in assessments:
            if assessment.recovery_prompt_visible:
                return assessment

        red_threshold = max(0.0001, self.config.detector.abnormal_red_ratio_threshold)
        purple_threshold = max(0.0001, self.config.detector.abnormal_avatar_purple_ratio_threshold)
        return max(
            assessments,
            key=lambda item: min(item.capture_red_ratio / red_threshold, item.avatar_purple_ratio / purple_threshold),
        )

    def locate_template_center(
        self,
        frame: np.ndarray,
        template_name: str,
        search_padding: float = 0.3,
    ) -> tuple[tuple[int, int] | None, float]:
        region, score = self.locate_template_region(frame, template_name, search_padding=search_padding)
        if region is None:
            return None, score
        center_x = region.x + region.width // 2
        center_y = region.y + region.height // 2
        return (center_x, center_y), score

    def locate_template_region(
        self,
        frame: np.ndarray,
        template_name: str,
        search_padding: float = 0.3,
    ) -> tuple[Region | None, float]:
        if template_name not in self.templates:
            return None, -1.0

        loaded = self.templates[template_name]
        frame_height, frame_width = frame.shape[:2]
        target_region = scale_relative_region(loaded.spec.relative_region, frame_width, frame_height)

        expand_x = int(round(target_region.width * search_padding))
        expand_y = int(round(target_region.height * search_padding))
        search_region = Region(
            x=max(0, target_region.x - expand_x),
            y=max(0, target_region.y - expand_y),
            width=min(frame_width, target_region.right + expand_x) - max(0, target_region.x - expand_x),
            height=min(frame_height, target_region.bottom + expand_y) - max(0, target_region.y - expand_y),
        )

        search_roi = self._crop(frame, search_region)
        resized_raw = cv2.resize(
            loaded.raw_image,
            (target_region.width, target_region.height),
            interpolation=cv2.INTER_LINEAR,
        )
        resized_template = self._preprocess(resized_raw)
        processed_search = self._preprocess(search_roi)

        if (
            processed_search.shape[0] < resized_template.shape[0]
            or processed_search.shape[1] < resized_template.shape[1]
        ):
            return None, -1.0

        match = cv2.matchTemplate(processed_search, resized_template, cv2.TM_CCOEFF_NORMED)
        _, max_score, _, max_loc = cv2.minMaxLoc(match)
        if max_score < loaded.spec.threshold:
            return None, float(max_score)

        found_region = Region(
            x=search_region.x + max_loc[0],
            y=search_region.y + max_loc[1],
            width=target_region.width,
            height=target_region.height,
        )
        return found_region, float(max_score)

    def classify_scores(
        self,
        scores: dict[str, float],
        *,
        extra_world_hits: int = 0,
        strong_world_visible: bool = False,
        world_minimap_visible: bool = False,
        world_minimap_score: float = 0.0,
    ) -> FrameAssessment:
        world_hits = self.count_group_hits(scores, "world") + extra_world_hits
        battle_hits = self.count_group_hits(scores, "battle")
        confirm_hits = self.count_group_hits(scores, "confirm")
        handhold_visible, handhold_score = self.handhold_visible(scores)

        if strong_world_visible and battle_hits < 2 and confirm_hits == 0:
            suggested = GameState.WORLD
        elif world_hits >= self.config.detector.min_world_hits and battle_hits < 2 and confirm_hits == 0:
            suggested = GameState.WORLD
        elif battle_hits >= self.config.detector.min_battle_hits:
            suggested = GameState.BATTLE
        elif world_hits >= self.config.detector.min_world_hits:
            suggested = GameState.WORLD
        elif world_hits == 0:
            suggested = GameState.BATTLE_PENDING
        else:
            suggested = GameState.UNKNOWN

        return FrameAssessment(
            suggested_state=suggested,
            scores=scores,
            world_hits=world_hits,
            battle_hits=battle_hits,
            confirm_hits=confirm_hits,
            world_minimap_visible=world_minimap_visible,
            world_minimap_score=world_minimap_score,
            handhold_visible=handhold_visible,
            handhold_score=handhold_score,
        )

    def classify_frame(self, frame: np.ndarray) -> FrameAssessment:
        scores = self.score_frame(frame)
        minimap_visible, minimap_score = self.world_minimap_visible(frame)
        scores["world_top_right_minimap"] = minimap_score
        return self.classify_scores(
            scores,
            extra_world_hits=1 if minimap_visible else 0,
            strong_world_visible=minimap_visible,
            world_minimap_visible=minimap_visible,
            world_minimap_score=minimap_score,
        )

    def classify_frames(self, frames: Sequence[np.ndarray]) -> FrameAssessment:
        if not frames:
            raise ValueError("frames must not be empty")
        if len(frames) == 1:
            return self.classify_frame(frames[0])

        assessments = [self.classify_frame(frame) for frame in frames]
        votes = Counter(assessment.suggested_state for assessment in assessments)
        total_frames = len(assessments)
        battle_votes = votes[GameState.BATTLE]
        world_votes = votes[GameState.WORLD]
        pending_votes = votes[GameState.BATTLE_PENDING]
        handhold_votes = sum(1 for assessment in assessments if assessment.handhold_visible)

        min_battle_votes = min(self.config.monitor.video_battle_min_votes, total_frames)
        min_world_votes = min(self.config.monitor.video_world_min_votes, total_frames)
        pending_min_votes = max(1, (total_frames + 1) // 2)

        if battle_votes >= min_battle_votes:
            suggested = GameState.BATTLE
        elif world_votes >= min_world_votes:
            suggested = GameState.WORLD
        elif pending_votes >= pending_min_votes:
            suggested = GameState.BATTLE_PENDING
        elif world_votes > 0 and battle_votes == 0:
            suggested = GameState.WORLD
        else:
            suggested = assessments[-1].suggested_state

        fused_scores: dict[str, float] = {}
        for assessment in assessments:
            for name, score in assessment.scores.items():
                fused_scores[name] = max(fused_scores.get(name, -1.0), score)
        fused_scores["video_frame_count"] = float(total_frames)
        fused_scores["video_battle_votes"] = float(battle_votes)
        fused_scores["video_world_votes"] = float(world_votes)
        fused_scores["video_pending_votes"] = float(pending_votes)
        fused_scores["video_handhold_votes"] = float(handhold_votes)

        return FrameAssessment(
            suggested_state=suggested,
            scores=fused_scores,
            world_hits=max(assessment.world_hits for assessment in assessments),
            battle_hits=max(assessment.battle_hits for assessment in assessments),
            confirm_hits=max(assessment.confirm_hits for assessment in assessments),
            world_minimap_visible=any(assessment.world_minimap_visible for assessment in assessments),
            world_minimap_score=max(assessment.world_minimap_score for assessment in assessments),
            handhold_visible=any(assessment.handhold_visible for assessment in assessments),
            handhold_score=max(assessment.handhold_score for assessment in assessments),
        )
