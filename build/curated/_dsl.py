"""Tiny authoring DSL for curated entries.

Every text field has three levels:
  min     - 1-4 words, for people who know the tool and just need a reminder
  normal  - one clear sentence
  verbose - full explanation, why/when, example, gotchas
"""

REG = {}
FAMILIES = {}


def family(name, members):
    """A group of related commands (e.g. printing: lp lpstat lpadmin cancel ...).
    Every member gets the others suggested as related commands. members: space-separated."""
    FAMILIES[name] = members.split()


def F(names, minimal, normal, verbose=None, arg=None):
    """A flag. names: space separated aliases, e.g. '-z --gzip'."""
    return {"names": names.split(), "arg": arg, "min": minimal,
            "normal": normal, "verbose": verbose or normal}


def C(cmd, minimal, normal, verbose=None, tags=""):
    """A ready-made combination (use case)."""
    return {"cmd": cmd, "min": minimal, "normal": normal,
            "verbose": verbose or normal, "tags": tags.split()}


def K(keys, minimal, normal):
    """A key binding used INSIDE the program (tmux prefix keys, less, vim...). Shown as a hint,
    never inserted into the shell prompt."""
    return {"keys": keys, "min": minimal, "normal": normal}


def cmd(name, minimal, normal, verbose, flags=(), combos=(), pitfalls=(),
        oldstyle=False, subcommands=None, see=(), keys=(), abbrev=False):
    REG[name] = {
        "summary": {"min": minimal, "normal": normal, "verbose": verbose},
        "flags": list(flags),
        "combos": list(combos),
        "pitfalls": list(pitfalls),
        "oldstyle": oldstyle,          # accepts bundled letters without dash (tar xzf, ps aux)
        "subcommands": subcommands or {},
        "see": list(see),
        "keys": list(keys),
        "abbrev_subs": abbrev,      # accepts unique prefixes of subcommands (tmux a, ip a)
        "source": "curated",
    }
