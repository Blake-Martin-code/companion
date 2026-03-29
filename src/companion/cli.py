from companion.states.state_objects import ChatAgentContext
from companion.managers.cli_manager import CompanionCLI
import argparse
import uuid
import time
import os
import sys

from companion.agent.companion import CompanionAgent
from companion.config import get_settings


def get_root_dir():
    """Ensure ROOT_DIR is set and return it."""
    root_dir = get_settings().root_dir
    if not root_dir:
        print("Error: ROOT_DIR environment variable is not set.")
        sys.exit(1)
    return root_dir


def list_options(path, label):
    """List subdirectories in the given path."""
    print(f"Available {label}:")
    try:
        if os.path.exists(path):
            options = [d for d in os.listdir(path) if os.path.isdir(os.path.join(path, d))]
            if options:
                for opt in options:
                    print(f"  - {opt}")
            else:
                print(f"  No {label} available.")
        else:
            print(f"  No {label} available (directory not found).")
    except OSError:
        print(f"  Error listing {label}.")


def select_user(root_dir, user_arg):
    """Select user ID interactively if not provided."""
    if user_arg is not None:
        return user_arg

    list_options(root_dir, f"users in {root_dir}")
    
    user_input = input("User ID [default.user]: ").strip()
    return user_input if user_input else "default.user"


def select_session(root_dir, user_id, session_arg):
    """Select session ID interactively if not provided."""
    if session_arg is not None:
        return session_arg

    user_path = os.path.join(root_dir, user_id)
    list_options(user_path, f"sessions for {user_id}")

    session_input = input("Session ID [default.session]: ").strip()
    return session_input if session_input else "default.session"


def main():
    # Check ROOT_DIR first
    root_dir = get_root_dir()

    # Parse command line arguments
    parser = argparse.ArgumentParser(description="Companion CLI")
    parser.add_argument("--user", type=str, default=None, help="User ID")
    parser.add_argument("--session", type=str, default=None, help="Session ID")
    args = parser.parse_args()

    # Interactive Selection
    user_id = select_user(root_dir, args.user)
    session_id = select_session(root_dir, user_id, args.session)

    config = {
        "configurable": {
            "thread_id": str(uuid.uuid4())
        }
    }

    context = ChatAgentContext(user_id=user_id, session_id=session_id)

    companion = CompanionAgent()

    stream_mode = [
        "updates", 
        "messages", 
    ]
    
    # Clear screen before starting the main CLI loop
    print("Logging in...")
    time.sleep(3)
    os.system('cls' if os.name == 'nt' else 'clear')

    cli = CompanionCLI(companion.get_agent(), stream_mode, config, context, root_dir)
    cli.run()


if __name__ == "__main__":
    main()
