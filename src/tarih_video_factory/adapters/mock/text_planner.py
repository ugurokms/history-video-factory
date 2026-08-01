"""Deterministic offline shot planner.

This adapter exists so that the whole pipeline runs with no API key, no network and no cost —
in tests, in CI and during development. It is a **heuristic**, not an editorial oracle: it
produces a structurally valid, reproducible plan, not a good documentary.

Everything it does is deterministic: the same script and configuration always produce the same
manifest, including the same shot boundaries, classifications and timings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tarih_video_factory.domain.character import CharacterReference, CharacterRegistry
from tarih_video_factory.domain.enums import (
    AssetType,
    MotionStrategy,
    SourceStrategy,
    TransitionType,
    VisualPurpose,
)
from tarih_video_factory.domain.script import ScriptDocument
from tarih_video_factory.domain.shot import (
    CameraSpec,
    CompositionSpec,
    CropSpec,
    HistoricalPeriod,
    LightingSpec,
    Shot,
    ShotManifest,
    VideoGenerationSpec,
    format_shot_id,
)
from tarih_video_factory.domain.timing import (
    NarrationUnit,
    estimate_duration_ms,
    split_sentences,
)
from tarih_video_factory.exceptions import PlanningError
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata
from tarih_video_factory.ports.text_planner import PlannerUsage, ShotPlanRequest, ShotPlanResult

__all__ = ["MockTextPlanner"]

_UPPER_MAP = str.maketrans({"I": "ı", "İ": "i"})


def _tr_lower(text: str) -> str:
    """Lowercase Turkish text correctly (``I -> ı``, ``İ -> i``)."""
    return text.translate(_UPPER_MAP).lower()


def _base(word: str) -> str:
    """Strip a Turkish suffix attached with an apostrophe (``Almanya'nın`` -> ``Almanya``)."""
    return word.split("'")[0].split("’")[0]


_YEAR_RE = re.compile(r"\b(1[0-9]{3}|20[0-9]{2})\b")
_TOKEN_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)
_SENTENCE_BREAK_CHARS = ".!?…"

# Capitalised tokens that are never place names, even mid-sentence.
_PROPER_NOUN_STOPLIST = frozenset(
    {
        "ancak",
        "artık",
        "aynı",
        "bir",
        "birkaç",
        "bunun",
        "burada",
        "çünkü",
        "daha",
        "ertesi",
        "her",
        "işte",
        "kısa",
        "onun",
        "sadece",
        "sonra",
        "tam",
        "yalnızca",
        "yeni",
    }
)


_PRINTING_KEYWORDS = frozenset({"matbaa", "baskı", "basıl", "pres", "dizgi", "harf"})


@dataclass(frozen=True)
class _Rule:
    """A keyword-driven classification rule."""

    name: str
    keywords: frozenset[str]
    asset_type: AssetType
    source_strategy: SourceStrategy
    visual_purpose: VisualPurpose
    requires_human_approval: bool = False
    # The scene year is carried by `historical_period`, so setting templates must not repeat it.
    setting_template: str = "{place}"
    direction_note: str = ""
    constraints: tuple[str, ...] = field(default_factory=tuple)


