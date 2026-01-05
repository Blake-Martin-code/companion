from deepagents.backends.protocol import BackendProtocol, WriteResult, EditResult
from deepagents.backends.utils import FileInfo, GrepMatch
from urllib.parse import urlparse
from minio.error import S3Error
from pathlib import Path
from typing import List
from minio import Minio
from io import BytesIO
import fnmatch
import os

class S3Backend(BackendProtocol):
    """S3-based backend that stores files in MinIO object storage."""
    
    def __init__(self, runtime, virtual_mode: bool = True, max_file_size_mb: int = 10, filesystem: dict = None, write_deny_prefixes: dict = None):
        self.runtime = runtime
        self.virtual_mode = virtual_mode
        self.max_file_size_mb = max_file_size_mb
        self.filesystem = filesystem or {}
        self.write_deny_prefixes = write_deny_prefixes or {}
        
        self._get_context_values()
        self._initialize_minio_client()
        self._ensure_bucket_exists()
        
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
            self.bucket_name = os.getenv("BUCKET")
            self.minio_url = os.getenv("MINIO_URL")
            
            if not self.bucket_name:
                raise ValueError("BUCKET environment variable is required")
            if not self.minio_url:
                raise ValueError("MINIO_URL environment variable is required")
                
        except Exception as e:
            print(f"⚠️  Error getting context values: {e}")
            self.user_id = "default_user"
            self.session_id = "default_session"
            self.bucket_name = os.getenv("BUCKET", "default-bucket")
            self.minio_url = os.getenv("MINIO_URL", "http://minioadmin:minioadmin@localhost:9000")
    
    def _initialize_minio_client(self):
        """Initialize MinIO client from MINIO_URL with embedded credentials."""
        try:
            # Parse MINIO_URL: http://accesskey:secretkey@localhost:9000
            parsed = urlparse(self.minio_url)
            
            if not parsed.username or not parsed.password:
                raise ValueError("MINIO_URL must include credentials: http://accesskey:secretkey@host:port")
            
            access_key = parsed.username
            secret_key = parsed.password
            endpoint = f"{parsed.hostname}:{parsed.port}" if parsed.port else parsed.hostname
            secure = parsed.scheme == "https"
            
            self.client = Minio(
                endpoint,
                access_key=access_key,
                secret_key=secret_key,
                secure=secure
            )
            
            # print(f"✅ MinIO client initialized: {endpoint} (secure={secure})")
            
        except Exception as e:
            raise RuntimeError(f"Failed to initialize MinIO client: {e}")
    
    def _ensure_bucket_exists(self):
        """Create bucket if it doesn't exist."""
        try:
            if not self.client.bucket_exists(self.bucket_name):
                self.client.make_bucket(self.bucket_name)
        except S3Error as e:
            print(f"⚠️  Bucket check/creation error: {e}")
    
    def _initialize_filesystem_directories(self):
        """Create directory placeholders in S3 from the filesystem dictionary keys."""
        for dir_path in self.filesystem.keys():
            # Clean and normalize the path
            clean_path = dir_path.strip().lstrip('/')
            if not clean_path:
                continue
            
            # Create S3 key for directory (directories end with /)
            s3_key = self._key(clean_path)
            if not s3_key.endswith('/'):
                s3_key += '/'
            
            try:
                # Create a zero-byte placeholder object to represent the directory
                # This ensures the directory "exists" in S3
                self.client.put_object(
                    self.bucket_name,
                    s3_key,
                    BytesIO(b''),
                    length=0
                )
            except S3Error as e:
                print(f"⚠️  Failed to create directory placeholder {s3_key}: {e}")
    
    def _key(self, path: str) -> str:
        """Convert file path to S3 key with user_id/session_id prefix."""
        # Normalize input to string
        if isinstance(path, Path):
            path_str = str(path)
        else:
            path_str = str(path)
        
        # Clean path: strip leading/trailing slashes, normalize
        clean_path = path_str.strip().lstrip('/')
        if not clean_path or clean_path in ['.', '/']:
            return f"{self.user_id}/{self.session_id}/"
        
        # Build S3 key: user_id/session_id/file_path
        return f"{self.user_id}/{self.session_id}/{clean_path}"
    
    def _strip_prefix(self, key: str) -> str:
        """Remove user_id/session_id prefix from S3 key to get relative path."""
        prefix = f"{self.user_id}/{self.session_id}/"
        if key.startswith(prefix):
            return key[len(prefix):]
        return key
    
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
        prefix = self._key(path)
        if not prefix.endswith('/'):
            prefix += '/'
        
        try:
            entries = []
            objects = self.client.list_objects(self.bucket_name, prefix=prefix, recursive=False)
            
            for obj in objects:
                # Only include files (not directories/prefixes)
                if not obj.object_name.endswith('/'):
                    entries.append(FileInfo(
                        path=self._strip_prefix(obj.object_name),
                        size=obj.size,
                        modified_at=obj.last_modified.timestamp() if obj.last_modified else 0
                    ))
            return entries
        except S3Error as e:
            print(f"⚠️  ls_info error: {e}")
            return []
        except Exception as e:
            print(f"⚠️  ls_info error: {e}")
            return []
    
    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> str:
        """Fetch file content; return numbered content or error string."""
        key = self._key(file_path)
        
        try:
            response = self.client.get_object(self.bucket_name, key)
            content = response.read().decode('utf-8')
            response.close()
            response.release_conn()
            
            lines = content.splitlines(keepends=True)
            return "".join(lines[offset:offset + limit])
        except S3Error as e:
            if e.code == 'NoSuchKey':
                return f"❌ File not found: {file_path}"
            return f"❌ Read error: {str(e)}"
        except Exception as e:
            return f"❌ Read error: {str(e)}"
    
    def grep_raw(self, pattern: str, path: str | None = None, glob: str | None = None) -> List[dict] | str:
        """Search files for pattern (filter server-side if possible)."""
        try:
            matches: List[dict] = []
            prefix = self._key(path) if path else f"{self.user_id}/{self.session_id}/"
            if not prefix.endswith('/'):
                prefix += '/'
            
            # List all objects under prefix
            objects = self.client.list_objects(self.bucket_name, prefix=prefix, recursive=True)
            
            for obj in objects:
                # Skip directories
                if obj.object_name.endswith('/'):
                    continue
                
                # Apply glob filter if specified
                if glob:
                    relative_path = self._strip_prefix(obj.object_name)
                    if not fnmatch.fnmatch(relative_path, glob):
                        continue
                
                try:
                    # Download and search file
                    response = self.client.get_object(self.bucket_name, obj.object_name)
                    content = response.read().decode('utf-8')
                    response.close()
                    response.release_conn()
                    
                    for i, line in enumerate(content.split('\n'), 1):
                        if pattern in line:
                            matches.append({
                                "path": self._strip_prefix(obj.object_name),
                                "line": i,
                                "line_number": i,
                                "text": line.strip()
                            })
                except Exception:
                    continue
            
            return matches[:100]  # Limit results
        except Exception as e:
            return f"❌ grep_raw error: {str(e)}"
    
    def glob_info(self, pattern: str, path: str = "/") -> List[FileInfo]:
        """Apply glob relative to path across files."""
        prefix = self._key(path)
        if not prefix.endswith('/'):
            prefix += '/'
        
        try:
            entries = []
            objects = self.client.list_objects(self.bucket_name, prefix=prefix, recursive=True)
            
            for obj in objects:
                # Skip directories
                if obj.object_name.endswith('/'):
                    continue
                
                # Apply glob pattern
                relative_path = self._strip_prefix(obj.object_name)
                if fnmatch.fnmatch(relative_path, pattern):
                    entries.append(FileInfo(
                        path=relative_path,
                        size=obj.size,
                        modified_at=obj.last_modified.timestamp() if obj.last_modified else 0
                    ))
            
            return entries
        except Exception as e:
            print(f"⚠️  glob_info error: {e}")
            return []
    
    def write(self, file_path: str, content: str) -> WriteResult:
        """Create new file (create-only semantics)."""
        # Check if write is denied for this path
        deny_error = self._check_write_denied(file_path)
        if deny_error:
            return WriteResult(path=file_path, error=deny_error)
        
        key = self._key(file_path)
        
        # Size check
        content_bytes = content.encode('utf-8')
        size_bytes = len(content_bytes)
        if size_bytes > self.max_file_size_mb * 1024 * 1024:
            return WriteResult(path=file_path, error=f"File exceeds {self.max_file_size_mb}MB limit")
        
        try:
            # Upload to S3
            self.client.put_object(
                self.bucket_name,
                key,
                BytesIO(content_bytes),
                length=size_bytes,
                content_type='text/plain'
            )
            
            return WriteResult(path=file_path)
        except S3Error as e:
            return WriteResult(path=file_path, error=f"Write failed: {str(e)}")
        except Exception as e:
            return WriteResult(path=file_path, error=f"Write failed: {str(e)}")
    
    def edit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> EditResult:
        """Read → replace (first or all) → write → return occurrences."""
        # Check if write is denied for this path
        deny_error = self._check_write_denied(file_path)
        if deny_error:
            return EditResult(path=file_path, occurrences=0, error=deny_error)
        
        key = self._key(file_path)
        
        try:
            # Read existing content
            content = self.read(file_path)
            
            # Check if read failed
            if content.startswith("❌"):
                return EditResult(path=file_path, occurrences=0, error=content)
            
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
def make_s3_backend(runtime, filesystem: dict = None, write_deny_prefixes: dict = None):
    """Factory - receives Runtime from deepagents and optional filesystem dictionary and write_deny_prefixes."""
    return S3Backend(runtime, filesystem=filesystem, write_deny_prefixes=write_deny_prefixes)

