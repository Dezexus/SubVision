import asyncio
import json
import logging
from contextlib import suppress

import redis.asyncio as aioredis
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from subvision.api.schemas import WebSocketMessage
from subvision.core.jobs import events_channel

logger = logging.getLogger(__name__)
router = APIRouter()

# Pings keep the socket open during a long job, when the client sends nothing.
_PING_SEC = 25
_IDLE_TIMEOUT_SEC = 300.0


async def _relay_events(websocket: WebSocket, pubsub: aioredis.client.PubSub, client_id: str) -> None:
    """Pass the client's job events on. Each connection has its own subscription, so it writes only to its own socket."""
    while True:
        try:
            async for message in pubsub.listen():
                if message["type"] == "message":
                    await websocket.send_json(json.loads(message["data"]))
        except Exception as e:
            logger.error("Redis reader error for %s: %s", client_id, e)
            await asyncio.sleep(2)


async def _keep_alive(websocket: WebSocket) -> None:
    with suppress(Exception):
        while True:
            await asyncio.sleep(_PING_SEC)
            await websocket.send_json({"type": "pong"})


async def _answer_client(websocket: WebSocket, client_id: str) -> None:
    """Answer pings until the client leaves."""
    while True:
        data = await asyncio.wait_for(websocket.receive_text(), timeout=_IDLE_TIMEOUT_SEC)
        try:
            message = WebSocketMessage.model_validate_json(data)
        except ValidationError:
            logger.debug("Invalid WS message from %s", client_id)
            continue
        if message.type == "ping":
            await websocket.send_json({"type": "pong"})


@router.websocket("/ws/{client_id}")
async def websocket_endpoint(websocket: WebSocket, client_id: str) -> None:
    """Job events of one client. The client may reconnect at any time."""
    await websocket.accept()
    pubsub = websocket.app.state.redis.pubsub()
    background: list[asyncio.Task[None]] = []
    try:
        await pubsub.subscribe(events_channel(client_id))
        background = [
            asyncio.create_task(_relay_events(websocket, pubsub, client_id)),
            asyncio.create_task(_keep_alive(websocket)),
        ]
        await _answer_client(websocket, client_id)
    except (TimeoutError, WebSocketDisconnect):
        logger.debug("WebSocket disconnected or timed out for %s", client_id)
    except Exception as e:
        logger.warning("WebSocket error for %s: %s", client_id, e)
    finally:
        for task in background:
            task.cancel()
        try:
            await pubsub.unsubscribe(events_channel(client_id))
            await pubsub.close()
        except Exception as e:
            logger.debug("PubSub cleanup failed for %s: %s", client_id, e)
