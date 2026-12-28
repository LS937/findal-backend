import os

import redis
from dotenv import load_dotenv
from rq import Queue

# Must run before REDIS_URL is read at import time
load_dotenv()

# Connect to Valkey/Redis
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
redis_conn = redis.from_url(REDIS_URL, decode_responses=True)

# Create queue
queue = Queue("chat_queue", connection=redis_conn)
