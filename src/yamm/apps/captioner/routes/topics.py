# The parameter types (``Annotated[..., Depends(arg)]``) are built from the host's
# dependencies at runtime (``CaptionDeps``), so they are no static type aliases.
# pyright: reportInvalidTypeForm=false
"""Topic names suggested by the model (``/api/captions/topics``)."""

from fastapi import APIRouter, HTTPException, status

from yamm.apps.captioner.jobs import TOPIC_NAMES
from yamm.apps.captioner.routes.common import CaptionDeps, job_out, startable
from yamm.apps.captioner.schemas import (
    CaptionJobOut,
    TopicNamesRequest,
)
from yamm.apps.semantic_search.clusters import unnamed_clusters


def add_topic_routes(router: APIRouter, deps: CaptionDeps) -> None:
    """Add the routes starting and listing the jobs that suggest topic names."""
    captioner_dep = deps.captioner
    session_dep = deps.session
    model_dep = deps.model

    @router.post("/topics", status_code=status.HTTP_202_ACCEPTED)
    async def name_topics(
        body: TopicNamesRequest, captioner: captioner_dep, session: session_dep, model: model_dep
    ) -> CaptionJobOut:
        """Let the model suggest names for topics; a topic is named only by a click."""
        startable(captioner, model)
        wanted = body.cluster_ids or await unnamed_clusters(session)
        if not wanted:
            raise HTTPException(status.HTTP_409_CONFLICT, "every topic has a name or suggestions")
        return job_out(captioner.submit_topic_names(wanted))

    @router.get("/topics")
    async def list_topic_jobs(captioner: captioner_dep) -> list[CaptionJobOut]:
        """Return the jobs suggesting topic names, newest first."""
        return [job_out(j) for j in captioner.jobs.list() if j.kind == TOPIC_NAMES]
