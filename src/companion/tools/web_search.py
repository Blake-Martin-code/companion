from tavily import TavilyClient
from dotenv import load_dotenv
from typing import Literal, Callable
import os
from langchain.agents.middleware.types import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
)
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

load_dotenv(override=True, dotenv_path=".env")

USE_SSL = os.getenv("USE_SSL", "false")

if USE_SSL is not True:

    import requests
    import urllib3

    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    original_request = requests.Session.request

    def patched_request(self, *args, **kwargs):
        kwargs['verify'] = False
        return original_request(self, *args, **kwargs)

    requests.Session.request=patched_request


class WebSearchInput(BaseModel):
    """Input schema for web search."""
    query: str = Field(description="The search query")
    max_results: int = Field(default=5, description="Number of results to return")
    topic: Literal["general", "news", "finance"] = Field(default="general", description="The topic of the search")
    include_raw_content: bool = Field(default=False, description="Whether to include raw content in the results")


class WebSearchTool:
    """Tool for web search."""
    
    def __init__(self):
        self.api_key = os.getenv("TAVILY_API_KEY")
        self.tavily_client = TavilyClient(api_key=self.api_key)

    def internet_search(
        self,
        query: str,
        max_results: int = 5,
        topic: Literal["general", "news", "finance"] = "general",
        include_raw_content: bool = False,
    ):
        """Run a web search"""
        return self.tavily_client.search(
            query,
            max_results=max_results,
            include_raw_content=include_raw_content,
            topic=topic,
        )


class WebSearchMiddleware(AgentMiddleware):
    """Middleware for web search tools."""
    
    def __init__(self):
        super().__init__()
        self.tools = self._get_tools()

    def _get_tools(self) -> list[BaseTool]:
        """Get all web search tools."""
        self.search_tool = WebSearchTool()
        
        internet_search = StructuredTool.from_function(
            func=self.search_tool.internet_search,
            name="internet_search",
            description="Run a web search",
            args_schema=WebSearchInput
        )

        return [internet_search]
        
    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        return handler(request)

