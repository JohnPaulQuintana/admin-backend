# server_with_webrtc_signaling.py
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from routers import clients, commands
from services.ws_manager import connected_dashboards, broadcast, client_connections
import json
import uuid
import asyncio
from typing import Dict, Optional, List
import logging
from datetime import datetime

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()

origins = [
    "http://localhost:5173",
    "http://192.168.1.219:5173",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(clients.router)
app.include_router(commands.router)

# ========== COMMAND REGISTRY ==========
# Store command handlers for different PC types/OS
COMMAND_HANDLERS = {
    "sleep": {
        "windows": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0",
        "macos": "pmset sleepnow",
        "linux": "systemctl suspend"
    },
    "lock": {
        "windows": "rundll32.exe user32.dll,LockWorkStation",
        "macos": "pmset displaysleepnow",
        "linux": "xdg-screensaver lock"
    },
    "shutdown": {
        "windows": "shutdown /s /t 30",
        "macos": "sudo shutdown -h +1",
        "linux": "sudo shutdown -h +1"
    },
    "restart": {
        "windows": "shutdown /r /t 30",
        "macos": "sudo shutdown -r +1",
        "linux": "sudo shutdown -r +1"
    },
    "hibernate": {
        "windows": "shutdown /h",
        "macos": "pmset sleepnow",  # macOS doesn't have true hibernate
        "linux": "systemctl hibernate"
    }
}

# Store PC metadata (OS, capabilities, etc.)
pc_metadata: Dict[str, Dict] = {}

# ========== LIVE STATUS FEED ==========
@app.websocket("/ws/status")
async def ws_status(ws: WebSocket):
    await ws.accept()
    connected_dashboards.append(ws)
    try:
        while True:
            data = await ws.receive_json()
            await broadcast(data)
    except WebSocketDisconnect:
        connected_dashboards.remove(ws)
        logger.info("Dashboard disconnected from status feed")
    except Exception as e:
        logger.error(f"Error in status feed: {e}")
        connected_dashboards.remove(ws)

# ========== AGENT COMMAND CHANNEL ==========
# This is where agents connect to receive commands
agent_command_channels: Dict[str, WebSocket] = {}

@app.websocket("/ws/agent/{pc_name}")
async def ws_agent_command(ws: WebSocket, pc_name: str):
    """WebSocket for agents to receive commands"""
    await ws.accept()
    agent_command_channels[pc_name] = ws
    
    logger.info(f"[AGENT] Command channel connected for {pc_name}")
    
    try:
        # First message should be agent metadata
        metadata = await ws.receive_json()
        
        # Store PC metadata
        pc_metadata[pc_name] = {
            **metadata,
            "connected_at": datetime.now().isoformat(),
            "last_seen": datetime.now().isoformat()
        }
        
        logger.info(f"[AGENT] {pc_name} registered: {metadata.get('os', 'unknown')}")
        
        # Send acknowledgment
        await ws.send_json({
            "type": "registered",
            "message": f"Agent {pc_name} registered successfully",
            "supported_commands": list(COMMAND_HANDLERS.keys())
        })
        
        # Heartbeat/ping loop
        while True:
            try:
                # Wait for ping or command acknowledgment
                data = await asyncio.wait_for(ws.receive_json(), timeout=60)
                
                if data.get("type") == "ping":
                    # Update last seen
                    if pc_name in pc_metadata:
                        pc_metadata[pc_name]["last_seen"] = datetime.now().isoformat()
                    
                    # Respond to ping
                    await ws.send_json({
                        "type": "pong",
                        "timestamp": datetime.now().isoformat()
                    })
                    
                elif data.get("type") == "command_result":
                    # Agent sent command execution result
                    command = data.get("command")
                    success = data.get("success", False)
                    message = data.get("message", "")
                    
                    logger.info(f"[AGENT] {pc_name} command '{command}' result: {success} - {message}")
                    
                    # Notify any connected dashboards
                    await broadcast({
                        "type": "command_result",
                        "pc_name": pc_name,
                        "command": command,
                        "success": success,
                        "message": message,
                        "timestamp": datetime.now().isoformat()
                    })
                    
            except asyncio.TimeoutError:
                # Send ping to check if agent is still alive
                try:
                    await ws.send_json({"type": "ping"})
                except:
                    break  # Agent disconnected
        
    except WebSocketDisconnect:
        logger.info(f"[AGENT] Command channel disconnected for {pc_name}")
    except json.JSONDecodeError:
        logger.error(f"[AGENT] Invalid JSON from {pc_name}")
    except Exception as e:
        logger.error(f"[AGENT] Error for {pc_name}: {e}")
    finally:
        # Cleanup
        if pc_name in agent_command_channels:
            del agent_command_channels[pc_name]
        if pc_name in pc_metadata:
            del pc_metadata[pc_name]
        logger.info(f"[AGENT] {pc_name} removed from command channels")

# ========== COMMAND EXECUTION ENDPOINT ==========
@app.post("/send-command")
async def send_command(pc_name: str, command: str):
    """
    Send command to remote PC agent
    """
    logger.info(f"Command request for {pc_name}: {command}")
    
    # Validate command
    if command not in COMMAND_HANDLERS:
        raise HTTPException(
            status_code=400, 
            detail=f"Unknown command: {command}. Available: {list(COMMAND_HANDLERS.keys())}"
        )
    
    # Check if agent is connected
    if pc_name not in agent_command_channels:
        raise HTTPException(
            status_code=404, 
            detail=f"Agent for {pc_name} is not connected"
        )
    
    try:
        # Send command to agent
        ws = agent_command_channels[pc_name]
        command_id = str(uuid.uuid4())
        
        await ws.send_json({
            "type": "command",
            "command": command,
            "command_id": command_id,
            "timestamp": datetime.now().isoformat()
        })
        
        logger.info(f"Command '{command}' sent to {pc_name} (ID: {command_id})")
        
        return {
            "status": "success",
            "message": f"Command '{command}' sent to {pc_name}",
            "command_id": command_id,
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"Failed to send command to {pc_name}: {e}")
        raise HTTPException(
            status_code=500, 
            detail=f"Failed to send command: {str(e)}"
        )

# ========== AGENT STATUS ENDPOINTS ==========
@app.get("/agents")
async def get_connected_agents():
    """Get list of all connected agents"""
    return {
        "count": len(agent_command_channels),
        "agents": list(agent_command_channels.keys()),
        "details": pc_metadata
    }

@app.get("/agent/{pc_name}/status")
async def get_agent_status(pc_name: str):
    """Get status of specific agent"""
    if pc_name not in agent_command_channels:
        raise HTTPException(status_code=404, detail=f"Agent {pc_name} not connected")
    
    status = {
        "connected": True,
        "pc_name": pc_name,
        **pc_metadata.get(pc_name, {})
    }
    
    return status

# ========== MESSAGE CHANNEL (ADMIN → CLIENT) ==========
@app.websocket("/ws/msg/{pc_name}")
async def ws_client_message(ws: WebSocket, pc_name: str):
    await ws.accept()
    client_connections[pc_name] = ws
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        if pc_name in client_connections:
            del client_connections[pc_name]
        logger.info(f"Client {pc_name} disconnected from message channel")
    except Exception as e:
        logger.error(f"Error in message channel for {pc_name}: {e}")
        if pc_name in client_connections:
            del client_connections[pc_name]

# ========== WEBRTC SIGNALING ==========
class SignalingManager:
    def __init__(self):
        self.agents: Dict[str, WebSocket] = {}  # pc_name -> agent websocket
        self.viewers: Dict[str, Dict[str, WebSocket]] = {}  # pc_name -> {viewer_id: viewer websocket}
        self.agent_info: Dict[str, dict] = {}  # Store agent metadata if needed
    
    async def add_agent(self, pc_name: str, ws: WebSocket):
        """Add an agent (screen sharing host)"""
        # Close previous agent connection if exists
        if pc_name in self.agents:
            try:
                await self.agents[pc_name].close()
            except:
                pass
        
        self.agents[pc_name] = ws
        self.viewers.setdefault(pc_name, {})
        logger.info(f"[AGENT] Connected for {pc_name}")
    
    async def add_viewer(self, pc_name: str, viewer_id: str, ws: WebSocket) -> bool:
        """Add a viewer and notify agent if available"""
        self.viewers.setdefault(pc_name, {})
        
        # Close previous connection with same viewer_id if exists
        if viewer_id in self.viewers[pc_name]:
            try:
                await self.viewers[pc_name][viewer_id].close()
            except:
                pass
        
        self.viewers[pc_name][viewer_id] = ws
        
        # Notify agent that a viewer has connected
        if pc_name in self.agents:
            try:
                await self.agents[pc_name].send_json({
                    "type": "viewer_connected",
                    "viewer_id": viewer_id
                })
            except Exception as e:
                logger.error(f"Failed to notify agent about viewer {viewer_id}: {e}")
        
        logger.info(f"[VIEWER] Connected: {pc_name}, viewer_id={viewer_id}")
        return pc_name in self.agents
    
    async def forward_to_agent(self, pc_name: str, message: dict):
        """Forward a message from viewer to agent"""
        if pc_name not in self.agents:
            logger.warning(f"No agent for {pc_name} when forwarding message")
            return False
        
        try:
            await self.agents[pc_name].send_json(message)
            logger.debug(f"Forwarded to agent {pc_name}: {message.get('type')}")
            return True
        except Exception as e:
            logger.error(f"Failed to forward to agent {pc_name}: {e}")
            return False
    
    async def forward_to_viewer(self, pc_name: str, viewer_id: str, message: dict):
        """Forward a message from agent to specific viewer"""
        if pc_name not in self.viewers or viewer_id not in self.viewers[pc_name]:
            logger.warning(f"No viewer {viewer_id} for {pc_name}")
            return False
        
        try:
            await self.viewers[pc_name][viewer_id].send_json(message)
            logger.debug(f"Forwarded to viewer {viewer_id}: {message.get('type')}")
            return True
        except Exception as e:
            logger.error(f"Failed to forward to viewer {viewer_id}: {e}")
            return False
    
    async def remove_agent(self, pc_name: str):
        """Remove agent and notify all viewers"""
        if pc_name in self.agents:
            self.agents.pop(pc_name, None)
            logger.info(f"[AGENT] Disconnected from {pc_name}")
            
            # Notify all viewers that agent disconnected
            if pc_name in self.viewers:
                for viewer_id, viewer_ws in list(self.viewers[pc_name].items()):
                    try:
                        await viewer_ws.send_json({
                            "type": "error",
                            "message": "Agent disconnected"
                        })
                    except:
                        pass
    
    async def remove_viewer(self, pc_name: str, viewer_id: str):
        """Remove viewer and notify agent"""
        if pc_name in self.viewers and viewer_id in self.viewers[pc_name]:
            self.viewers[pc_name].pop(viewer_id, None)
            logger.info(f"[VIEWER] Disconnected {viewer_id} from {pc_name}")
            
            # Notify agent that viewer disconnected
            if pc_name in self.agents:
                try:
                    await self.agents[pc_name].send_json({
                        "type": "viewer_disconnected",
                        "viewer_id": viewer_id
                    })
                except:
                    pass
            
            # Clean up empty viewer dict
            if pc_name in self.viewers and not self.viewers[pc_name]:
                self.viewers.pop(pc_name, None)

signaling_manager = SignalingManager()

@app.websocket("/ws/webrtc/{pc_name}")
async def signaling(ws: WebSocket, pc_name: str):
    await ws.accept()
    
    role = None
    viewer_id = None
    
    try:
        # First message MUST describe role
        first_message = await ws.receive_text()
        data = json.loads(first_message)
        
        role = data.get("role")
        viewer_id = data.get("viewer_id")
        
        if not role:
            await ws.send_json({
                "type": "error",
                "message": "First message must include 'role' field"
            })
            await ws.close()
            return
        
        if role == "agent":
            # Agent connection
            await signaling_manager.add_agent(pc_name, ws)
            
            # Agent message loop
            try:
                while True:
                    msg = await ws.receive_text()
                    data = json.loads(msg)
                    
                    message_type = data.get("type")
                    target_viewer_id = data.get("viewer_id")
                    
                    if message_type == "answer" and target_viewer_id:
                        # Forward answer to specific viewer
                        await signaling_manager.forward_to_viewer(
                            pc_name, target_viewer_id, data
                        )
                    
                    elif message_type == "candidate" and target_viewer_id:
                        # Forward ICE candidate to specific viewer
                        await signaling_manager.forward_to_viewer(
                            pc_name, target_viewer_id, data
                        )
                    
                    elif message_type == "ping":
                        # Keep-alive ping
                        await ws.send_json({"type": "pong"})
                    
                    else:
                        logger.warning(f"Unknown message type from agent: {message_type}")
                        
            except WebSocketDisconnect:
                logger.info(f"[AGENT] WebSocket disconnected for {pc_name}")
            except json.JSONDecodeError as e:
                logger.error(f"[AGENT] Invalid JSON from {pc_name}: {e}")
            except Exception as e:
                logger.error(f"[AGENT] Error for {pc_name}: {e}")
            finally:
                await signaling_manager.remove_agent(pc_name)
                
        elif role == "viewer":
            # Viewer connection
            if not viewer_id:
                await ws.send_json({
                    "type": "error",
                    "message": "Viewer must provide viewer_id"
                })
                await ws.close()
                return
            
            # Add viewer and check if agent is available
            agent_available = await signaling_manager.add_viewer(pc_name, viewer_id, ws)
            
            if not agent_available:
                await ws.send_json({
                    "type": "warning",
                    "message": "Agent not currently available. Waiting for connection..."
                })
            
            # Viewer message loop
            try:
                while True:
                    msg = await ws.receive_text()
                    data = json.loads(msg)
                    
                    message_type = data.get("type")
                    
                    if message_type == "offer":
                        # Forward offer to agent
                        success = await signaling_manager.forward_to_agent(pc_name, data)
                        if not success:
                            await ws.send_json({
                                "type": "error",
                                "message": "Agent not available to receive offer"
                            })
                    
                    elif message_type == "candidate":
                        # Forward ICE candidate to agent
                        await signaling_manager.forward_to_agent(pc_name, data)
                    
                    elif message_type == "identify":
                        # Already identified, just acknowledge
                        await ws.send_json({
                            "type": "identified",
                            "viewer_id": viewer_id
                        })
                    
                    elif message_type == "ping":
                        # Keep-alive ping
                        await ws.send_json({"type": "pong"})
                    
                    else:
                        logger.warning(f"Unknown message type from viewer {viewer_id}: {message_type}")
                        
            except WebSocketDisconnect:
                logger.info(f"[VIEWER] WebSocket disconnected: {viewer_id}")
            except json.JSONDecodeError as e:
                logger.error(f"[VIEWER] Invalid JSON from {viewer_id}: {e}")
                await ws.send_json({
                    "type": "error",
                    "message": "Invalid JSON message"
                })
            except Exception as e:
                logger.error(f"[VIEWER] Error for {viewer_id}: {e}")
            finally:
                await signaling_manager.remove_viewer(pc_name, viewer_id)
                
        else:
            await ws.send_json({
                "type": "error",
                "message": f"Unknown role: {role}. Must be 'agent' or 'viewer'"
            })
            await ws.close()
            
    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected before role assignment for {pc_name}")
    except json.JSONDecodeError:
        await ws.send_json({
            "type": "error",
            "message": "First message must be valid JSON"
        })
        await ws.close()
    except Exception as e:
        logger.error(f"Unexpected error in signaling endpoint: {e}")
        try:
            await ws.send_json({
                "type": "error",
                "message": f"Internal server error: {str(e)}"
            })
        except:
            pass
        await ws.close()

# Optional: Add a status endpoint to check signaling state
@app.get("/signaling/status")
async def get_signaling_status():
    return {
        "agents": list(signaling_manager.agents.keys()),
        "viewers_per_agent": {
            pc_name: list(viewers.keys()) 
            for pc_name, viewers in signaling_manager.viewers.items()
        }
    }

# Optional: Health check endpoint
@app.get("/health")
async def health_check():
    return {
        "status": "healthy", 
        "service": "webrtc-signaling",
        "connected_agents": len(agent_command_channels),
        "connected_pc_names": list(agent_command_channels.keys())
    }

if __name__ == "__main__":
    import uvicorn
    logger.info("Starting WebRTC signaling server with command support...")
    logger.info(f"Available commands: {list(COMMAND_HANDLERS.keys())}")
    logger.info(f"Agent command channel: ws://<server>:8000/ws/agent/{{pc_name}}")
    uvicorn.run(app, host="0.0.0.0", port=8000)