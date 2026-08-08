import json
import redis
from typing import Dict, Any, List


class StreamStore:
    """Stores streaming results in Redis for later retrieval"""

    def __init__(self, redis_conn: redis.Redis):
        self.redis = redis_conn

    def add_event(self, job_id: str, event: Dict[str, Any]):
        """Add a streaming event to the job's stream"""
        key = f"stream:{job_id}"
        self.redis.rpush(key, json.dumps(event))
        # Set expiry to 1 hour
        self.redis.expire(key, 3600)

    def get_events(self, job_id: str, last_index: int = 0) -> List[Dict[str, Any]]:
        """Get all events since last_index"""
        key = f"stream:{job_id}"
        events = self.redis.lrange(key, last_index, -1)
        return [json.loads(event) for event in events]

    def mark_complete(self, job_id: str):
        """Mark job as complete"""
        key = f"stream:{job_id}:complete"
        self.redis.set(key, "1", ex=3600)

    def is_complete(self, job_id: str) -> bool:
        """Check if job is complete"""
        key = f"stream:{job_id}:complete"
        return self.redis.exists(key) > 0

    def get_total_events(self, job_id: str) -> int:
        """Get total number of events"""
        key = f"stream:{job_id}"
        return self.redis.llen(key)

    def set_error(self, job_id: str, error_message: str):
        """Store error information"""
        key = f"stream:{job_id}:error"
        self.redis.set(key, error_message, ex=3600)

    def get_error(self, job_id: str) -> str:
        """Get error information if any"""
        key = f"stream:{job_id}:error"
        error = self.redis.get(key)
        return error if error else None
