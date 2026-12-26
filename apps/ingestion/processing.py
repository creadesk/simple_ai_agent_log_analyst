import io
import json
import logging
import re
from datetime import datetime

from django.utils import timezone
from pypdf import PdfReader

from apps.documents.models import DocumentChunk
from apps.logs.models import LogEvent
from services.storage import get_storage
from .models import FileAsset, ProcessingJob

SEVERITY_RE = re.compile(r"\b(TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|FATAL|CRITICAL)\b", re.I)
TIMESTAMP_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)")
TEXT_CHUNK_SIZE = 4000
DB_BATCH_SIZE = 500
MAX_LINE_BYTES = 65536
logger = logging.getLogger(__name__)


def parse_timestamp(line):
    match = TIMESTAMP_RE.match(line)
    if not match:
        return None
    value = match.group(1).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(value)
        if timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
        return parsed
    except ValueError:
        return None


def parse_log_line(line):
    message = line.strip()
    if not message:
        return None
    timestamp = parse_timestamp(message)
    severity_match = SEVERITY_RE.search(message)
    severity = severity_match.group(1).upper() if severity_match else ""
    if severity == "WARNING":
        severity = "WARN"
    try:
        item = json.loads(message)
        if isinstance(item, dict):
            level = item.get("level") or item.get("severity")
            if level:
                severity = str(level).upper()[:24]
            raw_time = item.get("timestamp") or item.get("time")
            if raw_time and timestamp is None:
                try:
                    timestamp = datetime.fromisoformat(str(raw_time).replace("Z", "+00:00"))
                    if timezone.is_naive(timestamp):
                        timestamp = timezone.make_aware(timestamp, timezone.get_current_timezone())
                except ValueError:
                    timestamp = parse_timestamp(str(raw_time))
            message = str(item.get("message", message))
    except (ValueError, TypeError):
        pass
    return timestamp, severity, message


def _create_log_events(asset, stream):
    rows = []
    line_number = 0
    while True:
        raw = stream.readline(MAX_LINE_BYTES)
        if not raw:
            break
        line_number += 1
        parsed = parse_log_line(raw.decode("utf-8-sig", errors="replace"))
        if parsed:
            timestamp, severity, message = parsed
            rows.append(LogEvent(asset=asset, line_number=line_number, timestamp=timestamp, severity=severity, message=message))
        if len(rows) >= DB_BATCH_SIZE:
            LogEvent.objects.bulk_create(rows, batch_size=DB_BATCH_SIZE)
            rows.clear()
    if rows:
        LogEvent.objects.bulk_create(rows, batch_size=DB_BATCH_SIZE)


def _chunks_from_text(asset, text_iter):
    buffer = ""
    chunk_index = 0
    for text in text_iter:
        buffer += text
        while len(buffer) >= TEXT_CHUNK_SIZE:
            content, buffer = buffer[:TEXT_CHUNK_SIZE], buffer[TEXT_CHUNK_SIZE:]
            DocumentChunk.objects.create(asset=asset, chunk_index=chunk_index, content=content)
            chunk_index += 1
    if buffer.strip():
        DocumentChunk.objects.create(asset=asset, chunk_index=chunk_index, content=buffer)


def _create_document_chunks(asset, stream):
    if asset.original_filename.lower().endswith(".pdf"):
        pdf = PdfReader(io.BytesIO(stream.read()))
        def page_text():
            for page in pdf.pages:
                yield (page.extract_text() or "") + "\n"
        _chunks_from_text(asset, page_text())
        return

    def text_lines():
        while True:
            raw = stream.readline(MAX_LINE_BYTES)
            if not raw:
                break
            yield raw.decode("utf-8-sig", errors="replace")
    _chunks_from_text(asset, text_lines())


def process_job(job_id):
    from django.db import transaction
    with transaction.atomic():
        job = ProcessingJob.objects.select_for_update().select_related("asset").get(pk=job_id)
        if job.status in {ProcessingJob.Status.SUCCEEDED, ProcessingJob.Status.RUNNING}:
            return job
        asset = job.asset
        if asset.status == FileAsset.Status.EXPIRED or not asset.storage_key:
            job.status = ProcessingJob.Status.FAILED
            job.last_error = "Quelldatei ist abgelaufen oder nicht verfügbar."
            job.completed_at = timezone.now()
            job.save(update_fields=["status", "last_error", "completed_at"])
            return job
        job.status = ProcessingJob.Status.RUNNING
        job.attempts += 1
        job.started_at = timezone.now()
        job.last_error = ""
        job.save(update_fields=["status", "attempts", "started_at", "last_error"])
        asset.status = FileAsset.Status.PROCESSING
        asset.processing_error = ""
        asset.save(update_fields=["status", "processing_error"])
    try:
        LogEvent.objects.filter(asset=asset).delete()
        DocumentChunk.objects.filter(asset=asset).delete()
        with get_storage().open(asset.storage_key) as stream:
            if asset.kind == FileAsset.Kind.LOG:
                _create_log_events(asset, stream)
            else:
                _create_document_chunks(asset, stream)
        try:
            from apps.knowledge.indexing import index_asset
            index_asset(asset)
        except Exception:
            # Extraction remains usable if an optional embedding provider is temporarily unavailable.
            logger.exception("Vector indexing failed for uploaded file %s", asset.id)
        job.status = ProcessingJob.Status.SUCCEEDED
        job.last_error = ""
        job.completed_at = timezone.now()
        asset.status = FileAsset.Status.COMPLETED
        asset.processing_error = ""
        asset.processed_at = timezone.now()
    except Exception as exc:
        LogEvent.objects.filter(asset=asset).delete()
        DocumentChunk.objects.filter(asset=asset).delete()
        from apps.knowledge.models import VectorRecord
        VectorRecord.objects.filter(asset=asset).delete()
        job.status = ProcessingJob.Status.FAILED
        job.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        job.completed_at = timezone.now()
        asset.status = FileAsset.Status.FAILED
        asset.processing_error = job.last_error
    job.save(update_fields=["status", "attempts", "started_at", "last_error", "completed_at"])
    asset.save(update_fields=["status", "processing_error", "processed_at"])
    return job
