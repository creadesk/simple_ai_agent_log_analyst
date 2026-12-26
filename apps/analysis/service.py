import logging
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from apps.documents.models import DocumentChunk
from apps.logs.models import LogEvent
from apps.ingestion.models import FileAsset
from apps.infrastructure.models import Relationship
from apps.knowledge.models import VectorRecord
from services.embeddings import cosine_similarity, get_embedding_provider
from .masking import mask_sensitive_text
from .models import (
    AnalysisCitation, AnalysisCorrelationGroup, AnalysisCorrelationMember,
    AnalysisFinding, AnalysisRun, Hypothesis,
)
from .providers import get_provider

logger = logging.getLogger(__name__)
MAX_SOURCES = 200
MAX_VECTOR_CANDIDATES = 5000
MAX_RETRIEVED_SOURCES = 60
MAX_CORRELATION_EVENTS = 5000
CORRELATION_WINDOW_SECONDS = 300
SOURCE_REF_RE = re.compile(r"^([0-9a-f-]{36})\|(log_line|document_chunk)\|([0-9]+)$", re.I)


def _source_record(asset, source_kind, locator, text, severity="", timestamp=None, similarity=None):
    return {
        "ref": f"{asset.id}|{source_kind}|{locator}", "asset_id": str(asset.id),
        "source_kind": source_kind, "locator": str(locator), "severity": severity,
        "timestamp": timestamp.isoformat() if timestamp else None,
        "component": asset.component.name if asset.component_id else None,
        "text": text, "similarity": similarity,
    }


def _fallback_sources(run):
    sources = []
    assets = list(run.files.filter(status=FileAsset.Status.COMPLETED).select_related("component").order_by("uploaded_at"))
    for asset in assets:
        remaining = MAX_SOURCES - len(sources)
        if remaining <= 0:
            break
        if asset.kind == FileAsset.Kind.LOG:
            rows = LogEvent.objects.filter(asset=asset).order_by("line_number")[:remaining]
            sources.extend(_source_record(asset, "log_line", row.line_number, row.message, row.severity, row.timestamp) for row in rows)
        else:
            rows = DocumentChunk.objects.filter(asset=asset).order_by("chunk_index")[:remaining]
            sources.extend(_source_record(asset, "document_chunk", row.chunk_index, row.content) for row in rows)
    return sources


def _normalized_issue_text(text):
    return re.sub(r"^\d{4}-\d{2}-\d{2}[T ][^\s]+\s+", "", text or "").strip()


def _clip_sources(sources, max_chars):
    clipped = []
    used = 0
    for source in sources:
        if len(clipped) >= MAX_SOURCES or used >= max_chars:
            break
        item = dict(source)
        text_limit = min(4000, max_chars - used)
        item["text"] = item["text"][:text_limit]
        used += len(item["text"])
        clipped.append(item)
    return clipped


