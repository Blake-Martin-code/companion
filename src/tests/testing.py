from tools.source_tools import WriteSourcesTool, EditSourcesTool, SourceToolInput
# from tools.source_tools_s3 import WriteSourcesToolS3, EditSourcesToolS3, SourceToolInput
from deepagents.backends import CompositeBackend, StateBackend, StoreBackend
from langchain_core.messages import AIMessage, ToolMessage, AIMessageChunk
from langchain_core.tools import StructuredTool
from backend.filesystem import make_user_filesystem_backend
from backend.s3 import make_s3_backend
from helpers.terminal_printer import TerminalDictPrinter
from langgraph.checkpoint.memory import MemorySaver
from states.state_objects import ChatAgentContext
from deepagents.backends import FilesystemBackend
from langgraph.store.memory import InMemoryStore
from deepagents import create_deep_agent
from langchain_openai import ChatOpenAI
from tavily import TavilyClient
from dotenv import load_dotenv
from typing import Literal
import subprocess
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

chat_instructions = open("./prompts/chat.md", "r").read().format(default_directory_structure=filesystem_structure_prompt)

# System prompt to steer the agent to be an expert researcher
research_instructions = open("./prompts/research.md", "r").read().format(default_directory_structure=filesystem_structure_prompt)

report_instructions = open("./prompts/report.md", "r").read().format(default_directory_structure=filesystem_structure_prompt)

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

user_id = "blake.martin"
session_id = "session_1234"
context = ChatAgentContext(user_id=user_id, session_id=session_id)

stream_mode = [
    "updates", 
    "messages", 
    # "values"
]

def extract_updates(event):

    content = None
    tool_calls = None
    
    if "model" in event:
        messages = event["model"]["messages"]
        ai_message = messages[-1]
        if isinstance(ai_message, AIMessage):
            content = ai_message.content
            tool_calls = ai_message.tool_calls
            return content, tool_calls
    
    return content, tool_calls

def extract_subagent_tool(tool_id, event):

    tool_calls = []
    if "model" in event:
        model = event["model"]
        if "messages" in model:
            messages = model["messages"]
            for message in messages:
                if isinstance(message, AIMessage):
                    for tool_call in message.tool_calls:
                        tool_calls.append({
                            "name": tool_call.get('name'),
                            "id": tool_call.get('id'),
                            "args": tool_call.get('args'),
                        })
    return tool_calls

def print_subagent_toolcalls(tool_call):
    if tool_call.get('name') == "write_todos":
        printer.print_dicts(tool_call.get('args').get('todos'), color = "magenta")
    
    elif tool_call.get('name') == "glob":
        printer.print_other(f"\tGlobbed Files: {tool_call}", color = "yellow")
    
    elif tool_call.get('name') == "grep":
        pattern = tool_call.get('args').get('pattern')
        printer.print_other(f"\tGrepped: {pattern}", color = "yellow")
    
    elif tool_call.get('name') == "read_file":
        file_path = tool_call.get('args').get('file_path')
        printer.print_other(f"\tRead File: {file_path}", color = "yellow")
    
    elif tool_call.get('name') == "write_file":
        file_path = tool_call.get('args').get('file_path')
        printer.print_other(f"\tWrote File: {file_path}", color = "yellow")
    
    elif tool_call.get('name') == "write_sources":
        file_path = tool_call.get('args').get('file_path')
        printer.print_other(f"\tWrote Sources: {file_path}", color = "yellow")
    
    elif tool_call.get('name') == "edit_sources":
        file_path = tool_call.get('args').get('file_path')
        printer.print_other(f"\tEdited Sources: {file_path}", color = "yellow")
    
    elif tool_call.get('name') == "edit_file":
        file_path = tool_call.get('args').get('file_path')
        printer.print_other(f"\tEdited File: {file_path}", color = "yellow")
    
    elif tool_call.get('name') == "internet_search":
        query = tool_call.get('args').get('query')
        printer.print_other(f"\tSearched Internet: {query}", color = "yellow")
    
    elif tool_call.get('name') == 'ls':
        directory = tool_call.get('args').get('path')
        printer.print_other(f"\tListed Directory: {directory}", color = "yellow")

    else:
        printer.print_other(f"\t{tool_call}", color = "yellow")


