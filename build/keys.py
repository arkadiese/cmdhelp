"""tldr writes key presses as <Ctrl b><d>; those examples are key-binding hints, not shell commands."""
import re

KEY_RE = re.compile(r"^<(Ctrl|Alt|Shift|Super|Cmd|Meta|Enter|Esc|Escape|Tab|Space|Backspace|Del|Delete|Home|End|"
                    r"PageUp|PageDown|Up|Down|Left|Right|Insert|F\d+)\b|^<[^<>\s/]{1,3}>")


def is_keypress(cmd):
    return bool(KEY_RE.match(cmd.strip()))
