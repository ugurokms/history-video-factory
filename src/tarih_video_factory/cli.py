"""Typer command-line interface.

Commands parse arguments, call one pipeline stage and render the result. They contain no
business logic. Output is bilingual: Turkish for the creator, with the technical identifiers
left in English so they match the files on disk.

Every failure exits non-zero with a clear message; unexpected errors are never swallowed.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated

import orjson
import typer

from tarih_video_factory import __version__
from tarih_video_factory.application.container import Container, ProviderChoice
from tarih_video_factory.application.context import ProjectContext
from tarih_video_factory.application.pipeline import Pipeline
from tarih_video_factory.config import Settings, get_settings
from tarih_video_factory.domain.shot import ShotManifest
from tarih_video_factory.exceptions import TarihVideoFactoryError, ValidationError
from tarih_video_factory.logging import configure_logging

__all__ = ["app", "main"]

app = typer.Typer(
    name="tarih-video-factory",
    help=(
        "Türkçe tarih belgeseli senaryosundan zaman kodlu görsel üretim planına giden "
        "deterministik boru hattı."
    ),
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_show_locals=False,
)

SlugArgument = Annotated[str, typer.Argument(help="Proje kısa adı / project slug.")]
ProviderOption = Annotated[
    ProviderChoice,
    typer.Option("--provider", help="Sağlayıcı / provider. Varsayılan: mock (ücretsiz)."),
]
JsonOption = Annotated[
    bool, typer.Option("--json", help="Makine tarafından okunabilir çıktı / machine-readable.")
]
ForceOption = Annotated[
    bool,
    typer.Option(
        "--force",
        help="Yeni bir varlık sürümü oluştur / allocate a new asset version (never overwrites).",
    ),
]
DryRunOption = Annotated[
    bool,
    typer.Option("--dry-run", help="Üretim çağrısı yapma / plan and compile prompts only."),
]


def _settings() -> Settings:
    return get_settings()


def _pipeline(settings: Settings | None = None) -> Pipeline:
    resolved = settings or _settings()
    configure_logging(level=resolved.log_level, console_format=resolved.log_format)
    return Pipeline(Container(resolved))


def _echo(message: str) -> None:
    typer.echo(message)


def _emit(payload: dict[str, object], *, as_json: bool, lines: list[str]) -> None:
    """Print either JSON or human-readable lines."""
    if as_json:
        typer.echo(orjson.dumps(payload, option=orjson.OPT_INDENT_2).decode("utf-8"))
        return
    for line in lines:
        typer.echo(line)


def _load_plan(pipeline: Pipeline, slug: str) -> tuple[ProjectContext, ShotManifest]:
    """Open a project and its latest manifest, or fail with actionable guidance."""
    context = pipeline.projects.open(slug)
    manifest = pipeline.planning.load(context)
    if manifest is None:
        raise ValidationError(
            f"project {slug!r} has no shot manifest yet. Run: tarih-video-factory plan {slug}"
        )
    return context, manifest


def _fail(exc: TarihVideoFactoryError) -> None:
    typer.secho(f"HATA / ERROR [{exc.code}]: {exc}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


# ---------------------------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------------------------


@app.command()
def version() -> None:
    """Sürümü göster / print the version."""
    _echo(f"tarih-video-factory {__version__}")


@app.command()
def init(
    slug: SlugArgument,
    title: Annotated[str | None, typer.Option("--title", help="Proje başlığı / title.")] = None,
    as_json: JsonOption = False,
) -> None:
    """Yeni proje oluştur / create a project workspace and database."""
    pipeline = _pipeline()
    try:
        context = pipeline.init_project(slug, title=title)
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return
    _emit(
        {"slug": context.slug, "root": str(context.layout.root), "status": context.project.status},
        as_json=as_json,
        lines=[
            f"✓ Proje oluşturuldu: {context.slug}",
            f"  Dizin      : {context.layout.root}",
            f"  Yapılandırma: {context.layout.config_dir}",
            f"  Sonraki adım: tarih-video-factory ingest {context.slug} --script <yol>",
        ],
    )


@app.command()
def ingest(
    slug: SlugArgument,
    script: Annotated[Path, typer.Option("--script", help="UTF-8 Türkçe senaryo dosyası.")],
    as_json: JsonOption = False,
) -> None:
    """Senaryoyu içeri al / ingest a UTF-8 Turkish script."""
    pipeline = _pipeline()
    try:
        context = pipeline.projects.open(slug)
        document = pipeline.ingest(context, script)
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return
    _emit(
        {
            "script_hash": document.script_hash,
            "segments": len(document.segments),
            "sections": len(document.sections),
            "words": document.word_count,
        },
        as_json=as_json,
        lines=[
            f"✓ Senaryo alındı: {script}",
            f"  SHA-256  : {document.script_hash}",
            f"  Bölüm    : {len(document.sections)} · Segment: {len(document.segments)}",
            f"  Kelime   : {document.word_count}",
        ],
    )


@app.command()
def plan(
    slug: SlugArgument,
    provider: ProviderOption = ProviderChoice.MOCK,
    force: ForceOption = False,
    as_json: JsonOption = False,
) -> None:
    """Plan üret / produce a validated shot manifest."""
    pipeline = _pipeline()
    try:
        context = pipeline.projects.open(slug)
        _, manifest = pipeline.plan(context, text_provider=provider, force=force)
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return
    _emit(
        {
            "version": manifest.version,
            "shots": len(manifest.shots),
            "total_estimated_duration_ms": manifest.total_estimated_duration_ms,
            "planner": manifest.planner_provider,
        },
        as_json=as_json,
        lines=[
            f"✓ Plan hazır (v{manifest.version}, {manifest.planner_provider})",
            f"  Plan sayısı: {len(manifest.shots)}",
            f"  Toplam süre: {manifest.total_estimated_duration_ms / 1000:.1f} sn (tahmini)",
            f"  Not        : {manifest.editorial_rationale}",
        ],
    )


@app.command(name="compile-prompts")
def compile_prompts(
    slug: SlugArgument,
    provider: ProviderOption = ProviderChoice.MOCK,
    as_json: JsonOption = False,
) -> None:
    """Promptları derle / compile canonical and provider prompts."""
    pipeline = _pipeline()
    try:
        context, manifest = _load_plan(pipeline, slug)
        manifest = pipeline.compile_prompts(context, manifest, image_provider=provider)
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return
    compiled = [shot.id for shot in manifest.ordered_shots if shot.prompt is not None]
    _emit(
        {"compiled": compiled, "skipped": len(manifest.shots) - len(compiled)},
        as_json=as_json,
        lines=[
            f"✓ {len(compiled)} plan için prompt derlendi.",
            f"  Atlanan   : {len(manifest.shots) - len(compiled)} "
            "(arşiv / harita / yeniden kullanım / elle)",
            f"  Dosya     : {context.layout.prompts_dir / 'compiled_prompts.json'}",
        ],
    )


@app.command()
def generate(
    slug: SlugArgument,
    provider: ProviderOption = ProviderChoice.MOCK,
    force: ForceOption = False,
    dry_run: DryRunOption = False,
    as_json: JsonOption = False,
) -> None:
    """Görselleri üret / generate outstanding assets."""
    from uuid import uuid4  # a run id is only needed for this command

    pipeline = _pipeline()
    try:
        context, manifest = _load_plan(pipeline, slug)
        _, outcome = pipeline.generate(
            context,
            manifest,
            image_provider=provider,
            run_id=uuid4(),
            force=force,
            dry_run=dry_run,
        )
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return

    lines = [
        f"✓ Üretim tamamlandı ({provider.value})",
        f"  Üretilen        : {len(outcome.generated)}",
        f"  Önbellekten     : {len(outcome.reused)}",
        f"  Ertelenen       : {len(outcome.deferred)}",
    ]
    if outcome.skipped_dry_run:
        lines.append(f"  Kuru çalıştırma : {len(outcome.skipped_dry_run)} plan atlandı")
    for shot_id, reason in sorted(outcome.deferred.items()):
        lines.append(f"    · {shot_id}: {reason}")
    for shot_id, reason in sorted(outcome.failed.items()):
        lines.append(f"  ✗ {shot_id}: {reason}")

    _emit(
        {
            "generated": outcome.generated,
            "reused": outcome.reused,
            "deferred": outcome.deferred,
            "failed": outcome.failed,
            "dry_run": dry_run,
        },
        as_json=as_json,
        lines=lines,
    )
    if outcome.has_failures:
        raise typer.Exit(code=1)


@app.command()
def qa(slug: SlugArgument, as_json: JsonOption = False) -> None:
    """Teknik QA çalıştır / run technical QA over the delivery assets."""
    from uuid import uuid4  # a run id is only needed for this command

    pipeline = _pipeline()
    try:
        context, manifest = _load_plan(pipeline, slug)
        _, report = pipeline.run_qa(context, manifest, run_id=uuid4())
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return

    lines = [
        f"✓ QA tamamlandı: {report.status.value}",
        f"  Kontrol   : {len(report.results)}",
        f"  Başarısız : {report.failure_count}",
    ]
    lines.extend(
        f"  ✗ {result.shot_id} {result.check_name.value}: {result.message}"
        for result in report.results
        if result.is_blocking
    )
    _emit(
        {
            "status": report.status.value,
            "checks": len(report.results),
            "failures": report.failure_count,
        },
        as_json=as_json,
        lines=lines,
    )
    if report.failure_count:
        raise typer.Exit(code=1)


@app.command()
def review(
    slug: SlugArgument,
    provider: ProviderOption = ProviderChoice.MOCK,
    as_json: JsonOption = False,
) -> None:
    """İnceleme sayfasını oluştur / render the Turkish review page."""
    pipeline = _pipeline()
    try:
        context, manifest = _load_plan(pipeline, slug)
        review_path, decisions_path = pipeline.render_review(
            context, manifest, image_provider=provider
        )
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return
    _emit(
        {"review": review_path, "decisions": decisions_path},
        as_json=as_json,
        lines=[
            "✓ İnceleme sayfası hazır.",
            f"  Sayfa    : {context.layout.root / review_path}",
            f"  Kararlar : {context.layout.root / decisions_path}",
            "  Kararları düzenleyip şunu çalıştırın:",
            f"    tarih-video-factory import-decisions {slug} "
            f"--file {context.layout.root / decisions_path}",
        ],
    )


@app.command(name="import-decisions")
def import_decisions(
    slug: SlugArgument,
    file: Annotated[Path, typer.Option("--file", help="review_decisions.json yolu.")],
    as_json: JsonOption = False,
) -> None:
    """Onay kararlarını içeri al / import and validate review decisions."""
    pipeline = _pipeline()
    try:
        context, manifest = _load_plan(pipeline, slug)
        imported = pipeline.import_decisions(context, manifest, file)
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return
    lines = [f"✓ {imported.count} karar uygulandı, {len(imported.unchanged)} karar değişmedi."]
    lines.extend(
        f"  · {shot_id}: {decision.value}" for shot_id, decision in sorted(imported.applied.items())
    )
    _emit(
        {
            "applied": {k: v.value for k, v in imported.applied.items()},
            "unchanged": imported.unchanged,
        },
        as_json=as_json,
        lines=lines,
    )


@app.command()
def export(slug: SlugArgument, as_json: JsonOption = False) -> None:
    """Kurgu planını dışa aktar / write the manifest, CSV and edit plan."""
    pipeline = _pipeline()
    try:
        context, manifest = _load_plan(pipeline, slug)
        result = pipeline.export(context, manifest)
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return
    _emit(
        {
            "manifest": result.manifest_path,
            "csv": result.csv_path,
            "edit_plan": result.edit_plan_path,
            "prompts": result.prompts_path,
            "entries": result.entry_count,
        },
        as_json=as_json,
        lines=[
            f"✓ {result.entry_count} plan dışa aktarıldı (süreler tahminidir).",
            f"  Manifest  : {context.layout.root / result.manifest_path}",
            f"  CSV       : {context.layout.root / result.csv_path}",
            f"  Kurgu planı: {context.layout.root / result.edit_plan_path}",
        ],
    )


@app.command()
def build(
    slug: SlugArgument,
    text_provider: Annotated[
        ProviderChoice, typer.Option("--text-provider", help="Planlayıcı / planner.")
    ] = ProviderChoice.MOCK,
    image_provider: Annotated[
        ProviderChoice, typer.Option("--image-provider", help="Görsel sağlayıcı / images.")
    ] = ProviderChoice.MOCK,
    script: Annotated[
        Path | None, typer.Option("--script", help="Senaryo dosyası (isteğe bağlı).")
    ] = None,
    force: ForceOption = False,
    dry_run: DryRunOption = False,
    as_json: JsonOption = False,
) -> None:
    """Tüm hattı çalıştır / run the whole vertical slice."""
    pipeline = _pipeline()
    try:
        report = pipeline.build(
            slug,
            text_provider=text_provider,
            image_provider=image_provider,
            script_path=script,
            force=force,
            dry_run=dry_run,
        )
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return

    context = pipeline.projects.open(slug)
    lines = [
        f"✓ Hat tamamlandı: {slug}",
        f"  Çalıştırma  : {report.run_id}",
        f"  Plan sayısı : {report.shot_count}",
        f"  Toplam süre : {report.total_duration_ms / 1000:.1f} sn (tahmini)",
        f"  Üretilen    : {len(report.generation.generated)} · "
        f"Önbellek: {len(report.generation.reused)} · "
        f"Ertelenen: {len(report.generation.deferred)}",
        f"  QA          : {report.qa_status.value} ({report.qa_failures} başarısız)",
    ]
    if report.export is not None:
        lines += [
            "",
            "  Şunları açabilirsiniz:",
            f"    {context.layout.root / report.export.edit_plan_path}",
            f"    {context.layout.root / report.review_path}",
            f"    {context.layout.root / report.export.csv_path}",
        ]
    if report.generation.failed:
        lines.extend(
            f"  ✗ {shot_id}: {reason}"
            for shot_id, reason in sorted(report.generation.failed.items())
        )

    _emit(
        {
            "run_id": str(report.run_id),
            "shots": report.shot_count,
            "generated": report.generation.generated,
            "reused": report.generation.reused,
            "deferred": report.generation.deferred,
            "failed": report.generation.failed,
            "qa_status": report.qa_status.value,
            "review": report.review_path,
            "edit_plan": report.export.edit_plan_path if report.export else None,
            "csv": report.export.csv_path if report.export else None,
        },
        as_json=as_json,
        lines=lines,
    )
    if report.generation.has_failures:
        raise typer.Exit(code=1)


@app.command()
def status(slug: SlugArgument, as_json: JsonOption = False) -> None:
    """Proje durumunu göster / show project state."""
    pipeline = _pipeline()
    try:
        report = pipeline.status(slug)
    except TarihVideoFactoryError as exc:
        _fail(exc)
        return

    lines = [
        f"Proje       : {report.slug} — {report.title}",
        f"Durum       : {report.status.value}",
        f"Manifest    : v{report.manifest_version} · {report.shot_count} plan "
        f"({report.generatable_count} üretilebilir)",
        f"Hazır varlık: {report.ready_assets}",
        f"QA          : {report.qa_status.value}",
        f"Toplam süre : {report.total_duration_ms / 1000:.1f} sn (tahmini)",
    ]
    lines.extend(f"  Onay {name:<28}: {count}" for name, count in sorted(report.approvals.items()))
    if report.last_error_code:
        lines.append(f"Son hata    : [{report.last_error_code}] {report.last_error_message}")

    _emit(
        {
            "slug": report.slug,
            "status": report.status.value,
            "manifest_version": report.manifest_version,
            "shots": report.shot_count,
            "ready_assets": report.ready_assets,
            "qa_status": report.qa_status.value,
            "approvals": report.approvals,
            "last_error_code": report.last_error_code,
        },
        as_json=as_json,
        lines=lines,
    )


def main() -> None:
    """Console-script entry point."""
    try:
        app()
    except TarihVideoFactoryError as exc:  # pragma: no cover - commands handle their own errors
        typer.secho(f"HATA / ERROR [{exc.code}]: {exc}", fg=typer.colors.RED, err=True)
        sys.exit(1)


if __name__ == "__main__":  # pragma: no cover
    main()
