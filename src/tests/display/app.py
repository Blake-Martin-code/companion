import streamlit as st
import argparse
import sys
import json
import glob
import os

# Page configuration
st.set_page_config(page_title="JSONL Viewer", layout="wide")

def load_jsonl(file_path):
    data = []
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line:
                    data.append(json.loads(line))
    except Exception as e:
        st.error(f"Error reading file: {e}")
    return data

def main():
    # Handle CLI arguments
    if len(sys.argv) > 1 and not sys.argv[1].startswith("--streamlit"):
        # If run with 'streamlit run app.py -- path/to/dir'
        # sys.argv will contain [script_path, --, path/to/dir] if separated by --
        # or [script_path, path/to/dir]
        pass
    
    # We'll use a text input for the directory if not provided via CLI args in a way streamlit likes,
    # or we can parse sys.argv. Streamlit handles args a bit differently.
    # The standard pattern is `streamlit run app.py -- <args>`
    
    parser = argparse.ArgumentParser(description="Minimal JSONL Viewer")
    parser.add_argument("directory", nargs="?", default=".", help="Directory containing .jsonl files")
    
    try:
        args = parser.parse_args()
        target_dir = args.directory
    except SystemExit:
        # Streamlit interrupts execution on --help, etc.
        return

    st.title("JSONL Content Viewer")

    if not os.path.isdir(target_dir):
        st.error(f"Directory not found: {target_dir}")
        return

    # Find .jsonl files
    files = glob.glob(os.path.join(target_dir, "*.jsonl"))
    
    if not files:
        st.warning(f"No .jsonl files found in {target_dir}")
        return

    # Initialize session state for selected file
    if "selected_file" not in st.session_state:
        st.session_state.selected_file = None

    # Navigation (Back button)
    if st.session_state.selected_file:
        if st.button("← Back to File List"):
            st.session_state.selected_file = None
            st.rerun()

    # Main View: File Selection or File Content
    if st.session_state.selected_file is None:
        st.subheader(f"Files in `{target_dir}`")
        
        # Display files in a single vertical column
        for file_path in files:
            file_name = os.path.basename(file_path)
            if st.button(f"📄 {file_name}", key=file_path, use_container_width=True):
                st.session_state.selected_file = file_path
                st.rerun()

    else:
        # Display selected file content
        file_path = st.session_state.selected_file
        file_name = os.path.basename(file_path)
        st.subheader(f"Viewing: {file_name}")
        
        content_items = load_jsonl(file_path)
        
        if not content_items:
            st.info("File is empty or contains no valid JSON objects.")
        
        for idx, item in enumerate(content_items):
            # Safely get fields
            title = item.get("title", "Untitled")
            url = item.get("url", "No URL")
            content = item.get("content", "No content available.")
            
            # Use expander for each item
            with st.expander(f"{title} - {url}"):
                st.markdown(f"**URL:** [{url}]({url})")
                st.markdown("---")
                st.markdown(content)

if __name__ == "__main__":
    main()

