from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import json
import os
import uvicorn
import asyncio
from queue_setup.connection import queue, redis_conn
from queue_setup.stream_store import StreamStore

load_dotenv()

app = FastAPI()

stream_store = StreamStore(redis_conn)

ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class Query(BaseModel):
    message: str
    userId: str
    chatId: str


@app.post("/chat")
async def chat(query: Query):
    """
        Enqueue the chat query and stream results.
    """

    # Enqueue job to RQ worker. Referenced by path, not imported: importing the
    # worker opens the embedded Qdrant store, which only one process can lock.
    job = queue.enqueue(
        "queue_setup.worker.process_query",
        message=query.message,
        user_id=query.userId,
        chat_id=query.chatId,
        job_timeout="10m",  
    )

    job_id = job.id

    # Stream results as they become available
    async def event_generator():
        last_index = 0
        max_wait = 600  # 10 minutes timeout
        wait_time = 0.0
        poll_interval = 0.02  # 20ms — keeps token reveal close to real generation speed

        while wait_time < max_wait:
            # Get new events from Redis (offloaded — these are sync/blocking calls
            # and Redis is a remote network hop in production, not localhost)
            events = await asyncio.to_thread(stream_store.get_events, job_id, last_index)

            # Yield new events
            for event in events:
                yield f"data: {json.dumps(event)}\n\n"
                last_index += 1

            # Check if job is complete
            if await asyncio.to_thread(stream_store.is_complete, job_id):
                break

            # Check for errors
            error = await asyncio.to_thread(stream_store.get_error, job_id)
            if error:
                yield f"data: {json.dumps({'type': 'error', 'message': error})}\n\n"
                break

            # Check job status in RQ
            try:
                rq_job = await asyncio.to_thread(queue.fetch_job, job_id)
                if rq_job and rq_job.is_failed:
                    error_msg = (
                        str(rq_job.exc_info) if rq_job.exc_info else "Job failed"
                    )
                    yield f"data: {json.dumps({'type': 'error', 'message': error_msg})}\n\n"
                    break
            except Exception:
                pass

            # Small delay before next check
            await asyncio.sleep(poll_interval)
            wait_time += poll_interval

        # Timeout reached
        if wait_time >= max_wait:
            yield f"data: {json.dumps({'type': 'error', 'message': 'Request timeout'})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/health")
async def health():
    """Health check endpoint"""
    try:
        # Check Redis connection
        redis_conn.ping()
        return {"status": "healthy", "redis": "connected", "queue_size": len(queue)}
    except Exception as e:
        return {"status": "unhealthy", "error": str(e)}


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8001"))
    uvicorn.run("agent_updated:app", host="0.0.0.0", port=port, reload=True)
