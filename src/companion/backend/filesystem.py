from deepagents.backends.protocol import BackendProtocol, WriteResult, EditResult
from deepagents.backends.utils import FileInfo, GrepMatch
from deepagents.backends import CompositeBackend
from pathlib import Path
from typing import List
import os
import logging
import re
import fnmatch

logger = logging.getLogger(__name__)

class CustomFilesystemBackend(BackendProtocol):
    """Custom backend that stores files in user/session-specific directories."""
    
    def __init__(self, runtime, virtual_mode: bool = True, max_file_size_mb: int = 10, filesystem: dict = None, write_deny_prefixes: dict = None, init_filesystem: bool = True, read_only: bool = False, path_prefix: str = ""):
        self.runtime = runtime
        self.virtual_mode = virtual_mode
        self.max_file_size_mb = max_file_size_mb
        self.filesystem = filesystem or {}
        self.write_deny_prefixes = write_deny_prefixes or {}
        self.read_only = read_only
        self.path_prefix = path_prefix.strip('/')
        
        self._get_context_values()
        try:
            os.makedirs(self.base_root, exist_ok=True)
            
            # User-specific root directory
            self.root_path = Path(self.base_root) / self.user_id / self.session_id
            self.root_path.mkdir(parents=True, exist_ok=True)
            self.root_path = self.root_path.resolve()
            
            # Create filesystem directories from the provided dictionary
            if init_filesystem:
                self._initialize_filesystem_directories()
        except Exception as e:
            logger.error(f"Failed to initialize filesystem backend: {e}", exc_info=True)
            raise
    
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
            logger.error(f"Error getting context values: {e}", exc_info=True)
            self.user_id = "default_user"
            self.session_id = "default_session"
            self.base_root = "/tmp/filesystem"
    
    def _initialize_filesystem_directories(self):
        """Create directories from the filesystem dictionary keys."""
        for dir_path in self.filesystem.keys():
            try:
                # Clean and normalize the path
                clean_path = dir_path.strip().lstrip('/')
                if not clean_path:
                    continue
                
                # Create full physical path (utilizing _key for safety would be better but _key assumes file)
                # We'll just append and mkdir, trusting the config for now but resolve is safer
                physical_path = (self.root_path / clean_path).resolve()
                if not physical_path.is_relative_to(self.root_path):
                    logger.warning(f"Skipping initialization of unsafe path: {dir_path}")
                    continue
                
                # Create directory if it doesn't exist (exist_ok=True prevents overriding)
                physical_path.mkdir(parents=True, exist_ok=True)
            except Exception as e:
                logger.error(f"Error initializing directory {dir_path}: {e}", exc_info=True)

    def _validate_path(self, path: str) -> None:
        """Validate that path contains only allowed characters and no traversal attempts."""
        if not path:
            return
            
        # Check for invalid characters.
        # Allowing alphanumeric, underscore, hyphen, dot, slash.
        # Disallowing spaces and other special chars based on "strict validation" requirement.
        if not re.match(r'^[\w\-\./]+$', path):
             raise ValueError(f"Invalid characters in path: '{path}'. Only alphanumeric, -, _, ., / are allowed.")
        
        # Explicit check for '..' components just in case
        parts = path.split('/')
        if '..' in parts:
             raise ValueError("Path traversal detected: '..' not allowed in path components")

    def _key(self, path: str) -> str:
        """Safely convert any path-like → absolute physical path."""
        # Normalize input to string
        if isinstance(path, Path):
            path_str = str(path)
        else:
            path_str = str(path)
        
        # Clean path: strip leading/trailing slashes, normalize
        clean_path = path_str.strip().lstrip('/')
        
        # Prepend path_prefix if configured (for CompositeBackend routing)
        if self.path_prefix:
            if clean_path:
                clean_path = f"{self.path_prefix}/{clean_path}"
            else:
                clean_path = self.path_prefix
        
        if not clean_path or clean_path in ['.', '/']:
            return str(self.root_path)
            
        # Validate strict characters
        self._validate_path(clean_path)
        
        # Resolve and check against root
        try:
            full_path = (self.root_path / clean_path).resolve()
            if not full_path.is_relative_to(self.root_path):
                raise ValueError(f"Path traversal denied: '{clean_path}' resolves outside sandbox")
            return str(full_path)
        except RuntimeError as e:
             # resolve() might loop or fail
             raise ValueError(f"Path resolution failed: {e}")
    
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
                msg = error_msg if error_msg is not None else f"❌ Write denied: Files cannot be written to '{prefix}' directory"
                logger.warning(f"Write denied for {file_path}: {msg}")
                return msg
        
        return None
    
    # ========== REQUIRED BackendProtocol METHODS ==========
    
    def ls_info(self, path: str = "/") -> List[FileInfo]:
        """List files under path recursively; build FileInfo entries (path, size, modified_at)."""
        try:
            physical_path = Path(self._key(path))
        except ValueError as e:
            logger.warning(f"Invalid path in ls_info: {path} - {e}")
            return []
        
        try:
            entries = []
            if not physical_path.exists():
                return []
                
            for child in physical_path.rglob('*'):
                if child.is_file():  # Only files
                    stat = child.stat()
                    entries.append(FileInfo(
                        path=str(child.relative_to(self.root_path)),
                        size=stat.st_size,
                        modified_at=stat.st_mtime
                    ))
            return entries
        except Exception as e:
            logger.error(f"ls_info error for {path}: {e}", exc_info=True)
            # Return empty list on error - deepagents expects List[FileInfo]
            return []
    
    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> str:
        """Fetch file content; return numbered content or error string."""
        try:
            physical_path = Path(self._key(file_path))
        except ValueError as e:
            logger.warning(f"Invalid path in read: {file_path} - {e}")
            return f"❌ Invalid path: {str(e)}"
        
        try:
            with open(physical_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
                return "".join(lines[offset:offset + limit])
        except FileNotFoundError:
            logger.info(f"File not found: {file_path}")
            return f"❌ File not found: {file_path}"
        except Exception as e:
            logger.error(f"Read error for {file_path}: {e}", exc_info=True)
            return f"❌ Read error: {str(e)}"
    
    def grep_raw(self, pattern: str, path: str | None = None, glob: str | None = None) -> List[dict] | str:
        """Search files for pattern (filter server-side if possible)."""
        
        try:
            if path:
                search_root = Path(self._key(path))
            else:
                search_root = self.root_path
        except ValueError as e:
            logger.warning(f"Invalid path in grep_raw: {path} - {e}")
            return f"❌ Invalid path: {str(e)}"
            
        try:
            matches: List[dict] = []
            
            # Ensure search_root is safe (redundant check if _key worked but good for safety)
            if not search_root.is_relative_to(self.root_path):
                 return "❌ Security Error: Search path outside sandbox"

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
                    except Exception as e:
                        # Log but continue searching other files
                        logger.debug(f"grep_raw failed reading {file_path}: {e}")
                        continue
            return matches[:100]  # Limit results
        except Exception as e:
            logger.error(f"grep_raw error: {e}", exc_info=True)
            return f"❌ grep_raw error: {str(e)}"
    
    def glob_info(self, pattern: str, path: str = "/") -> List[FileInfo]:
        """Apply glob relative to path across files."""
        try:
            physical_path = Path(self._key(path))
        except ValueError as e:
            logger.warning(f"Invalid path in glob_info: {path} - {e}")
            return []
        
        try:
            entries = []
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
            logger.error(f"glob_info error: {e}", exc_info=True)
            return []
    
    def write(self, file_path: str, content: str) -> WriteResult:
        """Create new file (create-only semantics)."""
        # Check if write is denied for this path
        if self.read_only:
            print(f"Write failed for {file_path}: This directory is read only")
            return WriteResult(path=file_path, error="This directory is read only")
        deny_error = self._check_write_denied(file_path)
        if deny_error:
            return WriteResult(path=file_path, error=deny_error)
        
        try:
            physical_path = Path(self._key(file_path))
        except ValueError as e:
            logger.warning(f"Invalid path in write: {file_path} - {e}")
            return WriteResult(path=file_path, error=f"Invalid path: {str(e)}")
        
        # Size check
        size_bytes = len(content.encode('utf-8'))
        if size_bytes > self.max_file_size_mb * 1024 * 1024:
            logger.warning(f"Write failed: File {file_path} exceeds {self.max_file_size_mb}MB limit")
            return WriteResult(path=file_path, error=f"File exceeds {self.max_file_size_mb}MB limit")
        
        try:
            physical_path.parent.mkdir(parents=True, exist_ok=True)
            with open(physical_path, 'w', encoding='utf-8') as f:
                f.write(content)
            
            logger.info(f"Successfully wrote file: {file_path}")
            return WriteResult(path=file_path)
        except Exception as e:
            logger.error(f"Write failed for {file_path}: {e}", exc_info=True)
            return WriteResult(path=file_path, error=f"Write failed: {str(e)}")
    
    def edit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> EditResult:
        """Read → replace (first or all) → write → return occurrences."""
        # Check if write is denied for this path
        if self.read_only:
            print(f"Edit failed for {file_path}: This directory is read only")
            return EditResult(path=file_path, occurrences=0, error="This directory is read only")
        deny_error = self._check_write_denied(file_path)
        if deny_error:
            return EditResult(path=file_path, occurrences=0, error=deny_error)
        
        try:
            # We don't need to resolve keys twice if we use read/write, but to handle errors separately:
            # We'll rely on read() handling the read part validation
            content = self.read(file_path)
            if content.startswith("❌"):
                return EditResult(path=file_path, occurrences=0, error=content)
            
            if old_string not in content:
                logger.info(f"Edit failed: old_string not found in {file_path}")
                return EditResult(path=file_path, occurrences=0)
            
            occurrences = content.count(old_string)
            if replace_all:
                new_content = content.replace(old_string, new_string)
            else:
                new_content = content.replace(old_string, new_string, 1)
            
            write_result = self.write(file_path, new_content)
            if hasattr(write_result, 'error') and write_result.error:
                return EditResult(path=file_path, occurrences=0, error=write_result.error)
            
            logger.info(f"Successfully edited {file_path} ({occurrences} occurrences)")
            return EditResult(path=file_path, occurrences=occurrences)
        except Exception as e:
            logger.error(f"Edit failed for {file_path}: {e}", exc_info=True)
            return EditResult(path=file_path, occurrences=0, error=f"Edit failed: {str(e)}")

# Factory updated to accept filesystem dictionary and write_deny_prefixes
def make_user_filesystem_backend(runtime, filesystem: dict = None, write_deny_prefixes: dict = None):
    """Factory - receives Runtime from deepagents and optional filesystem dictionary and write_deny_prefixes."""
    return CustomFilesystemBackend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes)

def make_composite_filesystem_backend(runtime, filesystem: dict = None, write_deny_prefixes: dict = None):
    """Factory - receives Runtime from deepagents and optional filesystem dictionary and write_deny_prefixes."""
    return CompositeBackend(
        default=CustomFilesystemBackend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes, read_only=True),
        routes={
            "/sources/": CustomFilesystemBackend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes, init_filesystem=False, path_prefix="sources"),
            "/artifacts/": CustomFilesystemBackend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes, init_filesystem=True, path_prefix="artifacts"),
            "/notes/": CustomFilesystemBackend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes, init_filesystem=False, path_prefix="notes"),
            "/uploads/": CustomFilesystemBackend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes, init_filesystem=False, path_prefix="uploads",
            read_only=True),
            "/drive/": CustomFilesystemBackend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes, init_filesystem=False, path_prefix="drive",
            read_only=True),
        }
    )