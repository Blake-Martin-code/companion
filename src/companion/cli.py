from companion.states.state_objects import ChatAgentContext
from companion.managers.cli_manager import CompanionCLI
import argparse
import uuid
import os

from companion.agent.companion import CompanionAgent


def main():
    # Parse command line arguments
    parser = argparse.ArgumentParser(description="Companion CLI")
    parser.add_argument("--user", type=str, default="default.user", help="User ID")
    parser.add_argument("--session", type=str, default="session_default", help="Session ID")
    args = parser.parse_args()

    config = {
        "configurable": {
            "thread_id": str(uuid.uuid4())
        }
    }

    user_id = args.user
    session_id = args.session
    context = ChatAgentContext(user_id=user_id, session_id=session_id)

    companion = CompanionAgent()

    stream_mode = [
        "updates", 
        "messages", 
    ]

    root_dir = os.getenv("ROOT_DIR")

    cli = CompanionCLI(companion.get_agent(), stream_mode, config, context, root_dir)
    cli.run()

if __name__ == "__main__":
    main()

