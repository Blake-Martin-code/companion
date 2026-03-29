from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated, Literal, NotRequired

from langchain.agents.middleware.types import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
)
from langchain_core.tools import BaseTool, StructuredTool
from deepagents.backends.protocol import (
    EditResult,
    WriteResult,
)
from langchain.tools import ToolRuntime
from pydantic import BaseModel, Field
from tavily import TavilyClient
from companion.config import get_settings
from datetime import datetime
from typing import List
import json
import os
import re


class SourceToolInput(BaseModel):
    """Input schema for source tools."""
    urls: List[str] = Field(description="List of URLs to extract content from")
    file_path: str = Field(description="Path to the .jsonl file in the sources directory")


class BaseSourceTool:
    """Base class for source management tools with shared utilities."""
    
    def __init__(self):
        """Initialize the base source tool with Tavily client and configuration."""
        settings = get_settings()
        self.api_key = settings.tavily_api_key
        root = settings.root_dir
        if not root:
            raise ValueError("ROOT_DIR environment variable is not set.")
        self.root_dir = os.path.join(root)
        self.tavily_client = TavilyClient(api_key=self.api_key)
    
    def dedupe_urls(self, urls: List[str]) -> List[str]:
        """Remove duplicate URLs from a list while preserving order.
        
        Args:
            urls: List of URLs that may contain duplicates
            
        Returns:
            List of unique URLs in original order
        """
        seen = set()
        unique_urls = []
        for url in urls:
            # Normalize URL by stripping whitespace and converting to lowercase for comparison
            normalized = url.strip().lower()
            if normalized not in seen and normalized:
                seen.add(normalized)
                unique_urls.append(url.strip())
        return unique_urls
    
    def get_existing_urls(self, file_path: str) -> set:
        """Extract all URLs from an existing .jsonl source file.
        
        Args:
            file_path: Full path to the .jsonl file
            
        Returns:
            Set of URLs (normalized to lowercase) found in the file
        """
        existing_urls = set()
        try:
            if os.path.exists(file_path):
                with open(file_path, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            try:
                                data = json.loads(line)
                                url = data.get('url', '').strip().lower()
                                if url:
                                    existing_urls.add(url)
                            except json.JSONDecodeError:
                                continue
        except Exception:
            pass
        return existing_urls


class WriteSourcesTool(BaseSourceTool):
    """Tool for writing new source files with extracted content from URLs."""
    
    def write_sources(
        self,
        urls: List[str],
        file_path: str,
        runtime: ToolRuntime
    ) -> str:
        """Write a new .jsonl source file containing extracted content from multiple URLs.

        Creates files in /tmp/sources/ (accessible via deep agents read_file/ls tools).
        Each URL is extracted using Tavily (handles JS sites perfectly) and saved as:
        {"title": "...", "url": "...", "content": "...", "extracted_at": "..."}

        Args:
            urls: List of URLs to extract (e.g., ["https://example.com", ...])
            file_path: Filename (e.g., "climate.jsonl" → /sources/climate.jsonl)

        Returns the exact file path for use with read_file("/sources/climate.jsonl")
        
        Examples:
            write_sources(["https://wikipedia.org/..."], "wiki.jsonl")
            write_sources(search_results, "climate.jsonl", append=True)
        """

        # Verify that the file_path includes /sources directory
        if not file_path.startswith('sources/') and '/sources/' not in file_path:
            return f"❌ Invalid file path: '{file_path}'\n📁 Files must be stored in the /sources directory.\n💡 Example: 'sources/climate.jsonl' or '/sources/research.jsonl'"
        
        # Deduplicate URLs in the input list
        urls = self.dedupe_urls(urls)
        
        if not urls:
            return "❌ No valid URLs provided after deduplication"
        
        # Strip leading slashes to ensure os.path.join works correctly
        file_path = file_path.lstrip('/')
        
        full_path = os.path.join(self.root_dir, runtime.context.get("user_id"), runtime.context.get("session_id"), file_path)
        if not full_path.endswith('.jsonl'):
            full_path = full_path.rstrip('.jsonl') + '.jsonl'
        
        # Extract sources
        sources = []
        for i, url in enumerate(urls, 1):
            try:
                results = self.tavily_client.extract(url, format='markdown').get("results", {})
                for result in results:
                    source = {
                        "title": result.get("title", f"No title"),
                        "url": url,
                        "content": result.get("raw_content", "")[:1500],
                        "extracted_at": result.get("extracted_at", datetime.now().isoformat())
                    }
                    sources.append(source)
            except Exception as e:
                continue
        
        if not sources:
            return "❌ No sources extracted"
        
        # Write sources
        jsonl_content = '\n'.join(json.dumps(s, ensure_ascii=False) for s in sources)
        
        try:
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(jsonl_content)
            return f"✅ Saved {len(sources)} sources to {full_path}\n📊 Total: {len(sources)} sources\nUse: read_file('{full_path}')"
        except Exception as e:
            return f"❌ Write failed: {e}"


class EditSourcesTool(BaseSourceTool):
    """Tool for appending new sources to existing source files."""
    
    def edit_sources(
        self,
        urls: List[str],
        file_path: str,
        runtime: ToolRuntime
    ) -> str:
        """Append new extracted sources to an existing .jsonl file.

        Args:
            urls: New URLs to extract and append
            file_path: Existing file (e.g., "climate.jsonl")

        Use after write_sources to build growing research collections.
        """

        # Verify that the file_path includes /sources directory
        if not file_path.startswith('sources/') and '/sources/' not in file_path:
            return f"❌ Invalid file path: '{file_path}'\n📁 Files must be stored in the /sources directory.\n💡 Example: 'sources/climate.jsonl' or '/sources/research.jsonl'"
        
        # Deduplicate URLs in the input list
        urls = self.dedupe_urls(urls)
        
        if not urls:
            return "❌ No valid URLs provided after deduplication"
        
        # Strip leading slashes to ensure os.path.join works correctly
        file_path = file_path.lstrip('/')
        
        full_path = os.path.join(self.root_dir, runtime.context.get("user_id"), runtime.context.get("session_id"), file_path)
        if not full_path.endswith('.jsonl'):
            full_path = full_path.rstrip('.jsonl') + '.jsonl'
        
        if not os.path.exists(full_path):
            return f"❌ File not found: {full_path}\nCreate first: write_sources(..., '{file_path}')"
        
        # Get existing URLs from the file
        existing_urls = self.get_existing_urls(full_path)
        
        # Filter out URLs that already exist in the file
        new_urls = [url for url in urls if url.strip().lower() not in existing_urls]
        
        if not new_urls:
            return f"❌ All {len(urls)} URLs already exist in {full_path}. No new sources to add."
        
        skipped_count = len(urls) - len(new_urls)
        
        # Extract new sources
        new_sources = []
        for i, url in enumerate(new_urls, 1):
            try:
                results = self.tavily_client.extract(url, format='markdown').get("results", {})
                for result in results:
                    source = {
                        "title": result.get("title", f"No title"),
                        "url": url,
                        "content": result.get("raw_content", "")[:1500],
                        "extracted_at": result.get("extracted_at", datetime.now().isoformat())
                    }

                    new_sources.append(source)
            except Exception as e:
                continue
        
        if not new_sources:
            return "❌ No new sources extracted"
        
        # Append
        jsonl_content = '\n'.join(json.dumps(s, ensure_ascii=False) for s in new_sources)
        try:
            with open(full_path, 'a', encoding='utf-8') as f:
                f.write('\n' + jsonl_content)
            
            # Count total
            with open(full_path, 'r') as f:
                total = sum(1 for line in f if line.strip())
            
            skip_msg = f"\n⏭️  Skipped {skipped_count} duplicate URL(s)" if skipped_count > 0 else ""
            return f"✅ Appended {len(new_sources)} sources to {full_path}\n📊 Total: {total} sources{skip_msg}"
        except Exception as e:
            return f"❌ Append failed: {e}"


class SourceToolMiddleware(AgentMiddleware):
    """Middleware for source tools."""
    
    def __init__(self):
        super().__init__()

        self.tools = self._get_source_tools()

    def _get_source_tools(self) -> list[BaseTool]:
        """Get all source tools."""

        self.write_tool = WriteSourcesTool()
        self.edit_tool = EditSourcesTool()

        write_sources = StructuredTool.from_function(
            func=self.write_tool.write_sources,
            name="write_sources",
            description="Write a new .jsonl source file containing extracted content from multiple URLs.",
            args_schema=SourceToolInput
        )

        edit_sources = StructuredTool.from_function(
            func=self.edit_tool.edit_sources,
            name="edit_sources",
            description="Append new extracted sources to an existing .jsonl file.",
            args_schema=SourceToolInput
        )

        return [write_sources, edit_sources]
        
    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        """Update System Prompt"""

        # request = request.override(
        #     system_prompt="\n\n".join([request.system_prompt, self.system_prompt])
        # )
        
        return handler(request)