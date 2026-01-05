from typing_extensions import TypedDict, NotRequired
from langgraph.graph.message import add_messages
from typing import Annotated, Union, Dict
from langchain.agents import AgentState
from datetime import datetime
from typing import TypedDict

class ChatAgentContext(TypedDict):
    """Custom context for runtime configuration"""
    user_id: str
    session_id: str