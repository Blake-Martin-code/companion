from deepagents.backends.protocol import BackendProtocol, WriteResult, EditResult
from deepagents.backends.utils import FileInfo, GrepMatch
from pathlib import Path
from typing import List
import os

class CustomFilesystemBackend(BackendProtocol):
    """Custom backend that stores files in user/session-specific directories."""
    
    def __init__(self, runtime, virtual_mode: bool = True, max_file_size_mb: int = 10, filesystem: dict = None, write_deny_prefixes: dict = None):
        self.runtime = runtime
        self.virtual_mode = virtual_mode
        self.max_file_size_mb = max_file_size_mb
        self.filesystem = filesystem or {}
        self.write_deny_prefixes = write_deny_prefixes or {}
        
        self._get_context_values()
        os.makedirs(self.base_root, exist_ok=True)
        
        # User-specific root directory
        self.root_path = Path(self.base_root) / self.user_id / self.session_id
        self.root_path.mkdir(parents=True, exist_ok=True)
        
        # Create filesystem directories from the provided dictionary
        self._initialize_filesystem_directories()
    
    def _get_context_values(self):
        """Safely extract values from deepagents Runtime.context."""
        try:
            # Handle different runtime shapes
            context = getattr(self.runtime, 'context', {})
            if callable(context.get):
                context = context
            
            self.user_id = context.get("user_id")
            self.session_id = context.get("session_id")
            self.base_root = os.getenv("ROOT_DIR", "/tmp/filesystem")
        except Exception as e:
            print(f"⚠️  Error getting context values: {e}")
            self.user_id = "default_user"
            self.session_id = "default_session"
            self.base_root = "/tmp/filesystem"
    
    def _initialize_filesystem_directories(self):
        """Create directories from the filesystem dictionary keys."""
        for dir_path in self.filesystem.keys():
            # Clean and normalize the path
            clean_path = dir_path.strip().lstrip('/')
            if not clean_path:
                continue
            
            # Create full physical path
            physical_path = self.root_path / clean_path
            
            # Create directory if it doesn't exist (exist_ok=True prevents overriding)
            physical_path.mkdir(parents=True, exist_ok=True)
    
    def _key(self, path: str) -> str:
        """Safely convert any path-like → absolute physical path."""
        # Normalize input to string
        if isinstance(path, Path):
            path_str = str(path)
        else:
            path_str = str(path)
        
        # Clean path: strip leading/trailing slashes, normalize
        clean_path = path_str.strip().lstrip('/')
        if not clean_path or clean_path in ['.', '/']:
            return str(self.root_path)
        
        # Directly join with root_path - no need for relative_to
        return str(self.root_path / clean_path)
    
    def _check_write_denied(self, file_path: str) -> str | None:
        """Check if file_path matches any denied prefixes. Returns error message if denied, None if allowed."""
        # Normalize the file path by removing leading/trailing slashes
        normalized_path = file_path.strip().strip('/')
        
        for prefix, error_msg in self.write_deny_prefixes.items():
            # Normalize the prefix by removing leading/trailing slashes
            normalized_prefix = prefix.strip().strip('/')
            
            # Check if the normalized path starts with the normalized prefix
            # This handles cases like "prefix", "/prefix", "prefix/", "/prefix/"
            if normalized_path.startswith(normalized_prefix + '/') or normalized_path == normalized_prefix:
                # Return custom error message or default
                if error_msg is None:
                    return f"❌ Write denied: Files cannot be written to '{prefix}' directory"
                return error_msg
        
        return None
    
    # ========== REQUIRED BackendProtocol METHODS ==========
    
    def ls_info(self, path: str = "/") -> List[FileInfo]:
        """List files under path; build FileInfo entries (path, size, modified_at)."""
        physical_path = Path(self._key(path))
        
        try:
            entries = []
            for child in physical_path.iterdir():
                if child.is_file():  # Only files
                    stat = child.stat()
                    entries.append(FileInfo(
                        path=str(child.relative_to(self.root_path)),
                        size=stat.st_size,
                        modified_at=stat.st_mtime
                    ))
            return entries
        except Exception as e:
            # Return empty list on error - deepagents expects List[FileInfo]
            return []
    
    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> str:
        """Fetch file content; return numbered content or error string."""
        physical_path = Path(self._key(file_path))
        
        try:
            with open(physical_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
                return "".join(lines[offset:offset + limit])
        except FileNotFoundError:
            return f"❌ File not found: {file_path}"
        except Exception as e:
            return f"❌ Read error: {str(e)}"
    
    def grep_raw(self, pattern: str, path: str | None = None, glob: str | None = None) -> List[dict] | str:
        """Search files for pattern (filter server-side if possible)."""
        
        try:
            matches: List[dict] = []
            search_root = Path(self.root_path) if path is None else Path(self._key(path))
            
            import fnmatch
            for file_path in search_root.rglob('*') if glob is None else search_root.rglob(glob or '**/*'):
                if file_path.is_file():
                    try:
                        with open(file_path, 'r', encoding='utf-8') as f:
                            for i, line in enumerate(f, 1):
                                if pattern in line:
                                    matches.append({
                                        "path": str(file_path.relative_to(self.root_path)),
                                        "line": i,
                                        "line_number": i,  # Include both for compatibility
                                        "text": line.strip()
                                    })
                    except:
                        continue
            return matches[:100]  # Limit results
        except Exception as e:
            return f"❌ grep_raw error: {str(e)}"
    
    def glob_info(self, pattern: str, path: str = "/") -> List[FileInfo]:
        """Apply glob relative to path across files."""
        physical_path = Path(self._key(path))
        
        try:
            entries = []
            import fnmatch
            for child in physical_path.rglob(pattern):
                if child.is_file():
                    stat = child.stat()
                    entries.append(FileInfo(
                        path=str(child.relative_to(self.root_path)),
                        size=stat.st_size,
                        modified_at=stat.st_mtime
                    ))
            return entries
        except Exception as e:
            # Return empty list on error - deepagents expects List[FileInfo]
            return []
    
    def write(self, file_path: str, content: str) -> WriteResult:
        """Create new file (create-only semantics)."""
        # Check if write is denied for this path
        deny_error = self._check_write_denied(file_path)
        if deny_error:
            return WriteResult(path=file_path, error=deny_error)
        
        physical_path = Path(self._key(file_path))
        
        # Size check
        size_bytes = len(content.encode('utf-8'))
        if size_bytes > self.max_file_size_mb * 1024 * 1024:
            return WriteResult(path=file_path, error=f"File exceeds {self.max_file_size_mb}MB limit")
        
        try:
            physical_path.parent.mkdir(parents=True, exist_ok=True)
            with open(physical_path, 'w', encoding='utf-8') as f:
                f.write(content)
            
            return WriteResult(path=file_path)
        except Exception as e:
            return WriteResult(path=file_path, error=f"Write failed: {str(e)}")
    
    def edit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> EditResult:
        """Read → replace (first or all) → write → return occurrences."""
        # Check if write is denied for this path
        deny_error = self._check_write_denied(file_path)
        if deny_error:
            return EditResult(path=file_path, occurrences=0, error=deny_error)
        
        physical_path = Path(self._key(file_path))
        
        try:
            content = self.read(file_path)
            if old_string not in content:
                return EditResult(path=file_path, occurrences=0)
            
            occurrences = content.count(old_string)
            if replace_all:
                new_content = content.replace(old_string, new_string)
            else:
                new_content = content.replace(old_string, new_string, 1)
            
            write_result = self.write(file_path, new_content)
            if hasattr(write_result, 'error') and write_result.error:
                return EditResult(path=file_path, occurrences=0, error=write_result.error)
            
            return EditResult(path=file_path, occurrences=occurrences)
        except Exception as e:
            return EditResult(path=file_path, occurrences=0, error=f"Edit failed: {str(e)}")

# Factory updated to accept filesystem dictionary and write_deny_prefixes
def make_user_filesystem_backend(runtime, filesystem: dict = None, write_deny_prefixes: dict = None):
    """Factory - receives Runtime from deepagents and optional filesystem dictionary and write_deny_prefixes."""
    return CustomFilesystemBackend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes)