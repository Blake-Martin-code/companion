from langchain.tools import tool, ToolRuntime
from langchain_core.tools import tool
from typing import List, Optional
from tavily import TavilyClient
from dotenv import load_dotenv
from datetime import datetime
import json
import os

load_dotenv(override=True, dotenv_path="/home/blake-martin/Desktop/repos/companion/.env")

TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")
tavily = TavilyClient(api_key=TAVILY_API_KEY)

ROOT_DIR = os.path.join(os.getenv("ROOT_DIR"))



@tool
def write_sources(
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
    # Strip leading slashes to ensure os.path.join works correctly
    file_path = file_path.lstrip('/')
    full_path = os.path.join(ROOT_DIR, runtime.context.get("user_id"), runtime.context.get("session_id"), file_path)
    if not full_path.endswith('.jsonl'):
        full_path = full_path.rstrip('.jsonl') + '.jsonl'
    
    # Extract sources
    sources = []
    for i, url in enumerate(urls, 1):
        try:
            results = tavily.extract(url, format='markdown').get("results", {})
            for result in results:
                source = {
                    "title": result.get("title", f"No title"),
                    "url": url,
                    "content": result.get("raw_content", ""),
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

@tool
def edit_sources(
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
    # Strip leading slashes to ensure os.path.join works correctly
    file_path = file_path.lstrip('/')
    full_path = os.path.join(ROOT_DIR, runtime.context.get("user_id"), runtime.context.get("session_id"), file_path)
    if not full_path.endswith('.jsonl'):
        full_path = full_path.rstrip('.jsonl') + '.jsonl'
    
    if not os.path.exists(full_path):
        return f"❌ File not found: {full_path}\nCreate first: write_sources(..., '{file_path}')"
    
    # Extract new sources
    new_sources = []
    for i, url in enumerate(urls, 1):
        try:
            results = tavily.extract(url, format='markdown').get("results", {})
            for result in results:
                source = {
                    "title": result.get("title", f"No title"),
                    "url": url,
                    "content": result.get("raw_content", ""),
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
        
        return f"✅ Appended {len(new_sources)} sources to {full_path}\n📊 Total: {total} sources"
    except Exception as e:
        return f"❌ Append failed: {e}"