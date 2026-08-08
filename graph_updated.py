from langchain.chat_models import init_chat_model
from langchain_core.messages import SystemMessage
from typing_extensions import TypedDict
from typing import Annotated, Dict
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field
from tools.youtube import search_youtube_videos, get_transcript
from tools.web_search import web_search
from typing import List, Optional, Literal
from langgraph.graph import StateGraph, START, END
from dotenv import load_dotenv
from langgraph.prebuilt import ToolNode, tools_condition
from system_prompt import (
    classify_query_system_prompt,
    general_query_node_system_prompt,
    intent_node_system_prompt,
    youtube_fetch_system_prompt,
    youtube_structured_system_prompt,
    specs_fetch_system_prompt,
    specs_structured_system_prompt,
    normalize_constraints_system_prompt,
    winner_system_prompt
)


load_dotenv()


llm = init_chat_model(model="gpt-4o-mini", model_provider="openai")

tools = [search_youtube_videos, get_transcript, web_search]
llm_with_tools = llm.bind_tools(tools)


class ClassifySubConstraints(BaseModel):
    hard_constraints: Optional[Dict[str, str]] = None
    soft_constraints: Optional[Dict[str, str]] = None
    persona_of_the_user: Optional[str] = None


class ClassifyConstraints(BaseModel):
    constraints: ClassifySubConstraints


class Products(BaseModel):
    products: List[str] = Field(..., description="List of Top products")


class Specs(BaseModel):
    battery: float
    camera: float
    performance: float
    display: float
    price: float


class ProductSpecs(BaseModel):
    name: str
    specs: Specs


class ClassifyAllProductsSpecs(BaseModel):
    products_specs: List[ProductSpecs] = Field(
        ...,
        description="Each product searched is a key and its value corresponds to its specs according to defined schema",
    )


class ClassifyNormalizedConstraints(BaseModel):
    normalized_constraints: Specs

class ClassifyGeneralQueryResponse(BaseModel):
    is_general_question: bool


class State(TypedDict):
    messages: Annotated[list, add_messages]
    constraints: ClassifySubConstraints | None
    products_specs: List[ProductSpecs] | None
    normalized_constraints: Specs | None
    products: List[str] | None
    memories: List[str] | None
    is_general_question: bool | None


def classify_query(state: State):
    updated_classify_query_system_prompt = (
        classify_query_system_prompt + f"Memory about user: {state['memories']}"
    )
    SYSTEM_PROMPT = SystemMessage(content=updated_classify_query_system_prompt)

    structured_llm = llm.with_structured_output(ClassifyGeneralQueryResponse)
    response = structured_llm.invoke([SYSTEM_PROMPT] + state["messages"])

    return {"is_general_question": response.is_general_question}

def route_query(state: State) -> Literal["general_query_node","intent_node"]:
    is_general_question = state["is_general_question"]

    if is_general_question:
        return "general_query_node"
    else:
        return "intent_node"

def general_query_node(state: State):
    updated_general_query_node_system_prompt = (
        general_query_node_system_prompt + f"Memory about user: {state['memories']}"
    )

    SYSTEM_PROMPT = SystemMessage(content=updated_general_query_node_system_prompt)

    response = llm.invoke([SYSTEM_PROMPT] + state["messages"])
    return {"messages": response}


def intent_node(state: State):
    updated_intent_node_prompt = intent_node_system_prompt + f"Memory about user: {state['memories']}"
    SYSTEM_PROMPT = (SystemMessage(content=updated_intent_node_prompt))

    structured_llm = llm.with_structured_output(ClassifyConstraints)
    response = structured_llm.invoke([SYSTEM_PROMPT] + state["messages"])

    return {"constraints": response.constraints}


def youtube_fetch(state: State):
    SYSTEM_PROMPT = SystemMessage(content=youtube_fetch_system_prompt)

    response = llm_with_tools.invoke([SYSTEM_PROMPT] + state["messages"])
    return {"messages": response}


