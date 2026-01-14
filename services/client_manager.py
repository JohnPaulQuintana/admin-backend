clients = {}  # { "PC01": {"ip": "...", "status": "..."} }

def register_client(name: str, ip: str):
    clients[name] = {"ip": ip, "status": "online"}
    print(clients)
    return clients[name]

def update_status(name: str, status: dict):
    if name in clients:
        clients[name].update(status)
    return clients[name]

def list_clients():
    return clients
