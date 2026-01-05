import sys

class TerminalDictPrinter:
    # ANSI color codes
    COLORS = {
        'black': '\033[30m',
        'red': '\033[31m',
        'green': '\033[32m',
        'yellow': '\033[33m',
        'blue': '\033[34m',
        'magenta': '\033[35m',
        'cyan': '\033[36m',
        'white': '\033[37m',
        'bright_black': '\033[90m',
        'bright_red': '\033[91m',
        'bright_green': '\033[92m',
        'bright_yellow': '\033[93m',
        'bright_blue': '\033[94m',
        'bright_magenta': '\033[95m',
        'bright_cyan': '\033[96m',
        'bright_white': '\033[97m',
    }
    RESET = '\033[0m'

    def __init__(self):
        self.dict_section_lines = 0
        self.other_stuff = []  # Store the actual content, not just count
        self.tracking_started = False
        self.first_dict_printed = False  # Track if print_dicts has been called
        self.streaming = False  # Track if we're currently streaming
        self.stream_buffer = ""  # Buffer for current stream
        self.stream_color = None  # Color for current stream

    def set_starting_point(self):
        """Mark the current position as the starting point for dictionary printing"""
        self.dict_section_lines = 0
        self.other_stuff = []
        self.tracking_started = True
        self.first_dict_printed = False
        self.streaming = False
        self.stream_buffer = ""
        self.stream_color = None

    def clear_and_reset(self):
        """Clear the terminal screen and reset all state to defaults"""
        # Clear screen and move cursor to top-left
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()
        
        # Reset state to __init__ defaults
        self.dict_section_lines = 0
        self.other_stuff = []
        self.tracking_started = False
        self.first_dict_printed = False
        self.streaming = False
        self.stream_buffer = ""
        self.stream_color = None

    def print_dicts(self, dicts, color=None):
        """Print or update the dictionary section
        
        Args:
            dicts: List of dictionaries to print
            color: Optional color name for the output
        """
        if not self.tracking_started:
            raise Exception("Must call set_starting_point() before printing dictionaries")

        old_dict_lines = self.dict_section_lines
        old_other_stuff = self.other_stuff.copy()
        new_dict_lines = len(dicts)

        if old_dict_lines > 0:
            # We're updating - need to move cursor back to start of dict section
            total_lines_to_move = old_dict_lines + len(old_other_stuff)
            for _ in range(total_lines_to_move):
                sys.stdout.write("\033[F")  # Move up
            sys.stdout.flush()

        # Clear all old lines (dict + other stuff)
        total_old_lines = old_dict_lines + len(old_other_stuff)
        for _ in range(total_old_lines):
            sys.stdout.write("\033[K")  # Clear line
            sys.stdout.write("\n")      # Move down
        
        # Move back up to start
        if total_old_lines > 0:
            for _ in range(total_old_lines):
                sys.stdout.write("\033[F")
            sys.stdout.flush()

        # Print all dictionaries
        for d in dicts:
            line = f"{d['status']} - {d['content']}"
            if color and color in self.COLORS:
                print(f"{self.COLORS[color]}\t{line}{self.RESET}")
            else:
                print(f"\t{line}")

        # Reprint the other stuff
        for line in old_other_stuff:
            print(line)

        # Update state
        self.dict_section_lines = new_dict_lines
        self.other_stuff = old_other_stuff  # Preserve the other stuff
        self.first_dict_printed = True

    def print_other(self, text, color=None):
        """Print a line and track it as 'other stuff'
        
        Args:
            text: The text to print
            color: Optional color name (e.g., 'red', 'green', 'blue', 'yellow', 
                   'cyan', 'magenta', 'white', 'black', or 'bright_' variants)
        """
        if color and color in self.COLORS:
            colored_text = f"{self.COLORS[color]}{text}{self.RESET}"
            print(colored_text)
            # Only track if print_dicts has been called at least once
            if self.first_dict_printed:
                self.other_stuff.append(colored_text)
        else:
            print(text)
            # Only track if print_dicts has been called at least once
            if self.first_dict_printed:
                self.other_stuff.append(text)

    def stream_token(self, token, color=None):
        """Stream a token to the screen (no newline until end_stream is called)
        
        Args:
            token: The token/text to append to current stream
            color: Optional color name (only applied on first token of stream)
        """
        if not self.streaming:
            # Start new stream
            self.streaming = True
            self.stream_buffer = ""
            self.stream_color = color
            if color and color in self.COLORS:
                sys.stdout.write(self.COLORS[color])
        
        self.stream_buffer += token
        sys.stdout.write(token)
        sys.stdout.flush()

    def end_stream(self):
        """End the current stream and finalize the line"""
        if not self.streaming:
            return
        
        # Reset color if we had one
        if self.stream_color and self.stream_color in self.COLORS:
            sys.stdout.write(self.RESET)
        
        # Print newline
        sys.stdout.write("\n")
        sys.stdout.flush()
        
        # Store the complete line in other_stuff
        if self.first_dict_printed:
            if self.stream_color and self.stream_color in self.COLORS:
                colored_text = f"{self.COLORS[self.stream_color]}{self.stream_buffer}{self.RESET}"
                self.other_stuff.append(colored_text)
            else:
                self.other_stuff.append(self.stream_buffer)
        
        # Reset streaming state
        self.streaming = False
        self.stream_buffer = ""
        self.stream_color = None

