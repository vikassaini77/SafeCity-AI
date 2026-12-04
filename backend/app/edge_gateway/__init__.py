"""SafeCity AI standalone Edge Gateway package: hardware detection, local privacy redaction, SQLite offline spool, and idempotent sync."""

from app.edge_gateway.agent import EdgeGatewayAgent
from app.edge_gateway.hardware import detect_hardware_profile
from app.edge_gateway.spool import EdgeOfflineSpool

__all__ = ["EdgeGatewayAgent", "EdgeOfflineSpool", "detect_hardware_profile"]
