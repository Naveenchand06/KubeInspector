"""FastAPI routes for KubeInspector.

Provides the POST /api/investigate endpoint that streams ADK 2.0 Workflow
events to the client in real-time via Server-Sent Events (SSE).
"""

import json
import logging
import uuid

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types as genai_types

from app.agents.workflow import kubeinspector_workflow

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

session_service = InMemorySessionService()


class InvestigateRequest(BaseModel):
    """Request payload for the /api/investigate endpoint."""

    prompt: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="Natural-language description of the Kubernetes issue to investigate.",
    )


APP_NAME = "kubeinspector"

runner = Runner(
    agent=kubeinspector_workflow,
    app_name=APP_NAME,
    session_service=session_service,
)


@router.post("/investigate")
async def investigate(request: InvestigateRequest) -> StreamingResponse:
    """Stream the KubeInspector workflow events to the client in real-time.

    Creates a new session with a unique user ID, executes the full Workflow
    graph (TriageAgent -> InvestigatorAgent), and streams events as SSE chunks:
      - metadata: session_id
      - tool_start: MCP tool invocation started
      - tool_end: MCP tool invocation completed
      - text: agent response text (streamed token by token)
      - done: workflow complete
      - error: unrecoverable error
    """
    session_id = str(uuid.uuid4())
    current_user_id = f"anon_user_{uuid.uuid4().hex[:8]}"

    await session_service.create_session(
        app_name=APP_NAME,
        user_id=current_user_id,
        session_id=session_id,
    )

    content = genai_types.Content(
        role="user",
        parts=[genai_types.Part(text=request.prompt)],
    )

    async def event_generator():
        yield f"data: {json.dumps({'type': 'metadata', 'session_id': session_id})}\n\n"

        try:
            async for event in runner.run_async(
                user_id=current_user_id,
                session_id=session_id,
                new_message=content,
            ):
                if event.get_function_calls():
                    for call in event.get_function_calls():
                        payload = {"type": "tool_start", "tool": call.name}
                        yield f"data: {json.dumps(payload)}\n\n"

                elif event.get_function_responses():
                    for response in event.get_function_responses():
                        payload = {"type": "tool_end", "tool": response.name}
                        yield f"data: {json.dumps(payload)}\n\n"

                elif event.author != "InvestigatorAgent":
                    continue

                elif event.content and event.content.parts:
                    for part in event.content.parts:
                        if part.text:
                            payload = {"type": "text", "content": part.text}
                            yield f"data: {json.dumps(payload)}\n\n"

            yield f"data: {json.dumps({'type': 'done'})}\n\n"

        except Exception as exc:
            logger.error("Workflow error: %s", exc)
            payload = {"type": "error", "message": str(exc)}
            yield f"data: {json.dumps(payload)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