def print_main_agent_toolcalls(tool_call):

    if tool_call.get('name') == "task":
        printer.print_other(f"{tool_call.get('name')}: {tool_call.get('args').get('subagent_type')}", color = "red")
        printer.print_other("Subagent Tool Calls:", color = "yellow")
    elif tool_call.get('name') == "write_todos":
        for todo in tool_call.get('args').get('todos'):
            printer.print_other(f"\t{todo.get('status')}: {todo.get('content')}", color = "magenta")
    elif tool_call.get('name') == "internet_search":
        query = tool_call.get('args').get('query')
        printer.print_other(f"\tSearched Internet: {query}", color = "cyan")
    elif tool_call.get('name') == "ls":
        directory = tool_call.get('args').get('path')
        printer.print_other(f"\tListed Directory: {directory}", color = "cyan")
    elif tool_call.get('name') == "read_file":
        file_path = tool_call.get('args').get('file_path')
        printer.print_other(f"\tRead File: {file_path}", color = "cyan")
    elif tool_call.get('name') == "write_file":
        file_path = tool_call.get('args').get('file_path')
        printer.print_other(f"\tWrote File: {file_path}", color = "cyan")
    elif tool_call.get('name') == "edit_file":
        file_path = tool_call.get('args').get('file_path')
        printer.print_other(f"\tEdited File: {file_path}", color = "cyan")
    elif tool_call.get('name') == "grep":
        pattern = tool_call.get('args').get('pattern')
        printer.print_other(f"\tGrepped: {pattern}", color = "cyan")
    elif tool_call.get('name') == "glob":
        pattern = tool_call.get('args').get('pattern')
        printer.print_other(f"\tGlobbed: {pattern}", color = "cyan")
    else:
        printer.print_other(f"\t{tool_call}", color = "cyan")


def run_agent(user_input, context):

    current_tool_id = None
    streaming = False

    for event in agent.stream({"messages": [{"role": "user", "content": user_input}]}, stream_mode=stream_mode, config=config, subgraphs=True, context=context):
        # print(event, "\n------")
        tool = event[0]
        tool_id = event[0][0].split(":")[-1] if tool else None
        event_type = event[1]
        event = event[2]
        if tool_id is not None:
            if current_tool_id != tool_id:
                printer.set_starting_point()
            current_tool_id = tool_id
            
        # continue

        if tool is not None and tool_id is not None:
            if streaming:
                streaming = False
                printer.end_stream()
            tool_calls = extract_subagent_tool(tool_id, event)
            if tool_calls:
                for tool_call in tool_calls or []:
                    print_subagent_toolcalls(tool_call)

        elif event_type == "updates":
            if streaming:
                streaming = False
                printer.end_stream()
            content, tool_calls = extract_updates(event)
            
            for tool_call in tool_calls or []:
                print_main_agent_toolcalls(tool_call)
        
        elif event_type == "messages":
            message_event = event[0]
            if isinstance(message_event, AIMessageChunk):
                if not streaming:
                    streaming = True
                    printer.stream_token("Agent: ", color = "green")
                printer.stream_token(message_event.content, color = "green")


def list_directory():
    printer.print_other(f"Listing directory:", color = "white")
    result = subprocess.run(["tree", os.path.join(os.getenv("ROOT_DIR"), user_id, session_id)], capture_output=True, text=True)
    printer.print_other(result.stdout, color = "yellow")


def cat_file(command):

    if len(command) < 2:
        printer.print_other(f"Usage: /cat <file_path>", color = "red")

    file_path = os.path.join(os.getenv("ROOT_DIR"), user_id, session_id, command[1])
    if not os.path.exists(file_path):
        printer.print_other(f"File not found: {file_path}", color = "red")
        return

    with open(file_path, "r") as file:
        printer.print_other(file.read(), color = "yellow")



def parse_command(command):
    command = command[1:].split(" ")
    match command[0]:
        case "ls":
            list_directory()
        case "cat":
            cat_file(command)
        case _:
            printer.print_other(f"Unknown command: {command[0]}", color = "red")
    

# I want to perform research that will help me write a report on Langgraph. Lets first start by researching what Langgraph is.

while True:
    user_input = input("User: ")

    if user_input == '/q' or user_input == '/quit':
        break

    if user_input.startswith("/"):
        parse_command(user_input)
        continue

    run_agent(user_input, context)
