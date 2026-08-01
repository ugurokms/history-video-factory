"""Jinja implementation of the review renderer.

The pages are entirely self-contained — inline CSS, images embedded as data URIs — so that they
work when opened from ``file://`` with no server and no network. There is no JavaScript
framework and no build step.

View models live in :mod:`tarih_video_factory.ports.review_renderer`; this module only knows how
to turn them into HTML.
"""

from __future__ import annotations

from functools import lru_cache

from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

from tarih_video_factory.domain.enums import (
    ApprovalStatus,
    AssetType,
    MotionStrategy,
    QAStatus,
    SourceStrategy,
)
from tarih_video_factory.ports.review_renderer import EditPlanModel, ReviewPageModel

__all__ = ["EDIT_PLAN_TEMPLATE", "REVIEW_TEMPLATE", "StaticReviewRenderer"]

REVIEW_TEMPLATE = "review.html.j2"
EDIT_PLAN_TEMPLATE = "edit_plan.html.j2"


@lru_cache(maxsize=1)
def _environment() -> Environment:
    environment = Environment(
        loader=PackageLoader("tarih_video_factory", "templates"),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=True, default=True),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    environment.filters["tr_approval"] = _tr_approval
    environment.filters["tr_qa"] = _tr_qa
    environment.filters["tr_asset_type"] = _tr_asset_type
    environment.filters["tr_strategy"] = _tr_strategy
    environment.filters["tr_motion"] = _tr_motion
    return environment


class StaticReviewRenderer:
    """Renders the Turkish review page and the edit plan to HTML strings."""

    def render_review(self, model: ReviewPageModel) -> str:
        """Return the complete review page."""
        return _environment().get_template(REVIEW_TEMPLATE).render(page=model)

    def render_edit_plan(self, model: EditPlanModel) -> str:
        """Return the complete edit plan page."""
        return _environment().get_template(EDIT_PLAN_TEMPLATE).render(page=model)


# -- Turkish labels -------------------------------------------------------------------------

_APPROVAL_TR = {
    ApprovalStatus.PENDING: "Beklemede",
    ApprovalStatus.APPROVED: "Onaylandı",
    ApprovalStatus.REJECTED: "Reddedildi",
    ApprovalStatus.REGENERATE: "Yeniden üret",
    ApprovalStatus.MANUAL_REPLACEMENT_REQUIRED: "Elle değiştirilmeli",
}

_QA_TR = {
    QAStatus.PENDING: "Beklemede",
    QAStatus.PASS: "Geçti",
    QAStatus.WARN: "Uyarı",
    QAStatus.FAIL: "Başarısız",
    QAStatus.SKIPPED: "Atlandı",
}

_ASSET_TYPE_TR = {
    AssetType.AI_STILL: "Yapay zekâ görseli",
    AssetType.AI_VIDEO: "Yapay zekâ videosu",
    AssetType.ARCHIVAL_IMAGE: "Arşiv görseli",
    AssetType.ARCHIVAL_DOCUMENT: "Arşiv belgesi",
    AssetType.HISTORICAL_MAP: "Tarihî harita",
    AssetType.GENERATED_MAP: "Çizilmiş harita",
    AssetType.PORTRAIT: "Portre",
    AssetType.TEXT_CARD: "Yazı kartı",
    AssetType.TIMELINE_GRAPHIC: "Zaman çizelgesi grafiği",
    AssetType.REUSE_WITH_CROP: "Yeniden kullanım (kırpma)",
}

_STRATEGY_TR = {
    SourceStrategy.GENERATE: "Üretilecek",
    SourceStrategy.ARCHIVE_SEARCH: "Arşivde aranacak",
    SourceStrategy.MAP_RENDER: "Harita çizilecek",
    SourceStrategy.REUSE: "Yeniden kullanılacak",
    SourceStrategy.MANUAL: "Elle hazırlanacak",
}

_MOTION_TR = {
    MotionStrategy.STATIC: "Sabit",
    MotionStrategy.KEN_BURNS_IN: "Yavaş yakınlaşma",
    MotionStrategy.KEN_BURNS_OUT: "Yavaş uzaklaşma",
    MotionStrategy.PAN_LEFT: "Sola kaydırma",
    MotionStrategy.PAN_RIGHT: "Sağa kaydırma",
    MotionStrategy.PARALLAX: "Paralaks",
    MotionStrategy.AI_VIDEO: "Yapay zekâ videosu",
}


def _tr_approval(value: ApprovalStatus) -> str:
    return _APPROVAL_TR.get(value, value.value)


def _tr_qa(value: QAStatus) -> str:
    return _QA_TR.get(value, value.value)


def _tr_asset_type(value: AssetType) -> str:
    return _ASSET_TYPE_TR.get(value, value.value)


def _tr_strategy(value: SourceStrategy) -> str:
    return _STRATEGY_TR.get(value, value.value)


def _tr_motion(value: MotionStrategy) -> str:
    return _MOTION_TR.get(value, value.value)
