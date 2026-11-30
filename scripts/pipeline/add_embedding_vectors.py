"""Add a named search vector to existing collections and fill missing chunk vectors."""

from qdrant_client import models


def add_embedding_vectors(db, key, size, embedder, *, dry_run=False, batch_size=32):
    """Preserve point IDs, payloads and other vectors. Document points hold metadata."""
    target = db.chunks_collection
    missing = models.Filter(must_not=[models.HasVectorCondition(has_vector=key)])
    collections = (target, db.documents_collection)
    schemas = {
        name: db.client.get_collection(name).config.params.vectors
        for name in collections
    }
    for name, fields in schemas.items():
        if not isinstance(fields, dict):
            raise ValueError(f"{name} must use named vectors")
        if key in fields and (
            fields[key].size != size or fields[key].distance != models.Distance.COSINE
        ):
            raise ValueError(f"{name} has an incompatible field for {key}")
    count = db.client.count(
        target, count_filter=missing if key in schemas[target] else None, exact=True
    ).count
    print(f"{target}: {count} chunks need {key}", flush=True)
    if dry_run:
        return count
    for name, fields in schemas.items():
        if key not in fields:
            db.client.create_vector_name(
                name,
                key,
                models.DenseVectorNameConfig(
                    dense=models.DenseVectorConfig(
                        size=size, distance=models.Distance.COSINE
                    )
                ),
            )
    offset = None
    written = 0
    while True:
        points, offset = db.client.scroll(
            target,
            scroll_filter=missing,
            offset=offset,
            limit=batch_size,
            with_vectors=False,
            with_payload=False,
        )
        if points:
            chunks = db.pg.fetch_chunks([point.id for point in points])
            texts = [chunks[str(point.id)]["sys_text"] for point in points]
            values = list(embedder.embed(texts))
            updates = [
                models.PointVectors(id=point.id, vector={key: vector.tolist()})
                for point, vector in zip(points, values, strict=True)
            ]
            db.client.update_vectors(target, updates, wait=True)
            written += len(updates)
        if offset is None:
            break
    remaining = db.client.count(target, count_filter=missing, exact=True).count
    if remaining:
        raise RuntimeError(f"{remaining} chunks still need {key}. Run again to resume.")
    print(f"Added {key} to {written} chunks", flush=True)
    return written
