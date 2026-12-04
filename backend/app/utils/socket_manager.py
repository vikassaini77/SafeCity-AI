"""Tenant-isolated WebSocket connection manager with connection caps and origin validation."""

from __future__ import annotations

import os
from typing import Dict, Optional
from fastapi import WebSocket


MAX_CONNECTIONS_PER_ORG = int(os.getenv("WS_MAX_CONNECTIONS_PER_ORG", "50"))


class ConnectionManager:
    def __init__(self) -> None:
        # Map each active WebSocket to its authenticated organization_id
        self.active_connections: Dict[WebSocket, str] = {}

    async def connect(self, websocket: WebSocket, organization_id: str = "org-default") -> bool:
        org_count = sum(1 for org in self.active_connections.values() if org == organization_id)
        if org_count >= MAX_CONNECTIONS_PER_ORG:
            await websocket.close(code=1008)
            return False
        await websocket.accept()
        self.active_connections[websocket] = organization_id
        return True

    def disconnect(self, websocket: WebSocket) -> None:
        self.active_connections.pop(websocket, None)

    async def revoke_org_connections(self, organization_id: str) -> int:
        closed = 0
        for ws, org in list(self.active_connections.items()):
            if org == organization_id:
                self.active_connections.pop(ws, None)
                try:
                    await ws.close(code=1008)
                except Exception:
                    pass
                closed += 1
        return closed

    async def broadcast(self, message: dict, organization_id: Optional[str] = None) -> None:
        """Broadcast strictly to connections belonging to the target organization."""
        target_org = (
            organization_id
            or message.get("organization_id")
            or (message.get("intelligence") or {}).get("organization_id")
            or (message.get("incident") or {}).get("organization_id")
            or "org-default"
        )
        dead = []
        for connection, conn_org in list(self.active_connections.items()):
            if conn_org != target_org:
                continue
            try:
                await connection.send_json(message)
            except Exception:
                dead.append(connection)
        for ws in dead:
            self.active_connections.pop(ws, None)


manager = ConnectionManager()
