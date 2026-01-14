from fastapi import APIRouter
from pydantic import BaseModel
import requests
from typing import Optional
from services.client_manager import clients
from services.ws_manager import send_to_client, broadcast_to_all
router = APIRouter()

class Command(BaseModel):
    pc: str
    action: str

class Message(BaseModel):
    pc: str
    text: str

@router.post("/command")
def send_command(cmd: Command):
    ip = clients[cmd.pc]["ip"]
    url = f"http://{ip}:9000/run"

    req = requests.post(url, json={"action": cmd.action})
    return {"sent_to": ip, "response": req.json()}

@router.post("/send-message")
async def send_message(
    message: Message,
    pc_name: Optional[str] = None  # <-- No longer required
):
    if pc_name is None or pc_name.lower() == "all":
        await broadcast_to_all({"text": message.text})
        return {"sent": True, "target": "all"}

    # send to specific PC
    sent = await send_to_client(pc_name, {"text": message.text})
    return {"sent": sent, "target": pc_name}
