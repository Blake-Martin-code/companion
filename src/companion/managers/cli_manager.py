# from tools.source_tools_s3 import WriteSourcesToolS3, EditSourcesToolS3, SourceToolInput
from companion.tools.source_tools import WriteSourcesTool, EditSourcesTool, SourceToolInput
from deepagents.backends import CompositeBackend, StateBackend, StoreBackend
from langchain_core.messages import AIMessage, ToolMessage, AIMessageChunk
from companion.backend.filesystem import make_user_filesystem_backend
from companion.helpers.terminal_printer import TerminalDictPrinter
from companion.states.state_objects import ChatAgentContext
from langgraph.graph.state import CompiledStateGraph
from langgraph.checkpoint.memory import MemorySaver
from deepagents.backends import FilesystemBackend
from langgraph.store.memory import InMemoryStore
from companion.backend.s3 import make_s3_backend
from langchain_core.tools import StructuredTool
from deepagents import create_deep_agent
from langchain_openai import ChatOpenAI
from dotenv import load_dotenv
from typing import Literal
import subprocess
import warnings
import shutil
import time
import uuid
import os

warnings.filterwarnings("ignore", message=".*Pydantic serializer warnings.*")

printer = TerminalDictPrinter()

class CompanionCLI:
    def __init__(self, agent: CompiledStateGraph, stream_mode: list, config: dict, context: ChatAgentContext, root_dir: str):
        self.agent = agent
        self.stream_mode = stream_mode
        self.config = config
        self.context = context
        self.user_id = context.get("user_id")
        self.session_id = context.get("session_id")
        self.root_dir = root_dir
    
    def extract_updates(self, event):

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

    def extract_subagent_tool(self, tool_id, event):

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

    def print_subagent_toolcalls(self, tool_call):
        if tool_call.get('name') == "write_todos":
            printer.print_dicts(tool_call.get('args').get('todos'), color = "magenta")
        
        elif tool_call.get('name') == "glob":
            pattern = tool_call.get('args').get('pattern')
            printer.print_other(f"\tGlobbed Files: {pattern}", color = "yellow")
        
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


    def print_main_agent_toolcalls(self, tool_call):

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


    def run_agent(self, user_input):

        current_tool_id = None
        streaming = False
        
        printer.start()
        try:
            for event in self.agent.stream({"messages": [{"role": "user", "content": user_input}]}, stream_mode=self.stream_mode, config=self.config, subgraphs=True, context=self.context):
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
                    tool_calls = self.extract_subagent_tool(tool_id, event)
                    if tool_calls:
                        for tool_call in tool_calls or []:
                            self.print_subagent_toolcalls(tool_call)

                elif event_type == "updates":
                    if streaming:
                        streaming = False
                        printer.end_stream()
                    content, tool_calls = self.extract_updates(event)
                    
                    for tool_call in tool_calls or []:
                        self.print_main_agent_toolcalls(tool_call)
                
                elif event_type == "messages":
                    message_event = event[0]
                    if isinstance(message_event, AIMessageChunk):
                        if not streaming:
                            streaming = True
                            printer.stream_token("Agent: ", color = "green")
                        if message_event.content and message_event.content[-1].get('type') == 'text':
                            printer.stream_token(message_event.content[-1].get('text'), color = "green")
        finally:
            if streaming:
                printer.end_stream()
            printer.stop()


    def list_directory(self):
        printer.print_other(f"Listing directory:", color = "white")
        result = subprocess.run(["tree", os.path.join(self.root_dir, self.user_id, self.session_id)], capture_output=True, text=True)
        printer.print_other(result.stdout, color = "yellow")


    def cat_file(self, command):

        if len(command) < 2:
            printer.print_other(f"Usage: /cat <file_path>", color = "red")

        file_path = os.path.join(self.root_dir, self.user_id, self.session_id, command[1])
        if not os.path.exists(file_path):
            printer.print_other(f"File not found: {file_path}", color = "red")
            return

        with open(file_path, "r") as file:
            printer.print_other(file.read(), color = "yellow")



    def parse_command(self, command):
        command = command[1:].split(" ")
        match command[0]:
            case "ls":
                self.list_directory()
            case "cat":
                self.cat_file(command)
            case "restart":
                self.restart_agent()
            case "delete":
                self.delete_session()
            case _:
                printer.print_other(f"Unknown command: {command[0]}", color = "red")
    
    def restart_agent(self):
        printer.print_other(f"Restarting agent...", color = "yellow")
        time.sleep(2)
        self.config["configurable"]["thread_id"] = str(uuid.uuid4())
        printer.clear_and_reset()

    def delete_session(self):
        printer.print_other(f"Deleting session...", color = "yellow")
        time.sleep(2)
        shutil.rmtree(os.path.join(self.root_dir, self.user_id, self.session_id))
        printer.clear_and_reset()

    def run(self):
        while True:
            user_input = input("User: ")
            if user_input == '/q' or user_input == '/quit':
                break
            if user_input.startswith("/"):
                self.parse_command(user_input)
                continue
            self.run_agent(user_input)