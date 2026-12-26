import logging
from itertools import islice
from apps.documents.models import DocumentChunk
from apps.logs.models import LogEvent
from apps.knowledge.models import VectorRecord
from services.embeddings import get_embedding_provider

logger = logging.getLogger(__name__)
BATCH_SIZE = 64
MAX_INDEXED_SOURCES_PER_ASSET = 20000


def index_asset(asset):
    provider = get_embedding_provider()
    VectorRecord.objects.filter(asset=asset).delete()
    if asset.kind == "log":
        rows = LogEvent.objects.filter(asset=asset).order_by("line_number").values_list("line_number", "message").iterator(chunk_size=1000)
        kind = "log_line"
    else:
        rows = DocumentChunk.objects.filter(asset=asset).order_by("chunk_index").values_list("chunk_index", "content").iterator(chunk_size=1000)
        kind = "document_chunk"
    count = 0
    while count < MAX_INDEXED_SOURCES_PER_ASSET:
        batch = list(islice(rows, min(BATCH_SIZE, MAX_INDEXED_SOURCES_PER_ASSET - count)))
        if not batch:
            break
        vectors = provider.embed([text[:4000] for _, text in batch])
        VectorRecord.objects.bulk_create([
            VectorRecord(organization=asset.organization, asset=asset, source_kind=kind, locator=str(locator), embedding=vector, provider_name=provider.name, model_name=provider.model)
            for (locator, _), vector in zip(batch, vectors)
        ], batch_size=BATCH_SIZE)
        count += len(batch)
    if count >= MAX_INDEXED_SOURCES_PER_ASSET:
        logger.warning("Vector indexing capped at %s sources for asset %s", MAX_INDEXED_SOURCES_PER_ASSET, asset.id)
    return count
