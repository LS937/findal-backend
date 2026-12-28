# Findal Backend

The AI agent and API behind **Findal**, an assistant that helps people decide which electronic product to buy.

Describe what you need, such as *"best phone under 30000 with great battery life"*. The agent studies YouTube reviews, looks up specs on the web, weighs the options against your priorities, and streams back one recommendation with its reasons.

**Frontend repo:** [LS937/findal](https://github.com/LS937/findal)

## Features

- **Smart routing:** buying questions go to the research pipeline; everything else gets a short, polite reply
- **Real research:** reads YouTube review transcripts and searches the web for specs
- **Live streaming:** progress steps and answer tokens reach the browser as they are produced
- **Background jobs:** long research runs in a worker, so the API stays responsive
- **Memory:** remembers each user across chats, and keeps the state of every conversation
- **English, Hindi and Hinglish** questions are understood

## Architecture

```mermaid
flowchart LR
    UI[Next.js frontend] -->|POST /chat| API[FastAPI]
    API -->|add job| R[(Redis)]
    R -->|take job| W[RQ worker]
    W --> AG[LangGraph agent]
    AG --> LLM[OpenAI gpt-4o-mini]
    AG --> YT[YouTube API and transcripts]
    AG --> WS[Linkup web search]
    W <-->|user memory| Q[(mem0 + Qdrant)]
    W <-->|chat state| M[(MongoDB)]
    W -->|events| R
    R -->|read events| API
    API -->|SSE stream| UI
```

1. `POST /chat` puts a job on a Redis queue and keeps the response open.
2. The worker loads the user's memories and runs the agent.
3. Each progress step and token is written to Redis. The API reads them every 20 ms and streams them to the browser.
4. When the answer is done, new memories are saved.

### Agent workflow

```mermaid
flowchart TD
    S([Message]) --> C{classify_query}
    C -->|general chat| G[general_query_node] --> E([Answer])
    C -->|buying question| I[intent_node]
    I --> YF[youtube_fetch] <--> YT[youtube_tools]
    YF --> YS[youtube_structured]
    YS --> SF[specs_fetch] <--> ST[specs_tools]
    SF --> SS[specs_structured]
    SS --> N[normalize_constraints]
    N --> W[winner] --> E
```

| Step | What it does |
|---|---|
| `classify_query` | Decides whether this is a buying question |
| `general_query_node` | Replies to greetings and off-topic messages |
| `intent_node` | Extracts budget, requirements and user type |
| `youtube_fetch` / `youtube_tools` | Finds review videos and reads their transcripts |
| `youtube_structured` | Pulls out the product names |
| `specs_fetch` / `specs_tools` | Searches the web for each product's specs |
| `specs_structured` | Scores battery, camera, performance, display and price |
| `normalize_constraints` | Turns the user's needs into weights |
| `winner` | Compares the products using the TOPSIS method and writes the answer |

## Tech stack

| Area | Tools |
|---|---|
| API | Python 3.13, FastAPI, Server-Sent Events |
| Agent | LangGraph, LangChain, OpenAI `gpt-4o-mini` |
| Jobs and streaming | RQ, Redis / Valkey |
| Memory | mem0, Qdrant, MongoDB |
| Research | YouTube Data API, youtube-transcript-api, Linkup |
| Testing | pytest |

## Getting started

**You need:** Python 3.13, Docker, a MongoDB database (a free Atlas cluster works), and API keys for OpenAI, Linkup and YouTube.

### 1. Install

```bash
git clone https://github.com/LS937/findal-backend.git
cd findal-backend
docker compose up -d valkey
python -m venv .venv
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` (Windows PowerShell) or `source .venv/bin/activate` (macOS/Linux), then:

```bash
pip install -r requirements.txt
```

### 2. Create `.env`

```env
OPENAI_API_KEY=
LINKUP_API_KEY=
YOUTUBE_API_KEY=
MONGODB_URI=
REDIS_URL=redis://localhost:6379/0
```

| Optional | Purpose |
|---|---|
| `PORT` | API port, default `8001` |
| `ALLOWED_ORIGINS` | Comma-separated frontend URLs, default `http://localhost:3000,http://127.0.0.1:3000` |
| `QDRANT_HOST`, `QDRANT_PORT` | Use a Qdrant server |
| `QDRANT_URL`, `QDRANT_API_KEY` | Use Qdrant Cloud |
| `QDRANT_PATH` | Local memory folder when no server is set, default `/tmp/qdrant_data` |

### 3. Start the API

```bash
python agent_updated.py
```

http://localhost:8001/health should show `"status": "healthy"`.

### 4. Start the worker in a second terminal

Activate the environment there too. Without a worker, chats never get a reply.

Windows PowerShell:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
python -m rq.cli worker chat_queue --path . --url redis://localhost:6379/0 --worker-class queue_setup.windows_worker.WindowsSimpleWorker
```

macOS/Linux:

```bash
python -m rq.cli worker chat_queue --path . --url redis://localhost:6379/0
```

Run one worker at a time with the default local memory folder. To run more, start Qdrant with `docker compose up -d vector-db` and set `QDRANT_HOST=localhost` and `QDRANT_PORT=6333`.

## API

### `POST /chat`

```json
{ "message": "best earbuds under 5000", "userId": "user-1", "chatId": "chat-1" }
```

Returns a `text/event-stream`:

```
data: {"type": "debug", "node": "youtube_fetch"}
data: {"type": "token", "content": "The "}
data: {"type": "done", "final": "The full answer"}
```

If something goes wrong, the stream sends `{"type": "error", "message": "..."}`.

### `GET /health`

Returns the Redis connection status and queue size.

## Tests

The tests need Redis running. External APIs are mocked, so they cost nothing.

```bash
pip install -r requirements-dev.txt
python -m pytest tests
```

## Project structure

```
agent_updated.py      API: /chat and /health
graph_updated.py      LangGraph workflow
system_prompt.py      Prompts for each step
queue_setup/          Worker, Redis connection, event storage
tools/                YouTube and web search tools
tests/                Automated tests
docker-compose.yml    Valkey and Qdrant for local use
```

## Known limitations

- `/chat` doesn't verify the caller yet, so add authentication before deploying it publicly.
- Research can fail when review transcripts are too long for the model.
- The LLM does the product scoring and ranking itself, so the maths isn't guaranteed to be exact.
