from fastapi import APIRouter
from pydantic import BaseModel
from services.client_manager import register_client, list_clients

router = APIRouter()

class RegisterModel(BaseModel):
    name: str
    ip: str

@router.post("/register")
def register(data: RegisterModel):
    return register_client(data.name, data.ip)

@router.get("/clients")
def clients():
    return list_clients()
