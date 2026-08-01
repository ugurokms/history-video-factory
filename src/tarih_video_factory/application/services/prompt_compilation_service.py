"""Prompt compilation.

The planner produces structured *visual intent*; this service turns that intent into prompt
text. Keeping the two apart means channel style rules stay enforceable and testable, prompt
hashes stay stable, and switching image providers never requires re-running the planner.

Compilation is deterministic: the same shot plus the same configuration always produce the same
canonical prompt and therefore the same hash, which is what makes generation caching safe.
"""

from __future__ import annotations

from tarih_video_factory.application.context import ProjectContext
from tarih_video_factory.domain.channel import ChannelConfig
from tarih_video_factory.domain.character import CharacterReference
from tarih_video_factory.domain.enums import ApprovalStatus, AssetType
from tarih_video_factory.domain.shot import (
    CURRENT_PROMPT_VERSION,
    CompiledPrompt,
    Shot,
    ShotManifest,
    compute_prompt_hash,
)
from tarih_video_factory.exceptions import PromptCompilationError
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.image_provider import ImageProviderCapabilities
from tarih_video_factory.prompts import render_prompt_template

__all__ = ["PromptCompilationService"]

_log = get_logger(__name__)

# Asset types whose whole point is legible typography or reproduced writing. Adding "no text"
# to these would contradict the requested scene.
_TEXT_BEARING_TYPES = frozenset(
    {
        AssetType.TEXT_CARD,
        AssetType.ARCHIVAL_DOCUMENT,
        AssetType.TIMELINE_GRAPHIC,
        AssetType.HISTORICAL_MAP,
        AssetType.GENERATED_MAP,
    }
)

# Noun phrases: the template joins them to the setting with a colon, so they must not end in a
# preposition (the setting text usually supplies its own).
_PURPOSE_SENTENCES = {
    "ESTABLISHING": "Establishing wide view",
    "CHARACTER_FOCUS": "Character-focused depiction",
    "EVENT_DEPICTION": "Depiction of the described event",
    "DOCUMENT_EVIDENCE": "Close study of a period document",
    "GEOGRAPHIC_CONTEXT": "Geographic context view",
    "ATMOSPHERE": "Atmospheric view",
    "DETAIL_INSERT": "Tight detail insert",
    "CONSEQUENCE": "Aftermath view",
    "TRANSITION_BEAT": "Quiet transitional view",
}


