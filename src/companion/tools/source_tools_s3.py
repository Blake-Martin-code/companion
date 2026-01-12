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
from urllib.parse import urlparse
from minio.error import S3Error
from tavily import TavilyClient
from dotenv import load_dotenv
from datetime import datetime
from typing import List
from minio import Minio
from io import BytesIO
import json
import os
import re

load_dotenv(override=True, dotenv_path=".env")


class SourceToolInput(BaseModel):
    """Input schema for source tools."""
    urls: List[str] = Field(description="List of URLs to extract content from")
    file_path: str = Field(description="Path to the .jsonl file in the sources directory")


class BaseSourceToolS3:
    """Base class for S3-based source management tools with shared utilities."""
    
    def __init__(self):
        """Initialize the base source tool with Tavily client and MinIO configuration."""
        self.api_key = os.getenv("TAVILY_API_KEY")
        self.bucket_name = os.getenv("BUCKET")
        self.minio_url = os.getenv("MINIO_URL")
        self.tavily_client = TavilyClient(api_key=self.api_key)
        
        if not self.bucket_name:
            raise ValueError("BUCKET environment variable is required")
        if not self.minio_url:
            raise ValueError("MINIO_URL environment variable is required")
        
        self._initialize_minio_client()
    
    def _initialize_minio_client(self):
        """Initialize MinIO client from MINIO_URL with embedded credentials."""
        try:
            # Parse MINIO_URL: http://accesskey:secretkey@localhost:9000
            parsed = urlparse(self.minio_url)
            
            if not parsed.username or not parsed.password:
                raise ValueError("MINIO_URL must include credentials: http://accesskey:secretkey@host:port")
            
            access_key = parsed.username
            secret_key = parsed.password
            endpoint = f"{parsed.hostname}:{parsed.port}" if parsed.port else parsed.hostname
            secure = parsed.scheme == "https"
            
            self.client = Minio(
                endpoint,
                access_key=access_key,
                secret_key=secret_key,
                secure=secure
            )
            
        except Exception as e:
            raise RuntimeError(f"Failed to initialize MinIO client: {e}")
    
    def _build_s3_key(self, user_id: str, session_id: str, file_path: str) -> str:
        """Build S3 key from user_id, session_id, and file_path."""
        # Strip leading slashes from file_path
        clean_path = file_path.lstrip('/')
        return f"{user_id}/{session_id}/{clean_path}"
    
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
    
    def get_existing_urls(self, s3_key: str) -> set:
        """Extract all URLs from an existing .jsonl source file in S3.
        
        Args:
            s3_key: Full S3 key to the .jsonl file
            
        Returns:
            Set of URLs (normalized to lowercase) found in the file
        """
        existing_urls = set()
        try:
            # Check if object exists
            response = self.client.get_object(self.bucket_name, s3_key)
            content = response.read().decode('utf-8')
            response.close()
            response.release_conn()
            
            for line in content.split('\n'):
                line = line.strip()
                if line:
                    try:
                        data = json.loads(line)
                        url = data.get('url', '').strip().lower()
                        if url:
                            existing_urls.add(url)
                    except json.JSONDecodeError:
                        continue
        except S3Error as e:
            if e.code != 'NoSuchKey':
                print(f"⚠️  Error reading existing URLs: {e}")
        except Exception as e:
            print(f"⚠️  Error reading existing URLs: {e}")
        
        return existing_urls