# Order matters: the first matching rule wins.
_RULES: tuple[_Rule, ...] = (
    _Rule(
        name="map",
        keywords=frozenset(
            {"harita", "avrupa", "toprak", "sınır", "coğraf", "kıta", "bölge", "yayıl"}
        ),
        asset_type=AssetType.HISTORICAL_MAP,
        source_strategy=SourceStrategy.MAP_RENDER,
        visual_purpose=VisualPurpose.GEOGRAPHIC_CONTEXT,
        requires_human_approval=True,
        setting_template="historical map of {place}",
        direction_note=(
            "Visual direction: deterministic map render. Borders, routes and labels must come "
            "from a cited historical atlas, never from a generative model."
        ),
        constraints=("no modern political borders", "no modern country names"),
    ),
    _Rule(
        name="document",
        keywords=frozenset(
            {"belge", "endüljans", "ferman", "mektup", "tez", "bildiri", "sertifika", "kâğıt"}
        ),
        asset_type=AssetType.ARCHIVAL_DOCUMENT,
        source_strategy=SourceStrategy.ARCHIVE_SEARCH,
        visual_purpose=VisualPurpose.DOCUMENT_EVIDENCE,
        requires_human_approval=True,
        setting_template="an archival document from {place}",
        direction_note=(
            "Visual direction: locate a genuine period document in a public institutional "
            "collection. Document wording must never be invented or generated."
        ),
        constraints=("no invented document text", "no fabricated manuscript wording"),
    ),
    _Rule(
        name="printing_press",
        keywords=_PRINTING_KEYWORDS,
        asset_type=AssetType.AI_STILL,
        source_strategy=SourceStrategy.GENERATE,
        visual_purpose=VisualPurpose.EVENT_DEPICTION,
        setting_template="a printing workshop in {place}",
        direction_note="Visual direction: wooden hand press, ink balls, freshly printed sheets.",
        constraints=("period-correct wooden hand press", "no industrial machinery"),
    ),
    _Rule(
        name="crowd",
        keywords=frozenset({"halk", "kalabalık", "meydan", "köylü", "cemaat", "insanlar", "yığın"}),
        asset_type=AssetType.AI_STILL,
        source_strategy=SourceStrategy.GENERATE,
        visual_purpose=VisualPurpose.ATMOSPHERE,
        setting_template="a crowded town square in {place}",
        direction_note="Visual direction: townspeople in period dress, readable silhouettes.",
        constraints=("period-correct commoner clothing",),
    ),
    _Rule(
        name="church",
        keywords=frozenset({"kilise", "papa", "rahip", "keşiş", "manastır", "katedral", "günah"}),
        asset_type=AssetType.AI_STILL,
        source_strategy=SourceStrategy.GENERATE,
        visual_purpose=VisualPurpose.EVENT_DEPICTION,
        setting_template="the interior of a stone church in {place}",
        direction_note="Visual direction: stone interior, candlelight, restrained ornament.",
        constraints=("period-correct ecclesiastical vestments",),
    ),
)

_DEFAULT_RULE = _Rule(
    name="scene",
    keywords=frozenset(),
    asset_type=AssetType.AI_STILL,
    source_strategy=SourceStrategy.GENERATE,
    visual_purpose=VisualPurpose.ESTABLISHING,
    setting_template="{place}",
    direction_note="Visual direction: establishing wide view supporting the narration.",
)

_CHARACTER_RULE = _Rule(
    name="character",
    keywords=frozenset(),
    asset_type=AssetType.PORTRAIT,
    source_strategy=SourceStrategy.GENERATE,
    visual_purpose=VisualPurpose.CHARACTER_FOCUS,
    setting_template="{place}",
    direction_note="Visual direction: identity and period clothing come from the registry.",
)