def youtube_structured(state: State):
    SYSTEM_PROMPT = SystemMessage(content=youtube_structured_system_prompt)

    structured_llm = llm.with_structured_output(Products)
    response = structured_llm.invoke([SYSTEM_PROMPT] + state["messages"])

    return {"products": response.products}


def specs_fetch(state: State):
    SYSTEM_PROMPT = SystemMessage(
        content=specs_fetch_system_prompt
        + f"""
        CONTEXT:
        List of producst: {state["products"]}                                  
"""
    )

    response = llm_with_tools.invoke([SYSTEM_PROMPT] + state["messages"])
    return {"messages": response}


def specs_structured(state: State):
    SYSTEM_PROMPT = SystemMessage(content=specs_structured_system_prompt)

    structured_llm = llm.with_structured_output(ClassifyAllProductsSpecs)
    response = structured_llm.invoke([SYSTEM_PROMPT] + state["messages"])

    return {"products_specs": response.products_specs}


def normalize_constraints(state: State):
    SYSTEM_PROMPT = SystemMessage(
        content=normalize_constraints_system_prompt
        + f"""
        CONTEXT:
        User constraints: {state['constraints']}

"""
    )

    structured_llm = llm.with_structured_output(ClassifyNormalizedConstraints)
    response = structured_llm.invoke([SYSTEM_PROMPT] + state["messages"])

    return {
        "normalized_constraints": response.normalized_constraints,
    }


def winner(state: State):
    SYSTEM_PROMPT = SystemMessage(
        content=winner_system_prompt
        + f""" 
        Context for doing TOPSIS analysis:
                NORMALIZED_CONSTRAINTS: {state["normalized_constraints"]}
                PRODUCTS_SPECS: {state["products_specs"]}
"""
    )

    response = llm.invoke([SYSTEM_PROMPT] + state["messages"])

    return {"messages": response}


youtube_tools_node = ToolNode(tools)
specs_tools_node = ToolNode(tools)

graph_builder = StateGraph(state_schema=State)

graph_builder.add_node("classify_query", classify_query)
# graph_builder.add_node("route_query", route_query)
graph_builder.add_node("general_query_node", general_query_node)
graph_builder.add_node("intent_node", intent_node)
graph_builder.add_node("youtube_fetch", youtube_fetch)
graph_builder.add_node("youtube_tools", youtube_tools_node)
graph_builder.add_node("youtube_structured", youtube_structured)
graph_builder.add_node("specs_fetch", specs_fetch)
graph_builder.add_node("specs_tools", specs_tools_node)
graph_builder.add_node("specs_structured", specs_structured)
graph_builder.add_node("normalize_constraints", normalize_constraints)
graph_builder.add_node("winner", winner)

graph_builder.add_edge(START, "classify_query")
graph_builder.add_conditional_edges("classify_query", route_query)
graph_builder.add_edge("general_query_node", END)
graph_builder.add_edge("intent_node", "youtube_fetch")
graph_builder.add_conditional_edges(
    "youtube_fetch",
    tools_condition,
    {"tools": "youtube_tools", END: "youtube_structured"},
)
graph_builder.add_edge("youtube_tools", "youtube_fetch")
graph_builder.add_edge("youtube_structured", "specs_fetch")
graph_builder.add_conditional_edges(
    "specs_fetch", tools_condition, {"tools": "specs_tools", END: "specs_structured"}
)
graph_builder.add_edge("specs_tools", "specs_fetch")
graph_builder.add_edge("specs_structured", "normalize_constraints")
graph_builder.add_edge("normalize_constraints", "winner")
graph_builder.add_edge("winner", END)

graph = graph_builder.compile()


def compile_graph_with_cp(checkpointer):
    graph_with_checkpointer = graph_builder.compile(checkpointer=checkpointer)
    return graph_with_checkpointer
