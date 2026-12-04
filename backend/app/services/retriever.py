# backend/app/services/retriever.py

from typing import Optional

from app.services.embedding_service import embedding_service
from app.services.endee_client import endee_client


def retrieve_similar_incidents(
    query: str,
    top_k: int = 5,
    organization_id: Optional[str] = None,
    camera_id: Optional[str] = None,
    site_name: Optional[str] = None,
    event_type: Optional[str] = None,
    severity: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
):
    """
    Convert query -> embedding -> tenant-isolated Endee search with metadata filters.
    """
    query_vector = embedding_service.embed_text(query)

    return endee_client.search(
        query_vector=query_vector,
        top_k=top_k,
        organization_id=organization_id,
        camera_id=camera_id,
        site_name=site_name,
        event_type=event_type,
        severity=severity,
        start_time=start_time,
        end_time=end_time,
    )