class WriteSourcesToolS3(BaseSourceToolS3):
    """Tool for writing new source files with extracted content from URLs to S3."""
    
    def write_sources(
        self,
        urls: List[str],
        file_path: str,
        runtime: ToolRuntime
    ) -> str:
        """Write a new .jsonl source file containing extracted content from multiple URLs to S3.

        Creates files in S3 bucket under user_id/session_id/sources/ path.
        Each URL is extracted using Tavily (handles JS sites perfectly) and saved as:
        {"title": "...", "url": "...", "content": "...", "extracted_at": "..."}

        Args:
            urls: List of URLs to extract (e.g., ["https://example.com", ...])
            file_path: Filename (e.g., "climate.jsonl" → sources/climate.jsonl)

        Returns the exact file path for use with read_file
        
        Examples:
            write_sources(["https://wikipedia.org/..."], "wiki.jsonl")
            write_sources(search_results, "climate.jsonl")
        """

        # Verify that the file_path includes /sources directory
        if not file_path.startswith('sources/') and '/sources/' not in file_path:
            return f"❌ Invalid file path: '{file_path}'\n📁 Files must be stored in the /sources directory.\n💡 Example: 'sources/climate.jsonl' or '/sources/research.jsonl'"
        
        # Deduplicate URLs in the input list
        urls = self.dedupe_urls(urls)
        
        if not urls:
            return "❌ No valid URLs provided after deduplication"
        
        # Strip leading slashes to ensure path is clean
        file_path = file_path.lstrip('/')
        
        # Build S3 key
        user_id = runtime.context.get("user_id")
        session_id = runtime.context.get("session_id")
        s3_key = self._build_s3_key(user_id, session_id, file_path)
        
        if not s3_key.endswith('.jsonl'):
            s3_key = s3_key.rstrip('.jsonl') + '.jsonl'
        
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
        
        # Write sources to S3
        jsonl_content = '\n'.join(json.dumps(s, ensure_ascii=False) for s in sources)
        
        try:
            content_bytes = jsonl_content.encode('utf-8')
            self.client.put_object(
                self.bucket_name,
                s3_key,
                BytesIO(content_bytes),
                length=len(content_bytes),
                content_type='application/jsonl'
            )
            return f"✅ Saved {len(sources)} sources to s3://{self.bucket_name}/{s3_key}\n📊 Total: {len(sources)} sources\nUse: read_file('{file_path}')"
        except S3Error as e:
            return f"❌ Write failed: {e}"
        except Exception as e:
            return f"❌ Write failed: {e}"


class EditSourcesToolS3(BaseSourceToolS3):
    """Tool for appending new sources to existing source files in S3."""
    
    def edit_sources(
        self,
        urls: List[str],
        file_path: str,
        runtime: ToolRuntime
    ) -> str:
        """Append new extracted sources to an existing .jsonl file in S3.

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
        
        # Strip leading slashes to ensure path is clean
        file_path = file_path.lstrip('/')
        
        # Build S3 key
        user_id = runtime.context.get("user_id")
        session_id = runtime.context.get("session_id")
        s3_key = self._build_s3_key(user_id, session_id, file_path)
        
        if not s3_key.endswith('.jsonl'):
            s3_key = s3_key.rstrip('.jsonl') + '.jsonl'
        
        # Check if file exists
        try:
            self.client.stat_object(self.bucket_name, s3_key)
        except S3Error as e:
            if e.code == 'NoSuchKey':
                return f"❌ File not found: s3://{self.bucket_name}/{s3_key}\nCreate first: write_sources(..., '{file_path}')"
            return f"❌ Error checking file: {e}"
        
        # Get existing URLs from the file
        existing_urls = self.get_existing_urls(s3_key)
        
        # Filter out URLs that already exist in the file
        new_urls = [url for url in urls if url.strip().lower() not in existing_urls]
        
        if not new_urls:
            return f"❌ All {len(urls)} URLs already exist in {s3_key}. No new sources to add."
        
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
        
        # Read existing content
        try:
            response = self.client.get_object(self.bucket_name, s3_key)
            existing_content = response.read().decode('utf-8')
            response.close()
            response.release_conn()
        except S3Error as e:
            return f"❌ Failed to read existing file: {e}"
        
        # Append new sources
        jsonl_content = '\n'.join(json.dumps(s, ensure_ascii=False) for s in new_sources)
        combined_content = existing_content.rstrip('\n') + '\n' + jsonl_content
        
        try:
            content_bytes = combined_content.encode('utf-8')
            self.client.put_object(
                self.bucket_name,
                s3_key,
                BytesIO(content_bytes),
                length=len(content_bytes),
                content_type='application/jsonl'
            )
            
            # Count total lines
            total = len([line for line in combined_content.split('\n') if line.strip()])
            
            skip_msg = f"\n⏭️  Skipped {skipped_count} duplicate URL(s)" if skipped_count > 0 else ""
            return f"✅ Appended {len(new_sources)} sources to s3://{self.bucket_name}/{s3_key}\n📊 Total: {total} sources{skip_msg}"
        except S3Error as e:
            return f"❌ Append failed: {e}"
        except Exception as e:
            return f"❌ Append failed: {e}"



class SourceToolMiddlewareS3(AgentMiddleware):
    """Middleware for source tools."""
    
    def __init__(self):
        super().__init__()

        self.tools = self._get_source_tools()

    def _get_source_tools(self) -> list[BaseTool]:
        """Get all source tools."""
        
        self.write_tool = WriteSourcesToolS3()
        self.edit_tool = EditSourcesToolS3()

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