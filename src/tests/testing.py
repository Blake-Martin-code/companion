from deepagents.backends import CompositeBackend, StateBackend, StoreBackend
from tools.source_tools import write_sources, edit_sources
from langchain_core.messages import AIMessage, ToolMessage
from helpers.terminal_printer import TerminalDictPrinter
from langgraph.checkpoint.memory import MemorySaver
from deepagents.backends import FilesystemBackend
from langgraph.store.memory import InMemoryStore
from deepagents import create_deep_agent
from langchain_openai import ChatOpenAI
from tavily import TavilyClient
from dotenv import load_dotenv
from typing import Literal
import os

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

chat_instructions = open("./prompts/chat.md", "r").read()

# System prompt to steer the agent to be an expert researcher
research_instructions = open("./prompts/research.md", "r").read()

report_instructions = open("./prompts/report.md", "r").read()

research_subagent = {
    "name": "research-agent",
    "description": "Performs indepth research on a given topic and returns a breakdown of what was done, key findings, and files created.",
    "system_prompt": research_instructions,
    "tools": [internet_search, write_sources, edit_sources],
    # "model": "openai:gpt-4o",  # Optional override, defaults to main agent model
}

report_subagent = {
    "name": "report-agent",
    "description": "Generates a report based on research that has been done and is available in the sources.md file.",
    "system_prompt": report_instructions,
    "tools": [],
}




backend = FilesystemBackend(root_dir=os.getenv("SOURCES_DIR"), virtual_mode=True)
# composite_backend = lambda rt: CompositeBackend(
#     default=StateBackend(rt),
#     routes={
#         "/notes/": StoreBackend(rt),
#         "//": StoreBackend(rt),
#     }
# )

subagents = [research_subagent, report_subagent]
checkpointer = MemorySaver()

agent = create_deep_agent(
    model=llm,
    tools=[],
    system_prompt=chat_instructions,
    subagents=subagents,
    backend=backend,
    checkpointer=checkpointer,
)

config = {
    "configurable": {
        "thread_id": "123"
    }
}

stream_mode = [
    "updates", 
    # "messages", 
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
        # print(f"\t \033[38;5;208m Wrote Todos:\033[0m")
        printer.print_dicts(tool_call.get('args').get('todos'), color = "yellow")
        # for todo in tool_call.get('args').get('todos'):
        #     print(f"\t\t \033[38;5;208m {todo.get('status')} - {todo.get('content')}\033[0m")
    
    elif tool_call.get('name') == "glob":
        # print(f"\t \033[38;5;208m Globbed Files: {tool_call}\033[0m")
        printer.print_other(f"\tGlobbed Files: {tool_call}", color = "yellow")
    
    elif tool_call.get('name') == "read_file":
        file_path = tool_call.get('args').get('file_path')
        # print(f"\t \033[38;5;208m Read File: {file_path}\033[0m")
        printer.print_other(f"\tRead File: {file_path}", color = "yellow")
    
    elif tool_call.get('name') == "write_file":
        file_path = tool_call.get('args').get('file_path')
        # print(f"\t \033[38;5;208m Wrote File: {file_path}\033[0m")
        printer.print_other(f"\tWrote File: {file_path}", color = "yellow")
    
    elif tool_call.get('name') == "write_sources":
        file_path = tool_call.get('args').get('file_path')
        # print(f"\t \033[38;5;208m Wrote Sources: {file_path}\033[0m")
        printer.print_other(f"\tWrote Sources: {file_path}", color = "yellow")
    
    elif tool_call.get('name') == "edit_sources":
        file_path = tool_call.get('args').get('file_path')
        # print(f"\t \033[38;5;208m Edited Sources: {file_path}\033[0m")
        printer.print_other(f"\tEdited Sources: {file_path}", color = "yellow")
    
    elif tool_call.get('name') == "edit_file":
        file_path = tool_call.get('args').get('file_path')
        # print(f"\t \033[38;5;208m Edited File: {file_path}\033[0m")
        printer.print_other(f"\tEdited File: {file_path}", color = "yellow")
    
    elif tool_call.get('name') == "internet_search":
        query = tool_call.get('args').get('query')
        # print(f"\t \033[38;5;208m Searched Internet: {query}\033[0m")
        printer.print_other(f"\tSearched Internet: {query}", color = "yellow")
    
    elif tool_call.get('name') == 'ls':
        directory = tool_call.get('args').get('path')
        # print(f"\t \033[38;5;208m Listed Directory: {directory}\033[0m")
        printer.print_other(f"\tListed Directory: {directory}", color = "yellow")

    else:
        # print(f"\t \033[38;5;208m {tool_call}\033[0m")
        printer.print_other(f"\t{tool_call}", color = "yellow")
    # print(f"\033[38;5;208m {tool_call}\033[0m")
    


def run_agent(user_input):

    current_tool_id = None

    for event in agent.stream({"messages": [{"role": "user", "content": user_input}]}, stream_mode=stream_mode, config=config, subgraphs=True):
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
            tool_calls = extract_subagent_tool(tool_id, event)
            if tool_calls:
                for tool_call in tool_calls or []:
                    print_subagent_toolcalls(tool_call)

        elif event_type == "updates":
            content, tool_calls = extract_updates(event)
            
            if content is not None:
                # print()
                # print(f"\033[92m{content}\033[0m")
                printer.print_other("", color = "green")
                printer.print_other(content, color = "green")
            for tool_call in tool_calls or []:
                if tool_call.get('name') == "task":
                    # print(f"\033[93m{tool_call.get('name')}: {tool_call.get('args').get('subagent_type')}\033[0m")
                    # print('\033[38;5;208mSubagent Tool Calls:\033[0m')
                    printer.print_other(f"{tool_call.get('name')}: {tool_call.get('args').get('subagent_type')}", color = "red")
                    printer.print_other("Subagent Tool Calls:", color = "yellow")
                else:
                    # print(f"\033[93m{tool_call}\033[0m")
                    printer.print_other(f"{tool_call}", color = "cyan")

# I want to perform research that will help me write a report on Langgraph. Lets first start by researching what Langgraph is.

while True:
    user_input = input("User: ")
    if user_input == 'q' or user_input == 'quit':
        break

    run_agent(user_input)
