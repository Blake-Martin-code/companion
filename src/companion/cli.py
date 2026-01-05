# from companion.tools.source_tools_s3 import WriteSourcesToolS3, EditSourcesToolS3, SourceToolInput
from companion.tools.source_tools import WriteSourcesTool, EditSourcesTool, SourceToolInput
from deepagents.backends import CompositeBackend, StateBackend, StoreBackend
from langchain_core.messages import AIMessage, ToolMessage, AIMessageChunk
from companion.backend.filesystem import make_user_filesystem_backend
from companion.helpers.terminal_printer import TerminalDictPrinter
from companion.states.state_objects import ChatAgentContext
from companion.managers.cli_manager import CompanionCLI
from langgraph.checkpoint.memory import MemorySaver
from deepagents.backends import FilesystemBackend
from companion.backend.s3 import make_s3_backend
from langgraph.store.memory import InMemoryStore
from langchain_core.tools import StructuredTool
from deepagents import create_deep_agent
from langchain_openai import ChatOpenAI
from tavily import TavilyClient
from dotenv import load_dotenv
from typing import Literal
import subprocess
import argparse
import warnings
import os


warnings.filterwarnings("ignore", message=".*Pydantic serializer warnings.*")

load_dotenv(override=True, dotenv_path="/home/blake-martin/Desktop/repos/companion/.env")

TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")
API_KEY = os.getenv("API_KEY")
MODEL_ID = os.getenv("MODEL_ID")
MODEL_URL = os.getenv("MODEL_URL")

tavily_client = TavilyClient(api_key=TAVILY_API_KEY)

printer = TerminalDictPrinter()


# Web search tool
def internet_search(
    query: str,
    max_results: int = 5,
    topic: Literal["general", "news", "finance"] = "general",
    include_raw_content: bool = False,
):
    """Run a web search"""
    return tavily_client.search(
        query,
        max_results=max_results,
        include_raw_content=include_raw_content,
        topic=topic,
    )

llm = ChatOpenAI(
    model=MODEL_ID,
    openai_api_base=MODEL_URL,
    openai_api_key=API_KEY,
    temperature=0.15
)

def create_filesystem_structure_prompts(filesystem: dict):
    prompt = ""
    for path, description in filesystem.items():
        prompt += f"\t{path} -> {description}\n"
    return prompt

filesystem = {
    "/sources": "Source .jsonl files are stored here. Any new source files should be added here.",
    "/artifacts": "Artifacts and reports are stored here. Any new artifacts and reports should be added here.",
    "/notes": "Notes are stored here. Any new notes should be added here. Notes are used to store information that will help guide the agent's research and report writing. They can be agent defined or user defined.",
    "/uploads": "User uploads are stored here. You can read files here that users upload for you to reference. This is a read only directory.",
}

write_deny_prefixes = {
    "sources": "This directory is used to store source .jsonl files. Only the write_sources and edit_sources tools can write to this directory.",
    "uploads": "This directory is used to store user uploads. This is a read only directory.",
}

filesystem_structure_prompt = create_filesystem_structure_prompts(filesystem)

# Get the directory where the script is located
script_dir = os.path.dirname(os.path.abspath(__file__))
prompts_dir = os.path.join(script_dir, "prompts")

chat_instructions = open(os.path.join(prompts_dir, "chat.md"), "r").read().format(default_directory_structure=filesystem_structure_prompt)

# System prompt to steer the agent to be an expert researcher
research_instructions = open(os.path.join(prompts_dir, "research.md"), "r").read().format(default_directory_structure=filesystem_structure_prompt)

report_instructions = open(os.path.join(prompts_dir, "report.md"), "r").read().format(default_directory_structure=filesystem_structure_prompt)

# Instantiate source tool services
write_sources_service = WriteSourcesTool()
edit_sources_service = EditSourcesTool()

# write_sources_service = WriteSourcesTool()
# edit_sources_service = EditSourcesToolS3()

# Create StructuredTool instances from the service methods
write_sources = StructuredTool.from_function(
    func=write_sources_service.write_sources,
    name="write_sources",
    description="Write a new .jsonl source file containing extracted content from multiple URLs.",
    args_schema=SourceToolInput
)

edit_sources = StructuredTool.from_function(
    func=edit_sources_service.edit_sources,
    name="edit_sources",
    description="Append new extracted sources to an existing .jsonl file.",
    args_schema=SourceToolInput
)

research_subagent = {
    "name": "research-agent",
    "description": "Performs indepth research on a given topic and returns a breakdown of what was done, key findings, and files created.",
    "system_prompt": research_instructions,
    "tools": [internet_search, write_sources, edit_sources],
    # "model": "openai:gpt-4o",  # Optional override, defaults to main agent model
}

report_subagent = {
    "name": "report-agent",
    "description": "Expert at report writing and editing. Excels at using the information stored in the file system to generate and edit reports.",
    "system_prompt": report_instructions,
    "tools": [],
}


subagents = [research_subagent, report_subagent]
checkpointer = MemorySaver()

# Create a backend factory that includes the filesystem dictionary
backend_factory = lambda runtime: make_user_filesystem_backend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes)
# backend_factory = lambda runtime: make_s3_backend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes)

agent = create_deep_agent(
    model=llm,
    tools=[],
    system_prompt=chat_instructions,
    subagents=subagents,
    store=InMemoryStore(),
    backend=backend_factory,
    checkpointer=checkpointer,
    context_schema=ChatAgentContext,
)

config = {
    "configurable": {
        "thread_id": "thread_1"
    }
}

def main():
    # Parse command line arguments
    parser = argparse.ArgumentParser(description="Companion CLI")
    parser.add_argument("--user", type=str, default="default.user", help="User ID")
    parser.add_argument("--session", type=str, default="session_default", help="Session ID")
    args = parser.parse_args()

    user_id = args.user
    session_id = args.session
    context = ChatAgentContext(user_id=user_id, session_id=session_id)

    stream_mode = [
        "updates", 
        "messages", 
    ]

    root_dir = os.getenv("ROOT_DIR")

    cli = CompanionCLI(agent, stream_mode, config, context, root_dir)
    cli.run()

if __name__ == "__main__":
    main()