class MockTextPlanner:
    """Offline planner used by default everywhere."""

    def __init__(self) -> None:
        self._metadata = ProviderMetadata(
            name="mock",
            model=None,
            version="1",
            requires_credentials=False,
            is_billable=False,
        )

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the provider identity."""
        return self._metadata

    def health_check(self) -> ProviderHealth:
        """Always healthy — nothing external is contacted."""
        return ProviderHealth(healthy=True, detail="mock planner needs no credentials")

    def plan(self, request: ShotPlanRequest) -> ShotPlanResult:
        """Produce a deterministic shot manifest for the request."""
        units = self._narration_units(request)
        if not units:
            raise PlanningError("the script contains no narratable paragraphs")

        groups = self._pack(units, request)
        character_words = self._character_words(request)
        default_year, default_place = self._document_context(request.script, character_words)

        shots: list[Shot] = []
        cursor_ms = 0
        for index, group in enumerate(groups, start=1):
            shot = self._build_shot(
                sequence_number=index,
                group=group,
                request=request,
                start_ms=cursor_ms,
                default_year=default_year,
                default_place=default_place,
                character_words=character_words,
                is_last=index == len(groups),
            )
            cursor_ms = shot.estimated_end_ms
            shots.append(shot)

        self._apply_reuse(shots, request)
        self._apply_motion(shots, request)

        manifest = ShotManifest(
            project_id=request.project_id,
            version=request.manifest_version,
            script_hash=request.script.script_hash,
            channel_config_hash=request.channel_config_hash,
            character_registry_hash=request.character_registry_hash,
            planner_provider="mock",
            planner_model=None,
            editorial_rationale=self._rationale(shots),
            shots=shots,
        )
        return ShotPlanResult(manifest=manifest.revalidate(), usage=PlannerUsage(attempts=1))

    # -- narration ---------------------------------------------------------------------------

    def _narration_units(self, request: ShotPlanRequest) -> list[NarrationUnit]:
        wpm = request.channel.video.estimated_words_per_minute
        units: list[NarrationUnit] = []
        paragraphs = request.script.narration_segments
        for segment in paragraphs:
            sentences = split_sentences(segment.text, offset=segment.char_start)
            for position, (text, start, end) in enumerate(sentences):
                ends_paragraph = position == len(sentences) - 1
                units.append(
                    NarrationUnit(
                        segment_id=segment.id,
                        text=text,
                        char_start=start,
                        char_end=end,
                        duration_ms=estimate_duration_ms(
                            text, words_per_minute=wpm, ends_paragraph=ends_paragraph
                        ),
                        ends_paragraph=ends_paragraph,
                    )
                )
        return units

    @staticmethod
    def _pack(units: list[NarrationUnit], request: ShotPlanRequest) -> list[list[NarrationUnit]]:
        """Group sentences into shots using the cadence window as a packing guide.

        Durations are never clamped: a shot's duration is exactly the sum of its sentences, so
        the manifest total always equals the script total.
        """
        target_ms = int(request.target_shot_seconds * 1000)
        max_ms = int(request.max_shot_seconds * 1000)
        min_ms = int(request.min_shot_seconds * 1000)

        groups: list[list[NarrationUnit]] = []
        current: list[NarrationUnit] = []
        current_ms = 0

        for unit in units:
            would_be = current_ms + unit.duration_ms
            if current and (would_be > max_ms or current_ms >= target_ms):
                groups.append(current)
                current, current_ms = [], 0
            current.append(unit)
            current_ms += unit.duration_ms
            if unit.ends_paragraph and current_ms >= min_ms:
                groups.append(current)
                current, current_ms = [], 0

        if current:
            groups.append(current)

        # A trailing fragment shorter than the floor is merged back rather than shipped alone.
        if len(groups) > 1 and sum(u.duration_ms for u in groups[-1]) < min_ms:
            tail = groups.pop()
            groups[-1].extend(tail)

        while len(groups) > request.max_shots:
            tail = groups.pop()
            groups[-1].extend(tail)

        return groups

    # -- classification ----------------------------------------------------------------------

    @staticmethod
    def _document_context(script: ScriptDocument, exclude: frozenset[str]) -> tuple[int, str]:
        """Return the fallback year and place for shots whose own text names neither.

        Only narration is scanned. A Markdown heading such as "# Reform'un Başlangıcı" is
        structure, not a location, and using it produced a project-wide place called
        "Reform Başlangıcı".
        """
        narration = "\n\n".join(segment.text for segment in script.narration_segments)
        years = [int(match) for match in _YEAR_RE.findall(narration)]
        year = min(years) if years else 1500
        places = MockTextPlanner._place_phrases(narration, exclude=exclude)
        return year, places[0] if places else "unspecified location"

    @staticmethod
    def _place_phrases(text: str, *, exclude: frozenset[str]) -> list[str]:
        """Extract likely place names from Turkish prose.

        Turkish capitalises the first word of every sentence, so capitalisation alone is not
        evidence of a proper noun — that is what turned "Pazar yerlerinde…" into a place called
        "Pazar". A sentence-initial token therefore only counts when the token after it is also
        capitalised ("Wittenberg Üniversitesi"), and consecutive capitalised tokens are joined
        into one phrase. Character names are excluded: a person is not a location.
        """
        tokens = list(_TOKEN_RE.finditer(text))
        if not tokens:
            return []

        sentence_starts = {0}
        for index in range(1, len(tokens)):
            between = text[tokens[index - 1].end() : tokens[index].start()]
            if any(char in between for char in _SENTENCE_BREAK_CHARS):
                sentence_starts.add(index)

        def is_capitalised(word: str) -> bool:
            head = word[:1]
            return bool(head) and head != _tr_lower(head)

        def is_candidate(index: int) -> bool:
            word = tokens[index].group(0)
            if not is_capitalised(word):
                return False
            base = _base(word)
            return not (_tr_lower(base) in _PROPER_NOUN_STOPLIST or _tr_lower(base) in exclude)

        phrases: list[str] = []
        current: list[str] = []
        for index, token in enumerate(tokens):
            accepted = is_candidate(index)
            if accepted and index in sentence_starts and not current:
                # Sentence-initial capitalisation needs corroboration from the next token.
                accepted = index + 1 < len(tokens) and is_candidate(index + 1)
            if accepted:
                current.append(_base(token.group(0)))
                continue
            if current:
                phrase = " ".join(current)
                if phrase not in phrases:
                    phrases.append(phrase)
                current = []
        if current:
            phrase = " ".join(current)
            if phrase not in phrases:
                phrases.append(phrase)
        return phrases

    @staticmethod
    def _match_rule(text: str) -> _Rule | None:
        lowered = _tr_lower(text)
        for rule in _RULES:
            if any(keyword in lowered for keyword in rule.keywords):
                return rule
        return None

    @staticmethod
    def _match_characters(text: str, registry: CharacterRegistry) -> list[CharacterReference]:
        lowered = _tr_lower(text)
        matched: list[CharacterReference] = []
        for character in registry.characters:
            names = [character.display_name, *character.display_name.split()]
            if any(len(name) > 3 and _tr_lower(name) in lowered for name in names):
                matched.append(character)
        return matched

    def _build_shot(  # a shot needs all of its context at once
        self,
        *,
        sequence_number: int,
        group: list[NarrationUnit],
        request: ShotPlanRequest,
        start_ms: int,
        default_year: int,
        default_place: str,
        character_words: frozenset[str],
        is_last: bool,
    ) -> Shot:
        char_start = min(unit.char_start for unit in group)
        char_end = max(unit.char_end for unit in group)
        narration = request.script.normalized_text[char_start:char_end].strip()
        duration_ms = sum(unit.duration_ms for unit in group)

        characters = self._match_characters(narration, request.characters)
        rule = self._match_rule(narration)
        if rule is None:
            rule = _CHARACTER_RULE if characters else _DEFAULT_RULE
        rule = self._apply_planning_flags(rule, request)

        year = self._scene_year(narration, default_year)
        place = self._scene_place(narration, default_place, character_words)
        period = HistoricalPeriod(
            label=f"{year}, {place}", year_start=year, year_end=year, region=place
        )

        constraints = [*rule.constraints]
        if request.channel.historical_rules.use_period_appropriate_clothing:
            constraints.append(f"period-appropriate clothing for {year}")
        for character in characters:
            variant = character.variant_for_year(year)
            if variant is not None:
                constraints.append(f"{character.display_name}: {variant.clothing}")

        focal = min(
            request.channel.visual_style.max_primary_focal_elements,
            max(1, len(characters) or 1),
        )
        notes = [rule.direction_note] if rule.direction_note else []
        notes.append(
            "Interpretation by the planner. Visual direction only — not a historical claim."
        )

        return Shot(
            id=format_shot_id(sequence_number),
            sequence_number=sequence_number,
            script_segment_ids=list(dict.fromkeys(unit.segment_id for unit in group)),
            narration_text=narration,
            script_char_start=char_start,
            script_char_end=char_end,
            estimated_start_ms=start_ms,
            estimated_end_ms=start_ms + duration_ms,
            estimated_duration_ms=duration_ms,
            visual_purpose=(
                VisualPurpose.ESTABLISHING
                if sequence_number == 1
                else VisualPurpose.CONSEQUENCE
                if is_last
                else rule.visual_purpose
            ),
            asset_type=rule.asset_type,
            source_strategy=rule.source_strategy,
            characters=[character.id for character in characters],
            setting=rule.setting_template.format(place=place, year=year),
            historical_period=period,
            historical_constraints=constraints,
            composition=CompositionSpec(
                framing="centred subject with clear negative space",
                depth="foreground detail, readable midground, softened background",
                primary_focal_elements=focal,
            ),
            camera=CameraSpec(
                shot_size="close-up" if rule.asset_type is AssetType.PORTRAIT else "medium wide",
                angle="eye level",
                lens="50mm" if rule.asset_type is AssetType.PORTRAIT else "35mm",
            ),
            lighting=LightingSpec(
                key="single directional key light",
                mood="solemn",
                palette_hints=[
                    *request.channel.visual_style.palette.shadows,
                    *request.channel.visual_style.palette.highlights,
                ],
            ),
            channel_style_tags=request.channel.style_tags,
            visual_direction_notes=notes,
            requires_human_approval=rule.requires_human_approval,
            transition_in=(TransitionType.FADE_IN if sequence_number == 1 else TransitionType.CUT),
            transition_out=(TransitionType.FADE_OUT if is_last else TransitionType.CUT),
        )

    @staticmethod
    def _apply_planning_flags(rule: _Rule, request: ShotPlanRequest) -> _Rule:
        """Downgrade a rule when the channel configuration disallows its strategy."""
        planning = request.channel.planning
        if (
            rule.source_strategy is SourceStrategy.ARCHIVE_SEARCH
            and not planning.allow_archive_search
        ):
            return _DEFAULT_RULE
        if rule.source_strategy is SourceStrategy.MAP_RENDER and not planning.allow_map_render:
            return _DEFAULT_RULE
        return rule

    @staticmethod
    def _scene_year(narration: str, fallback: int) -> int:
        years = [int(match) for match in _YEAR_RE.findall(narration)]
        return years[0] if years else fallback

    @staticmethod
    def _scene_place(narration: str, fallback: str, character_words: frozenset[str]) -> str:
        phrases = MockTextPlanner._place_phrases(narration, exclude=character_words)
        return phrases[0] if phrases else fallback

    @staticmethod
    def _character_words(request: ShotPlanRequest) -> frozenset[str]:
        """Return every word of every registered character name, lowercased.

        Used to keep people out of place detection.
        """
        words: set[str] = set()
        for character in request.characters.characters:
            for part in character.display_name.split():
                words.add(_tr_lower(_base(part)))
        return frozenset(words)

    # -- post-passes ---------------------------------------------------------------------------

    @staticmethod
    def _apply_reuse(shots: list[Shot], request: ShotPlanRequest) -> None:
        """Mark a repeated single-character beat as a crop of the earlier shot.

        Re-photographing the same person for a two-second callback wastes a generation; a
        different crop of the existing image reads better and costs nothing.
        """
        if not request.channel.planning.allow_reuse_with_crop:
            return
        target_ms = int(request.target_shot_seconds * 1000)
        first_seen: dict[str, str] = {}
        for shot in shots:
            if shot.source_strategy is not SourceStrategy.GENERATE or len(shot.characters) != 1:
                continue
            key = shot.characters[0]
            if key not in first_seen:
                first_seen[key] = shot.id
                continue
            if shot.estimated_duration_ms > target_ms:
                continue
            shot.source_strategy = SourceStrategy.REUSE
            shot.asset_type = AssetType.REUSE_WITH_CROP
            shot.reuse_of_shot_id = first_seen[key]
            shot.reuse_crop = CropSpec(x=0.15, y=0.10, width=0.70, height=0.70)
            shot.visual_purpose = VisualPurpose.DETAIL_INSERT
            shot.visual_direction_notes.append(
                f"Visual direction: reuse {first_seen[key]} with a tighter crop instead of "
                "generating a near-duplicate image."
            )

    @staticmethod
    def _apply_motion(shots: list[Shot], request: ShotPlanRequest) -> None:
        """Assign motion, recommending real video only where motion carries meaning."""
        video_assigned = False
        for shot in shots:
            if shot.source_strategy is SourceStrategy.MAP_RENDER:
                shot.motion_strategy = MotionStrategy.STATIC
                shot.transition_in = TransitionType.CROSS_DISSOLVE
                continue
            if shot.source_strategy is SourceStrategy.ARCHIVE_SEARCH:
                shot.motion_strategy = MotionStrategy.KEN_BURNS_IN
                shot.transition_in = TransitionType.CROSS_DISSOLVE
                continue

            lowered = _tr_lower(shot.narration_text)
            is_machinery = any(keyword in lowered for keyword in _PRINTING_KEYWORDS)
            if (
                request.channel.planning.allow_ai_video
                and not video_assigned
                and is_machinery
                and shot.source_strategy is SourceStrategy.GENERATE
                and shot.estimated_duration_ms >= int(request.min_shot_seconds * 1000)
            ):
                shot.motion_strategy = MotionStrategy.AI_VIDEO
                shot.video_generation = VideoGenerationSpec(
                    motion_description=(
                        "the press bar swings down, the platen presses the sheet, ink glistens"
                    ),
                    duration_seconds=min(shot.estimated_duration_seconds, 6.0),
                    source_asset_hint=shot.id,
                    justification=(
                        "The repeating mechanical action is the point of the beat; a still "
                        "cannot convey the speed the narration describes."
                    ),
                )
                video_assigned = True
                continue

            shot.motion_strategy = (
                MotionStrategy.KEN_BURNS_IN,
                MotionStrategy.PAN_RIGHT,
                MotionStrategy.KEN_BURNS_OUT,
            )[shot.sequence_number % 3]

    @staticmethod
    def _rationale(shots: list[Shot]) -> str:
        counts: dict[SourceStrategy, int] = {}
        for shot in shots:
            counts[shot.source_strategy] = counts.get(shot.source_strategy, 0) + 1
        parts = [f"{len(shots)} plan"]
        labels = {
            SourceStrategy.GENERATE: "üretilecek görsel",
            SourceStrategy.ARCHIVE_SEARCH: "arşiv belgesi araştırması",
            SourceStrategy.MAP_RENDER: "harita çizimi",
            SourceStrategy.REUSE: "yeniden kullanım (kırpma)",
            SourceStrategy.MANUAL: "elle hazırlanacak görsel",
        }
        parts.extend(
            f"{count} {labels[strategy]}"
            for strategy, count in sorted(counts.items(), key=lambda item: item[0].value)
        )
        return (
            ", ".join(parts)
            + ". Anlatı kronolojisi korundu; her plan senaryodaki tam cümlelere bağlandı. "
            + "Süreler tahminidir."
        )
