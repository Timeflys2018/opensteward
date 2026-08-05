"""Embedded — 嵌入到 FastAPI 应用。

SDK client 作为 FastAPI 应用的依赖注入。
"""

from fastapi import FastAPI
from fastapi.responses import StreamingResponse

import pyclaw
from pyclaw.events import Done, ErrorEvent, TextChunk

app = FastAPI()
client: pyclaw.AsyncPyClaw | None = None


@app.on_event("startup")
async def startup():
    global client
    client = pyclaw.AsyncPyClaw(api_key="sk-xxx", model="gpt-4o")


@app.on_event("shutdown")
async def shutdown():
    global client
    if client:
        await client.close()


@app.post("/chat")
async def chat(message: str):
    response = await client.run(message)
    return {"text": response.text, "session_id": response.session_id}


@app.post("/chat/stream")
async def chat_stream(message: str):
    async def generate():
        async for event in client.stream(message):
            match event:
                case TextChunk(text=t):
                    yield f"data: {t}\n\n"
                case Done():
                    yield "data: [DONE]\n\n"
                case ErrorEvent(message=m):
                    yield f"data: [ERROR: {m}]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.get("/sessions")
async def list_sessions(session_key: str):
    return await client.session.list(session_key=session_key)
