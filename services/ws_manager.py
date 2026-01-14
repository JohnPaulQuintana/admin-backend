from typing import List, Dict
from fastapi import WebSocket

# Dashboards watching live PC statuses
connected_dashboards: List[WebSocket] = []

# Message sockets for each PC client
client_connections: Dict[str, WebSocket] = {}   # { "PC-NAME": websocket }


# ----- SEND LIVE STATUS TO DASHBOARDS -----
async def broadcast(message: dict):
    disconnected = []
    for ws in connected_dashboards:
        try:
            await ws.send_json(message)
        except:
            disconnected.append(ws)

    # cleanup dead sockets
    for ws in disconnected:
        connected_dashboards.remove(ws)


# ----- SEND MESSAGE TO SPECIFIC PC -----
async def send_to_client(pc_name: str, message: dict):
    if pc_name in client_connections:
        ws = client_connections[pc_name]
        try:
            await ws.send_json(message)
            return True
        except:
            del client_connections[pc_name]
    return False


# ----- SEND MESSAGE TO ALL PCs -----
async def broadcast_to_all(message: dict):
    disconnected = []
    count = 0

    for pc, ws in client_connections.items():
        try:
            await ws.send_json(message)
            count += 1
        except:
            disconnected.append(pc)

    for pc in disconnected:
        del client_connections[pc]

    return count
