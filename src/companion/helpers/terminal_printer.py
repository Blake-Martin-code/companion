from rich.console import Console, Group
from rich.live import Live
from rich.table import Table
from rich.text import Text
from rich.panel import Panel
from rich.layout import Layout
import sys

class TerminalDictPrinter:
    # Map legacy color names to rich styles
    COLOR_MAP = {
        'black': 'black',
        'red': 'red',
        'green': 'green',
        'yellow': 'yellow',
        'blue': 'blue',
        'magenta': 'magenta',
        'cyan': 'cyan',
        'white': 'white',
        'bright_black': 'bright_black',
        'bright_red': 'bright_red',
        'bright_green': 'bright_green',
        'bright_yellow': 'bright_yellow',
        'bright_blue': 'bright_blue',
        'bright_magenta': 'bright_magenta',
        'bright_cyan': 'bright_cyan',
        'bright_white': 'bright_white',
    }

    def __init__(self):
        self.console = Console()
        self.live = None
        self.current_dicts = []
        self.streaming = False
        self.stream_buffer = Text() # Buffer for streaming text
        self.stream_color = None

    def start(self):
        """Start the live display"""
        # Clear any old tasks from previous run so we start fresh
        self.current_dicts = []
        
        if self.live is None:
            # Standard inline mode (pinned to bottom)
            # transient=True makes the Live component disappear when stop() is called.
            self.live = Live(
                self._generate_renderable(), 
                console=self.console, 
                refresh_per_second=10, 
                auto_refresh=True,
                vertical_overflow="visible",
                transient=True 
            )
            self.live.start()

    def stop(self):
        """Stop the live display"""
        if self.live:
            self.live.stop()
            self.live = None
        self.streaming = False
        self.stream_buffer = Text()
        self.stream_color = None
        
        # In normal mode, logs are already printed to stdout/history.
        # We don't need to do anything else.

    def _generate_renderable(self):
        """Generate the renderable Group containing stream buffer + table"""
        renderables = []
        
        # Add stream buffer if active (pinned above tasks)
        if self.streaming and self.stream_buffer:
            renderables.append(self.stream_buffer)
            # Add a spacer
            renderables.append(Text("\n"))
            
        # Add the active tasks table (pinned at bottom)
        if self.current_dicts:
            table = Table(show_header=True, header_style="bold magenta", box=None, expand=True)
            table.add_column("Status", width=12)
            table.add_column("Content")

            for d in self.current_dicts:
                status = str(d.get('status', ''))
                content = str(d.get('content', ''))
                
                # Simple color mapping for common statuses
                if status.lower() in ('completed', 'done', 'success'):
                    style = "green"
                elif status.lower() in ('in_progress', 'running', 'active'):
                    style = "blue"
                elif status.lower() in ('failed', 'error'):
                    style = "red"
                elif status.lower() in ('pending', 'todo'):
                    style = "yellow"
                else:
                    style = "white"
                    
                table.add_row(Text(status, style=style), content)
            
            renderables.append(Panel(table, title="Active Tasks", border_style="blue"))
        
        # If nothing to render, return empty text to prevent errors
        # Note: Live with empty renderable might still take up a line unless handled?
        # Rich usually handles Group() gracefully.
        if not renderables:
            return Text("")
            
        return Group(*renderables)

    def set_starting_point(self):
        """Clear current dicts and reset for a new run"""
        self.current_dicts = []
        self._update_live()

    def clear_and_reset(self):
        """Clear screen and reset state"""
        self.stop()
        self.console.clear()
        self.set_starting_point()

    def print_dicts(self, dicts, color=None):
        """Update the live display with new dictionaries"""
        self.current_dicts = dicts
        self._update_live()

    def _update_live(self):
        """Trigger update of the live display"""
        if self.live:
            self.live.update(self._generate_renderable())

    def print_other(self, text, color=None):
        """Print a line above the status bar"""
        # If we were streaming, we need to commit the stream buffer first
        if self.streaming:
            self.end_stream()

        style = self.COLOR_MAP.get(color, color) if color else None
        
        # When using Live (inline), console.print() prints *above* the Live renderable
        # provided we are using the same console instance.
        self.console.print(text, style=style)

    def stream_token(self, token, color=None):
        """Stream a token to the screen"""
        if not self.streaming:
            self.streaming = True
            self.stream_color = color
            self.stream_buffer = Text()
            
        style = self.COLOR_MAP.get(color, color) if color else None
        self.stream_buffer.append(token, style=style)
        
        # Update the live display to show the new token
        self._update_live()

    def end_stream(self):
        """End the current stream and commit it to log"""
        if self.streaming:
            # Print the completed buffer to the main log (above the live display)
            self.console.print(self.stream_buffer)
            
            # Reset streaming state
            self.streaming = False
            self.stream_buffer = Text()
            self.stream_color = None
            
            # Update live display to remove the buffer from it
            self._update_live()