def _incident_focused_sources(run, sources, max_chars):
    issue_filter = Q(severity__in=["WARN", "WARNING", "ERROR", "FATAL", "CRITICAL"])
    for term in ("error", "fatal", "critical", "warn", "timeout", "exhaustion", "exhausted", "unavailable", "connection lost", "commitfailed", "failure", "failed", "503", "504"):
        issue_filter |= Q(message__icontains=term)
    priority_rows = list(LogEvent.objects.filter(
        asset__in=run.files.all(),
    ).filter(issue_filter).select_related("asset", "asset__component").order_by("timestamp", "asset_id", "line_number")[:MAX_CORRELATION_EVENTS])
    issue_groups = {}
    for row in priority_rows:
        key = (row.asset.component_id, (row.severity or "").upper(), _normalized_issue_text(row.message))
        issue_groups.setdefault(key, []).append(row)

    priority_sources = []
    priority_representatives = []
    for rows in issue_groups.values():
        representative_rows = [rows[0]]
        if len(rows) > 2:
            representative_rows.append(rows[len(rows) // 2])
        if len(rows) > 1:
            representative_rows.append(rows[-1])
        representative_ids = {row.pk for row in representative_rows}
        representative_rows = [row for row in rows if row.pk in representative_ids]
        records = [
            _source_record(row.asset, "log_line", row.line_number, row.message, row.severity, row.timestamp)
            for row in representative_rows
        ]
        representative_refs = [source["ref"] for source in records]
        records[0]["incident_context"] = {
            "severity": rows[0].severity,
            "occurrences": len(rows),
            "first_timestamp": rows[0].timestamp.isoformat() if rows[0].timestamp else None,
            "last_timestamp": rows[-1].timestamp.isoformat() if rows[-1].timestamp else None,
            "representative_refs": representative_refs,
        }
        priority_sources.extend(records)
        priority_representatives.extend(representative_rows)

    neighbor_lines = {}
    for row in priority_representatives:
        lines = neighbor_lines.setdefault(row.asset_id, set())
        if row.line_number > 1:
            lines.add(row.line_number - 1)
        lines.add(row.line_number + 1)
    neighbor_sources = []
    for asset_id, line_numbers in neighbor_lines.items():
        rows = LogEvent.objects.filter(asset_id=asset_id, line_number__in=line_numbers).select_related("asset", "asset__component")
        neighbor_sources.extend(
            _source_record(row.asset, "log_line", row.line_number, row.message, row.severity, row.timestamp)
            for row in rows
        )

    by_ref = {}
    for source in sources:
        by_ref[source["ref"]] = source
    for source in priority_sources + neighbor_sources:
        existing = by_ref.get(source["ref"], {})
        merged = {**existing, **source}
        if existing.get("incident_context") and not source.get("incident_context"):
            merged["incident_context"] = existing["incident_context"]
        by_ref[source["ref"]] = merged

    incident_refs = {
        ref
        for source in sources
        for ref in source.get("incident_context", {}).get("representative_refs", [])
    }
    incident_sources = [by_ref[ref] for ref in incident_refs if ref in by_ref]
    retrieval_sources = [source for source in sources if source["ref"] not in {item["ref"] for item in priority_sources + neighbor_sources}]
    retrieval_sources = retrieval_sources[:30]

    candidates = []
    seen = set()
    for source in priority_sources + incident_sources + neighbor_sources + retrieval_sources:
        if source["ref"] not in seen:
            candidates.append(source)
            seen.add(source["ref"])
    candidates = _clip_sources(candidates, max_chars)
    candidates.sort(key=lambda source: (source.get("timestamp") or "", source.get("asset_id", ""), source.get("locator", "")))
    return candidates


def collect_sources(run, question=None):
    """Retrieve sources from this run's files; fall back to bounded excerpts if no index exists."""
    try:
        provider = get_embedding_provider()
        query = mask_sensitive_text(question or run.question) if provider.name == "openai_compatible" else (question or run.question)
        query_vector = provider.embed([query])[0]
        records = list(VectorRecord.objects.filter(
            organization=run.organization, asset__in=run.files.all(),
            provider_name=provider.name, model_name=provider.model,
        ).select_related("asset", "asset__component")[:MAX_VECTOR_CANDIDATES])
        ranked = []
        for record in records:
            score = cosine_similarity(query_vector, record.embedding)
            if score > 0:
                ranked.append((score, record))
        ranked.sort(key=lambda item: item[0], reverse=True)
        selected = ranked[:MAX_RETRIEVED_SOURCES]
        sources = []
        # Batch source rows by asset and type to avoid one query per vector record.
        log_locators = {}
        doc_locators = {}
        for score, record in selected:
            target = log_locators if record.source_kind == "log_line" else doc_locators
            target.setdefault(record.asset_id, set()).add(int(record.locator))
        log_rows = {}
        for asset_id, locators in log_locators.items():
            for row in LogEvent.objects.filter(asset_id=asset_id, line_number__in=locators):
                log_rows[(asset_id, str(row.line_number))] = row
        doc_rows = {}
        for asset_id, locators in doc_locators.items():
            for row in DocumentChunk.objects.filter(asset_id=asset_id, chunk_index__in=locators):
                doc_rows[(asset_id, str(row.chunk_index))] = row
        for score, record in selected:
            key = (record.asset_id, record.locator)
            if record.source_kind == "log_line" and key in log_rows:
                row = log_rows[key]
                sources.append(_source_record(record.asset, "log_line", row.line_number, row.message, row.severity, row.timestamp, round(score, 4)))
            elif record.source_kind == "document_chunk" and key in doc_rows:
                row = doc_rows[key]
                sources.append(_source_record(record.asset, "document_chunk", row.chunk_index, row.content, similarity=round(score, 4)))
        if not sources:
            sources = _fallback_sources(run)
    except Exception:
        logger.exception("Vector retrieval failed for analysis run %s; using bounded source fallback", run.id)
        sources = _fallback_sources(run)

    return _clip_sources(sources, settings.AI_CONTEXT_MAX_CHARS)


def correlate_components(run):
    """Group nearby timestamped log events from different components into non-overlapping windows."""
    AnalysisCorrelationGroup.objects.filter(run=run).delete()
    events = list(LogEvent.objects.filter(
        asset__in=run.files.all(), timestamp__isnull=False, asset__component__isnull=False,
    ).select_related("asset", "asset__component").order_by("timestamp", "asset_id", "line_number")[:MAX_CORRELATION_EVENTS])
    groups = []
    left = 0
    right = 0
    counts = Counter()
    while left < len(events):
        while right < len(events) and (events[right].timestamp - events[left].timestamp).total_seconds() <= CORRELATION_WINDOW_SECONDS:
            component_id = events[right].asset.component_id
            counts[component_id] += 1
            right += 1
        if len(counts) >= 2:
            window_events = events[left:right]
            component_ids = {event.asset.component_id for event in window_events}
            dependency_count = Relationship.objects.filter(
                organization_id=run.organization_id, source_id__in=component_ids, target_id__in=component_ids,
            ).count()
            summary = f"{len(window_events)} Logereignisse aus {len(component_ids)} Komponenten innerhalb von höchstens 5 Minuten."
            if dependency_count:
                summary += f" Zwischen den beteiligten Komponenten bestehen {dependency_count} direkt modellierte Abhängigkeit(en)."
            group = AnalysisCorrelationGroup.objects.create(
                run=run, window_start=window_events[0].timestamp, window_end=window_events[-1].timestamp,
                component_count=len(component_ids), related_dependency_count=dependency_count, summary=summary,
            )
            AnalysisCorrelationMember.objects.bulk_create([
                AnalysisCorrelationMember(group=group, event=event, component_id=event.asset.component_id)
                for event in window_events
            ], batch_size=500)
            groups.append(group)
            left = right
            counts.clear()
        else:
            component_id = events[left].asset.component_id
            counts[component_id] -= 1
            if counts[component_id] <= 0:
                del counts[component_id]
            left += 1
    return groups


def _validate_findings(raw_findings, valid_sources):
    validated = []
    allowed_kinds = {choice[0] for choice in AnalysisFinding.Kind.choices}
    allowed_severities = {choice[0] for choice in AnalysisFinding.Severity.choices}
    for raw in raw_findings[:50]:
        if not isinstance(raw, dict):
            continue
        kind = raw.get("kind")
        severity = raw.get("severity", "info")
        title = str(raw.get("title", "")).strip()[:240]
        description = str(raw.get("description", "")).strip()[:8000]
        if kind not in allowed_kinds or severity not in allowed_severities or not title or not description:
            continue
        refs = raw.get("source_refs", [])
        if not isinstance(refs, list):
            continue
        refs = list(dict.fromkeys(ref for ref in refs if isinstance(ref, str) and ref in valid_sources))
        if not refs:
            continue
        try:
            confidence = Decimal(str(raw.get("confidence")))
            if not confidence.is_finite() or confidence < 0 or confidence > 1:
                confidence = None
        except (InvalidOperation, TypeError, ValueError):
            confidence = None
        validated.append({"kind": kind, "severity": severity, "title": title, "description": description, "confidence": confidence, "source_refs": refs})
    return validated


def _citation_for_ref(finding, ref, run):
    match = SOURCE_REF_RE.match(ref)
    if not match:
        return
    asset_id, source_kind, locator = match.groups()
    asset = run.files.filter(pk=asset_id).first()
    if asset:
        AnalysisCitation.objects.get_or_create(finding=finding, asset=asset, source_kind=source_kind, locator=locator)


def _create_correlated_findings(run, groups):
    for group in groups:
        finding = AnalysisFinding.objects.create(
            run=run, kind=AnalysisFinding.Kind.INFERENCE, severity=AnalysisFinding.Severity.MEDIUM,
            title="Zeitlich korrelierte Ereignisse in mehreren Komponenten",
            description=group.summary + " Zeitliche Nähe belegt eine Korrelation, aber keine Ursache.", confidence=Decimal("0.600"),
        )
        for member in group.members.select_related("event__asset"):
            _citation_for_ref(finding, f"{member.event.asset_id}|log_line|{member.event.line_number}", run)


def execute_analysis(run_id, provider=None):
    with transaction.atomic():
        run = AnalysisRun.objects.select_for_update().get(pk=run_id)
        if run.status in {AnalysisRun.Status.COMPLETED, AnalysisRun.Status.RUNNING}:
            return run
        run.status = AnalysisRun.Status.RUNNING
        run.started_at = timezone.now()
        run.error_message = ""
        run.save(update_fields=["status", "started_at", "error_message"])
    try:
        correlations = correlate_components(run)
        sources = collect_sources(run)
        input_mode = settings.AI_INPUT_MODE
        if input_mode not in {"full", "incident_focused"}:
            raise ValueError(f"Unbekannter AI_INPUT_MODE: {input_mode}")
        if input_mode == "incident_focused":
            sources = _incident_focused_sources(run, sources, settings.AI_CONTEXT_MAX_CHARS)
        else:
            sources = _clip_sources(sources, settings.AI_CONTEXT_MAX_CHARS)
        logger.info(
            "Prepared LLM context for analysis run %s: input_mode=%s sources=%s chars=%s correlations_sent=0",
            run.id, input_mode, len(sources), sum(len(source["text"]) for source in sources),
        )
        if not sources:
            raise ValueError("Keine verarbeiteten Quellen für die Analyse verfügbar")
        external = settings.AI_PROVIDER == "openai_compatible"
        if external and not settings.AI_EXTERNAL_ENABLED:
            raise ValueError("Externe KI ist deaktiviert")
        if external and not settings.AI_MASK_SENSITIVE_DATA:
            raise ValueError("Externe KI ohne aktive Maskierung ist gesperrt")
        question = run.question
        if settings.AI_MASK_SENSITIVE_DATA:
            question = mask_sensitive_text(question)
            if external:
                component_names = sorted({source["component"] for source in sources if source.get("component")}, key=lambda name: (-len(name), name.lower()))
                aliases = {name: f"component-{index + 1}" for index, name in enumerate(component_names)}
                for name, alias in aliases.items():
                    question = re.sub(re.escape(name), alias, question, flags=re.IGNORECASE)
                for source in sources:
                    for name, alias in aliases.items():
                        source["text"] = re.sub(re.escape(name), alias, source["text"], flags=re.IGNORECASE)
                    source["text"] = mask_sensitive_text(source["text"])
                    if source.get("component"):
                        source["component"] = aliases[source["component"]]
            else:
                for source in sources:
                    source["text"] = mask_sensitive_text(source["text"])
        selected_provider = provider or get_provider()
        result = selected_provider.analyze(question, sources)
        valid = {source["ref"] for source in sources}
        findings = _validate_findings(result.findings, valid)
        run.summary = str(result.summary)[:12000]
        if correlations:
            run.summary += f" {len(correlations)} zeitliche Korrelationsgruppe(n) mit mehreren Komponenten gefunden."
        run.provider_name = result.provider_name[:80]
        run.model_name = result.model_name[:120]
        run.findings.all().delete()
        for finding_data in findings:
            refs = finding_data.pop("source_refs")
            finding = AnalysisFinding.objects.create(run=run, **finding_data)
            for ref in refs:
                _citation_for_ref(finding, ref, run)
            if finding.kind == AnalysisFinding.Kind.HYPOTHESIS:
                Hypothesis.objects.get_or_create(
                    finding=finding, defaults={"organization": run.organization, "environment": run.environment, "component": run.component},
                )
        _create_correlated_findings(run, correlations)
        run.status = AnalysisRun.Status.COMPLETED
        run.completed_at = timezone.now()
        run.save(update_fields=["summary", "provider_name", "model_name", "status", "completed_at"])
    except Exception as exc:
        run.status = AnalysisRun.Status.FAILED
        run.error_message = f"{type(exc).__name__}: {exc}"[:2000]
        run.completed_at = timezone.now()
        run.save(update_fields=["status", "error_message", "completed_at"])
    return run
