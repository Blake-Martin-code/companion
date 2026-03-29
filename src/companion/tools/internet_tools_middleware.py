"""Internet tools middleware for Tavily-powered search and URL extraction."""

import logging
import re
from collections.abc import Callable

import requests
from langchain.agents.middleware.types import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
)
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field
from tavily import TavilyClient

from companion.config import get_settings

logger = logging.getLogger(__name__)


class InternetSearchInput(BaseModel):
    """Input schema for Tavily internet search."""

    query: str = Field(description="The search query")
    max_results: int = Field(default=5, description="Number of results to return")
    topic: str = Field(default="general", description="Search topic category")
    include_raw_content: bool = Field(
        default=False, description="Whether to include raw page content in results"
    )


class FetchUrlInput(BaseModel):
    """Input schema for Tavily URL extract."""

    url: str = Field(description="URL to fetch and extract")
    extract_depth: str = Field(
        default="basic",
        description="Tavily extract depth (e.g. basic or advanced)",
    )

# Markdown image: ![alt](url)
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
# HTML img tag
_HTML_IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
# Markdown link: [label](url) — url may be inspected for image extension
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)]+)\)")
# Standalone http(s) URL whose path looks like a direct image file
_BARE_IMAGE_URL_RE = re.compile(
    r"https?://[^\s\[\]<>()]+"
    r"\.(?:png|jpe?g|gif|webp|svg|ico|bmp|avif)"
    r"(?:\?[^\s\[\]<>()]*)?(?:#[^\s\[\]<>()]*)?",
    re.IGNORECASE,
)


def _url_looks_like_image(url: str) -> bool:
    u = url.strip()
    if not u:
        return False
    path = u.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    return bool(
        re.search(r"\.(?:png|jpe?g|gif|webp|svg|ico|bmp|avif)$", path, re.IGNORECASE)
    )


def _sanitize_extract_raw_content(text: str) -> str:
    """Strip markdown/HTML images and links or bare URLs that point at image files."""
    if not text:
        return text
    out = _MD_IMAGE_RE.sub("", text)
    out = _HTML_IMG_RE.sub("", out)

    def _link_repl(m: re.Match[str]) -> str:
        label, url = m.group(1), m.group(2).strip()
        if _url_looks_like_image(url):
            return label.strip()
        return m.group(0)

    out = _MD_LINK_RE.sub(_link_repl, out)
    out = _BARE_IMAGE_URL_RE.sub("", out)
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def _sanitize_extract_response(payload: dict) -> dict:
    results = payload.get("results")
    if not isinstance(results, list):
        return payload
    for item in results:
        if not isinstance(item, dict):
            continue
        raw = item.get("raw_content")
        if isinstance(raw, str):
            item["raw_content"] = _sanitize_extract_raw_content(raw)
    return payload


if not get_settings().use_ssl:
    import urllib3

    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    original_request = requests.Session.request

    def patched_request(self, *args, **kwargs):
        kwargs["verify"] = False
        return original_request(self, *args, **kwargs)

    requests.Session.request = patched_request


class InternetToolsMiddleware(AgentMiddleware):
    """Middleware that adds internet search and URL extraction tools."""

    def __init__(self) -> None:
        super().__init__()
        self.tools = [
            self._create_internet_search_tool(),
            self._create_fetch_url_tool(),
        ]

    def _tavily_client(self) -> TavilyClient | None:
        key = get_settings().tavily_api_key
        if not key or key == "placeholder":
            return None
        return TavilyClient(api_key=key)

    def _missing_api_key_error(self) -> dict:
        return {
            "success": False,
            "error": "TAVILY_API_KEY environment variable not set",
        }

    def _create_internet_search_tool(self) -> BaseTool:
        def internet_search(
            query: str,
            max_results: int = 5,
            topic: str = "general",
            include_raw_content: bool = False,
        ) -> dict:
            client = self._tavily_client()
            if not client:
                return self._missing_api_key_error()

            try:
                return client.search(
                    query,
                    max_results=max_results,
                    include_raw_content=include_raw_content,
                    topic=topic,
                )
            except Exception as e:
                logger.error(f"Tavily internet search failed: {e}")
                return {
                    "success": False,
                    "error": str(e),
                    "query": query,
                }

        return StructuredTool.from_function(
            name="internet_search",
            description=(
                "Search the web using Tavily for relevant sources and summaries."
            ),
            func=internet_search,
            args_schema=InternetSearchInput,
        )

    def _create_fetch_url_tool(self) -> BaseTool:
        def fetch_url(
            url: str,
            extract_depth: str = "basic",
        ) -> dict:
            client = self._tavily_client()
            if not client:
                return self._missing_api_key_error()

            try:
                data = client.extract(
                    urls=url,
                    extract_depth=extract_depth,
                )
                if isinstance(data, dict):
                    return _sanitize_extract_response(data)
                return data
            except Exception as e:
                logger.error(f"Tavily URL extraction failed: {e}")
                return {
                    "success": False,
                    "error": str(e),
                    "url": url,
                }

        return StructuredTool.from_function(
            name="fetch_url",
            description=(
                "Fetch and extract content from a specific URL via Tavily Extract."
            ),
            func=fetch_url,
            args_schema=FetchUrlInput,
        )

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        return handler(request)

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        return await handler(request)