class PromptCompilationService:
    """Compiles canonical and provider-specific prompts for every generatable shot."""

    def compile_manifest(
        self,
        context: ProjectContext,
        manifest: ShotManifest,
        *,
        capabilities: ImageProviderCapabilities,
        target_provider: str,
    ) -> ShotManifest:
        """Attach a compiled prompt to every shot the image provider may be called for.

        Shots resolved by archive search, map rendering, reuse or manual work deliberately get
        no prompt: they must never be sent to a generative model.
        """
        compiled = 0
        for shot in manifest.ordered_shots:
            if not shot.is_generatable:
                shot.prompt = None
                shot.negative_constraints = []
                continue
            self.compile_shot(
                context, shot, capabilities=capabilities, target_provider=target_provider
            )
            compiled += 1

        _log.info(
            "prompts.compiled",
            project_id=context.project.id,
            compiled=compiled,
            skipped=len(manifest.shots) - compiled,
            provider=target_provider,
            prompt_version=CURRENT_PROMPT_VERSION,
        )
        return manifest.revalidate()

    def compile_shot(
        self,
        context: ProjectContext,
        shot: Shot,
        *,
        capabilities: ImageProviderCapabilities,
        target_provider: str,
    ) -> CompiledPrompt:
        """Compile one shot's prompt and attach it.

        Raises:
            PromptCompilationError: when a referenced character has no variant covering the
                scene year, or is unknown to the registry.
        """
        channel = context.channel
        characters = self._resolve_characters(context, shot)

        negatives = self._negative_constraints(channel, shot, characters)
        references = self._reference_paths(shot, characters, capabilities)
        canonical = self._render_canonical(channel, shot, characters)
        provider_prompt = self._render_provider(canonical, negatives, capabilities)

        prompt = CompiledPrompt(
            canonical_prompt=canonical,
            provider_prompt=provider_prompt,
            negative_constraints=negatives,
            reference_image_paths=references,
            prompt_version=CURRENT_PROMPT_VERSION,
            prompt_hash=compute_prompt_hash(
                prompt_version=CURRENT_PROMPT_VERSION,
                canonical_prompt=canonical,
                negative_constraints=negatives,
                reference_image_paths=references,
            ),
            target_provider=target_provider,
        )
        shot.prompt = prompt
        shot.negative_constraints = negatives
        if any(c.approval_status is not ApprovalStatus.APPROVED for c in characters):
            shot.requires_human_approval = True
        return prompt

    # -- pieces ----------------------------------------------------------------------------------

    @staticmethod
    def _resolve_characters(context: ProjectContext, shot: Shot) -> list[CharacterReference]:
        resolved: list[CharacterReference] = []
        for character_id in shot.characters:
            character = context.characters.get(character_id)
            if character is None:
                raise PromptCompilationError(
                    f"{shot.id}: character {character_id!r} is not in the registry"
                )
            resolved.append(character)
        return resolved

    def _render_canonical(
        self, channel: ChannelConfig, shot: Shot, characters: list[CharacterReference]
    ) -> str:
        style = channel.visual_style
        composition = channel.composition
        subjects = self._subject_clause(channel, shot, characters)

        return render_prompt_template(
            "image_prompt_system.md",
            purpose_sentence=_PURPOSE_SENTENCES.get(shot.visual_purpose.value, "View"),
            setting=shot.setting,
            period_year_label=_period_year_label(shot),
            style_description=" ".join(style.description.split())
            or "Cinematic historical realism.",
            contrast=style.contrast,
            texture=style.texture,
            shadow_palette=", ".join(style.palette.shadows),
            highlight_palette=", ".join(style.palette.highlights),
            composition_framing=shot.composition.framing,
            composition_depth=shot.composition.depth,
            primary_focal_elements=min(
                shot.composition.primary_focal_elements, style.max_primary_focal_elements
            ),
            edge_safe_margin_percent=composition.edge_safe_margin_percent,
            clear_silhouettes=composition.clear_silhouettes,
            avoid_crowded_compositions=composition.avoid_crowded_compositions,
            face_readability_priority=composition.face_readability_priority,
            mobile_readability=style.mobile_readability,
            camera_shot_size=shot.camera.shot_size,
            camera_angle=shot.camera.angle,
            camera_lens=shot.camera.lens,
            camera_depth_of_field=shot.camera.depth_of_field,
            lighting_key=shot.lighting.key,
            lighting_mood=shot.lighting.mood,
            lighting_time_of_day=shot.lighting.time_of_day,
            subjects=subjects,
            historical_constraints="; ".join(dict.fromkeys(shot.historical_constraints)),
            on_screen_text=shot.on_screen_text,
        )

    def _subject_clause(
        self, channel: ChannelConfig, shot: Shot, characters: list[CharacterReference]
    ) -> str:
        """Describe the named figures, with period-correct clothing and age for the scene year."""
        if not characters:
            return ""
        year = shot.historical_period.year_start
        parts: list[str] = []
        for character in characters:
            # Proper nouns are never translated — the model must render this exact person.
            fragment = character.display_name
            variant = character.variant_for_year(year)
            if variant is None and character.variants:
                raise PromptCompilationError(
                    f"{shot.id}: no appearance variant for {character.display_name} in {year}. "
                    f"Defined ranges: {character.variant_ranges}"
                )
            if variant is not None and channel.historical_rules.use_period_appropriate_clothing:
                fragment += f", wearing {variant.clothing}"
            if channel.historical_rules.preserve_character_age_by_date:
                age = character.age_in_year(year)
                if age is not None:
                    fragment += f", approximately {age} years old in {year}"
            if variant is not None and variant.age_guidance:
                fragment += f" ({variant.age_guidance})"
            if character.facial_traits and channel.historical_rules.preserve_character_identity:
                fragment += f"; recognisable features: {', '.join(character.facial_traits)}"
            parts.append(fragment)
        return ". ".join(parts) + "."

    @staticmethod
    def _negative_constraints(
        channel: ChannelConfig, shot: Shot, characters: list[CharacterReference]
    ) -> list[str]:
        """Assemble prohibitions, omitting any that would contradict the requested scene."""
        style = channel.visual_style
        negatives: list[str] = []

        if not style.modern_objects_allowed:
            negatives += ["no modern objects", "no anachronistic technology", "no modern clothing"]
        if not style.modern_flags_allowed:
            negatives.append("no modern national flags")
        if not style.modern_borders_allowed:
            negatives.append("no modern political borders")
        if not style.watermark_allowed:
            negatives += ["no watermark", "no logo", "no signature"]
        if not style.collage_allowed:
            negatives += ["no collage layout", "no split screen", "no picture-in-picture"]

        negatives += ["no duplicated figures", "no modern architecture"]

        wants_text = shot.on_screen_text is not None or shot.asset_type in _TEXT_BEARING_TYPES
        if not style.accidental_text_allowed and not wants_text:
            negatives += ["no text", "no lettering", "no captions", "no garbled writing"]

        if (
            channel.historical_rules.do_not_invent_document_text
            and shot.asset_type is AssetType.ARCHIVAL_DOCUMENT
        ):
            negatives += ["no invented document text", "no fabricated manuscript wording"]

        for character in characters:
            negatives.extend(f"no {trait}" for trait in character.prohibited_traits)

        # Sorted and de-duplicated so the prompt hash cannot depend on assembly order.
        return sorted(set(negatives))

    @staticmethod
    def _reference_paths(
        shot: Shot,
        characters: list[CharacterReference],
        capabilities: ImageProviderCapabilities,
    ) -> list[str]:
        """Collect character reference images, respecting the provider's limit.

        Files are not required to exist at compile time; a real provider validates them at call
        time. This keeps mock mode usable without any reference artwork.
        """
        if not capabilities.supports_reference_images:
            return []
        year = shot.historical_period.year_start
        paths: list[str] = []
        for character in characters:
            variant = character.variant_for_year(year)
            candidate = (
                variant.reference_path
                if variant is not None and variant.reference_path
                else character.primary_reference_path
            )
            if candidate and candidate not in paths:
                paths.append(candidate)
        return sorted(paths[: capabilities.max_reference_images])

    @staticmethod
    def _render_provider(
        canonical: str, negatives: list[str], capabilities: ImageProviderCapabilities
    ) -> str:
        """Render the provider-specific prompt.

        Providers without a dedicated negative-prompt field get the prohibitions appended as an
        explicit "Avoid" clause, which is the only way to express them in a single text field.
        """
        if capabilities.supports_negative_prompt or not negatives:
            return canonical
        return f"{canonical}\n\nAvoid: {'; '.join(negatives)}."


def _period_year_label(shot: Shot) -> str:
    """Return just the year (or year range).

    The place already appears in ``setting``; repeating it via the full period label produced
    prompts like "Wittenberg, 1517, 1517, Wittenberg".
    """
    period = shot.historical_period
    if period.year_start == period.year_end:
        return str(period.year_start)
    return f"{period.year_start}-{period.year_end}"
