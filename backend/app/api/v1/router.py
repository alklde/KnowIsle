from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    admin,
    agent,
    auth,
    chat,
    collectors,
    documents,
    embed,
    flows,
    mcp,
    memories,
    settings,
    system,
    threads,
    workspaces,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(system.router)
api_router.include_router(workspaces.router)
api_router.include_router(documents.router)
api_router.include_router(embed.admin_router)
api_router.include_router(embed.public_router)
api_router.include_router(collectors.router)
api_router.include_router(threads.router)
api_router.include_router(chat.router)
api_router.include_router(settings.router)
api_router.include_router(agent.router)
api_router.include_router(flows.router)
api_router.include_router(mcp.router)
api_router.include_router(memories.router)
api_router.include_router(admin.router)
