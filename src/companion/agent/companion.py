from langchain.agents.middleware import ContextEditingMiddleware, ClearToolUsesEdit
from deepagents.backends import CompositeBackend, StateBackend, StoreBackend
from langchain_core.messages import AIMessage, ToolMessage, AIMessageChunk
from companion.backend.filesystem import make_user_filesystem_backend
from companion.tools.source_tools_s3 import SourceToolMiddlewareS3
from companion.tools.source_tools import SourceToolMiddleware
from companion.states.state_objects import ChatAgentContext
from langchain_aws import ChatBedrock, ChatBedrockConverse
from companion.tools.web_search import WebSearchMiddleware
from companion.managers.cli_manager import CompanionCLI
from langgraph.checkpoint.memory import MemorySaver
from deepagents.backends import FilesystemBackend
from companion.backend.s3 import make_s3_backend
from langgraph.store.memory import InMemoryStore
from langchain_core.tools import StructuredTool
from deepagents import create_deep_agent
from langchain_openai import ChatOpenAI
from dotenv import load_dotenv
from typing import Literal
from pathlib import Path
import subprocess
import argparse
import warnings
import httpx
import json
import os

warnings.filterwarnings("ignore", message=".*Pydantic serializer warnings.*")

load_dotenv(override=True, dotenv_path=".env")

API_KEY = os.getenv("API_KEY")
MODEL_ID = os.getenv("MODEL_ID")
MODEL_URL = os.getenv("MODEL_URL")
USE_SSL = os.getenv("USE_SSL", "false")

cert_path = os.environ['CERT_PATH']
if not Path(cert_path).exists():
    raise FileNotFoundError(f"Certificate not found: {cert_path}")

os.environ['AWS_CA_BUNDLE'] = cert_path
os.environ['REQUESTS_CA_BUNDLE'] = cert_path

if USE_SSL is not True:

    import requests
    import urllib3

    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    original_request = requests.Session.request

    def patched_request(self, *args, **kwargs):
        kwargs['verify'] = False
        return original_request(self, *args, **kwargs)

    requests.Session.request=patched_request
    

class CompanionAgent:

    def __init__(self):
        self.package_root = Path(__file__).resolve().parent.parent

        self.file_system = json.load(open(self.package_root / "config" / "filesystem.json"))
        self.write_deny_prefixes = json.load(open(self.package_root / "config" / "write_deny_prefixes.json"))

        self.filesystem_structure_prompt = self._create_filesystem_structure_prompts(self.file_system)
        
        # self.llm = ChatOpenAI(
        #     model=MODEL_ID,
        #     openai_api_base=MODEL_URL,
        #     openai_api_key=API_KEY,
        #     temperature=0.15,
        #     http_client=httpx.Client(verify=False, timeout=30.0) if USE_SSL == "false" else None,
        #     http_async_client=httpx.AsyncClient(verify=False, timeout=30.0) if USE_SSL == "false" else None,
        # )
        self.llm = ChatBedrockConverse(
            model_id=MODEL_ID,
            region_name=os.environ['AWS_REGION'],
            credentials_profile_name=os.environ['AWS_PROFILE'],
        )

        self._create_instructions_prompts()
        self._create_companion()
    
    def _create_filesystem_structure_prompts(self,filesystem: dict):
        prompt = ""
        for path, description in filesystem.items():
            prompt += f"\t{path} -> {description}\n"
        return prompt
    
    def _create_instructions_prompts(self):
        prompts_dir = self.package_root / "prompts"

        self.chat_instructions = open(prompts_dir / "chat.md", "r").read().format(
            default_directory_structure=self.filesystem_structure_prompt
        )
        self.research_instructions = open(prompts_dir / "research.md", "r").read().format(
            default_directory_structure=self.filesystem_structure_prompt
        )
        self.report_instructions = open(prompts_dir / "report.md", "r").read().format(
            default_directory_structure=self.filesystem_structure_prompt
        )
    
    def _create_companion(self):

        research_subagent = {
            "name": "research-agent",
            "description": "Performs indepth research on a given topic and returns a breakdown of what was done, key findings, and files created.",
            "system_prompt": self.research_instructions,
            "tools": [],
            "middleware": [
                WebSearchMiddleware(),
                SourceToolMiddleware(),
                # SourceToolMiddlewareS3(),
                ContextEditingMiddleware(
                    edits=[
                        ClearToolUsesEdit(
                            trigger=100_000,
                            keep=5
                        )
                    ]
                )
            ],
        }

        report_subagent = {
            "name": "report-agent",
            "description": "Expert at report writing and editing. Excels at using the information stored in the file system to generate and edit reports.",
            "system_prompt": self.report_instructions,
            "tools": [],
            "middleware": [
                ContextEditingMiddleware(
                    edits=[
                        ClearToolUsesEdit(
                            trigger=100_000,
                            keep=5
                        )
                    ]
                )
            ],
        }

        # create local memory checkpointer
        checkpointer = MemorySaver()

        # Create a backend factory that includes the filesystem dictionary
        backend_factory = lambda runtime: make_user_filesystem_backend(runtime, filesystem=self.file_system, write_deny_prefixes=self.write_deny_prefixes)
        # backend_factory = lambda runtime: make_s3_backend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes)

        self.agent = create_deep_agent(
            model=self.llm,
            tools=[],
            system_prompt=self.chat_instructions,
            subagents=[
                research_subagent, 
                report_subagent
            ],
            store=InMemoryStore(),
            backend=backend_factory,
            checkpointer=checkpointer,
            context_schema=ChatAgentContext,
            middleware=[
                ContextEditingMiddleware(
                    edits=[
                        ClearToolUsesEdit(
                            trigger=100_000,
                            keep=15
                        )
                    ]
                )
            ]
        )

    def get_agent(self):
        return self.agent