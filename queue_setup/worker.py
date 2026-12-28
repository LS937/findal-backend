import json
import os
from mem0 import Memory
from langgraph.checkpoint.mongodb import MongoDBSaver
from graph_updated import State, compile_graph_with_cp
from dotenv import load_dotenv
from rq import get_current_job
from .connection import redis_conn
from .stream_store import StreamStore
import asyncio

load_dotenv()

stream_store = StreamStore(redis_conn)

# Initialize mem_client
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

# Qdrant needs one of: url+api_key (Qdrant Cloud), host+port (self-hosted),
# or path (local on-disk/embedded — no server required). Falls back to an
# embedded on-disk store when no remote Qdrant is configured, so mem0 keeps
# working even without a managed vector DB provisioned.
QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
QDRANT_HOST = os.getenv("QDRANT_HOST")
QDRANT_PORT = os.getenv("QDRANT_PORT")

if QDRANT_URL and QDRANT_API_KEY:
    qdrant_config = {"url": QDRANT_URL, "api_key": QDRANT_API_KEY}
elif QDRANT_HOST and QDRANT_PORT:
    qdrant_config = {"host": QDRANT_HOST, "port": QDRANT_PORT}
else:
    qdrant_config = {"path": os.getenv("QDRANT_PATH", "/tmp/qdrant_data")}

config = {
    "version": "v1.1",
    "embedder": {
        "provider": "openai",
        "config": {"api_key": OPENAI_API_KEY, "model": "text-embedding-3-small"},
    },
    "llm": {
        "provider": "openai",
        "config": {"api_key": OPENAI_API_KEY, "model": "gpt-4o-mini"},
    },
    "vector_store": {
        "provider": "qdrant",
        "config": qdrant_config,
    },
}

mem_client = Memory.from_config(config_dict=config)

DB_URI = os.getenv("MONGODB_URI")


def process_query(message: str, user_id: str, chat_id: str):
    """
    Process query and store streaming results in Redis.
    This runs in RQ worker (sync context), so we use asyncio.run()
    """
    job = get_current_job()
    job_id = job.id if job else chat_id

    try:
        # Run the async processing
        asyncio.run(_async_process_query(job_id, message, user_id, chat_id))
    except Exception as e:
        # Store error in Redis
        stream_store.set_error(job_id, str(e))
        # Add error event
        error_event = {"type": "error", "message": f"Processing failed: {str(e)}"}
        stream_store.add_event(job_id, error_event)
        stream_store.mark_complete(job_id)
        raise


async def _async_process_query(job_id: str, message: str, user_id: str, chat_id: str):
    """Async processing logic"""

    # Get relevant memories (best-effort — a memory-store outage must not block the chat)
    try:
        relevant_memories = mem_client.search(
            query=message, filters={"user_id": user_id}
        )
        memories = [
            f"ID: {memory.get('id')}, Memory : {memory.get('memory')}"
            for memory in relevant_memories.get("results", [])
        ]
    except Exception as e:
        print(f"[memory-search-failed] {e}")
        memories = []

    state = State(messages=[{"role": "user", "content": message}], memories=memories)
    final_answer = ""
    current_node = ""
    config = {"configurable": {"thread_id": chat_id}}

    with MongoDBSaver.from_conn_string(DB_URI) as mongo_checkpointer:
        graph_with_checkpointer = compile_graph_with_cp(mongo_checkpointer)

        async for mode, chunk in graph_with_checkpointer.astream(
            state,
            config,
            stream_mode=["debug", "messages"],
        ):
            # ---------------- DEBUG EVENTS ----------------
            if mode == "debug":
                try:
                    current_node = chunk["payload"]["name"]
                    event = {"type": "debug", "node": current_node}
                    stream_store.add_event(job_id, event)
                except:
                    pass

            # ---------------- TOKEN EVENTS ----------------
            elif mode == "messages":
                try:
                    message_chunk, metadata = chunk
                    node_name = metadata.get("langgraph_node")
                    if node_name in ("winner", "general_query_node"):
                        token = message_chunk.content
                        if token:
                            final_answer += token
                            event = {"type": "token", "content": token}
                            stream_store.add_event(job_id, event)
                except:
                    pass

        # Save to memory (best-effort — must not fail an already-completed response)
        if final_answer:
            try:
                mem_client.add(
                    [
                        {"role": "user", "content": message},
                        {"role": "assistant", "content": final_answer},
                    ],
                    user_id=user_id,
                )
            except Exception as e:
                print(f"[memory-save-failed] {e}")

        # Add final event
        final_event = {"type": "done", "final": final_answer}
        stream_store.add_event(job_id, final_event)
        stream_store.mark_complete(job_id)
