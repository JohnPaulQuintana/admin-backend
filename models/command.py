from fastapi import APIRouter
from pydantic import BaseModel
import requests
from services.client_manager import clients

router = APIRouter()

class Command(BaseModel):
    pc: str
    action: str

@router.post("/command")
def send_command(cmd: Command):
    ip = clients[cmd.pc]["ip"]
    url = f"http://{ip}:9000/run"

    req = requests.post(url, json={"action": cmd.action})
    return {"sent_to": ip, "response": req.json()}
