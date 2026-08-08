from typing import Annotated, Literal
from typing_extensions import TypedDict, List

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

load_dotenv()


llm = init_chat_model(model="gpt-4o-mini", model_provider="openai")


class State(TypedDict):
    messages: Annotated[list, add_messages]
    user_question: str | None
    intent: Literal["general", "compare", "explain"] | None
    answer_style_hint: str | None
    memories: List[str] | None
    memory_context: str | None


def capture_question(state: State):
    messages = state.get("messages", [])
    user_question = ""

    for message in reversed(messages):
        if isinstance(message, dict):
            if message.get("role") == "user":
                user_question = message.get("content", "")
                break
        else:
            if getattr(message, "type", "") == "human":
                user_question = getattr(message, "content", "")
                break

    return {"user_question": user_question}


def route_intent(state: State):
    question = (state.get("user_question") or "").lower()

    if any(keyword in question for keyword in ["compare", "vs", "difference"]):
        intent = "compare"
    elif any(keyword in question for keyword in ["explain", "how", "why"]):
        intent = "explain"
    else:
        intent = "general"

    return {"intent": intent}


def prepare_answer_hint(state: State):
    intent = state.get("intent", "general")

    if intent == "compare":
        hint = "Give a short side-by-side comparison with clear bullets."
    elif intent == "explain":
        hint = "Explain step by step in simple language."
    else:
        hint = "Answer directly and keep it concise."

    return {"answer_style_hint": hint}


def prepare_memory_context(state: State):
    memories = state.get("memories") or []
    if not memories:
        return {"memory_context": "No relevant user memory available."}

    normalized_memories = [str(memory).strip() for memory in memories if str(memory).strip()]
    if not normalized_memories:
        return {"memory_context": "No relevant user memory available."}

    return {"memory_context": "\n".join(f"- {memory}" for memory in normalized_memories)}


def winner(state: State):
    question = state.get("user_question") or "Please answer the user's question."
    hint = state.get("answer_style_hint") or "Answer clearly."
    memory_context = state.get("memory_context") or "No relevant user memory available."

    system_prompt = SystemMessage(
        content=(
            "You are a friendly assistant for testing LangGraph streaming. "
            "Answer accurately, avoid unnecessary verbosity, and use plain text. "
            "If user memory is provided, use it as supporting context."
        )
    )
    user_prompt = HumanMessage(
        content=(
            f"Question: {question}\n\n"
            f"Style: {hint}\n\n"
            f"User memory context:\n{memory_context}\n\n"
            "Provide the final answer now."
        )
    )

    response = llm.invoke([system_prompt, user_prompt])
    return {"messages": response}


graph_builder = StateGraph(state_schema=State)

graph_builder.add_node("capture_question", capture_question)
graph_builder.add_node("route_intent", route_intent)
graph_builder.add_node("prepare_answer_hint", prepare_answer_hint)
graph_builder.add_node("prepare_memory_context", prepare_memory_context)
graph_builder.add_node("winner", winner)

graph_builder.add_edge(START, "capture_question")
graph_builder.add_edge("capture_question", "route_intent")
graph_builder.add_edge("route_intent", "prepare_answer_hint")
graph_builder.add_edge("prepare_answer_hint", "prepare_memory_context")
graph_builder.add_edge("prepare_memory_context", "winner")
graph_builder.add_edge("winner", END)

graph = graph_builder.compile()


def compile_graph_with_cp(checkpointer):
    graph_with_checkpointer = graph_builder.compile(checkpointer=checkpointer)
    return graph_with_checkpointer
