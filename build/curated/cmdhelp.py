# cmdhelp's own shell helpers (provided by `cmdhelp --enable setv`).
from _dsl import cmd, F, C

cmd("setv", "set a shell var by typing its value",
    "Define a shell variable by typing its value at a prompt, so it never lands on the command line or in history.",
    "setv NAME reads a value with line editing (prefilled with the current value) and exports it. "
    "The value is typed at the prompt, never passed as an argument, so it stays out of the command "
    "line and ~/.bash_history. Use -s for secrets (hidden input, masked on the prompt line) and -l to "
    "keep it unexported. setv -sl DBPASS is the recommended way to hold a password for one session. "
    "Set SETV_SECRET_TTL=900 to auto-unset secrets after N seconds. Needs `cmdhelp --enable setv`.",
    flags=[F("-s", "secret", "Hidden input; shown masked on the prompt line and never prefilled.", ""),
           F("-l", "local", "Do not export the variable (child processes won't see it).", ""),
           F("-sl", "secret + local", "Hidden and unexported: the safe default for passwords.", "")],
    combos=[C("setv DBUSER", "read + export", "Type the value at the DBUSER: prompt; it gets exported.", "", "set"),
            C("setv -sl DBPASS", "password", "Hidden input, kept unexported, masked on the prompt line.", "", "secret"),
            C("vars", "list", "Show tracked variables with their exp/loc flag; secrets stay masked.", "", "list"),
            C("unsetv DBPASS", "remove", "Forget a tracked variable.", "", "unset")],
    pitfalls=[
        "Don't write setv NAME=value: that leaks the value to the command line and history. Run setv NAME and type it at the prompt.",
        "Secrets set with -s are masked on screen but still readable by the shell (e.g. $DBPASS); -l keeps them out of child processes.",
        "setv is opt-in: run `cmdhelp --enable setv` once, then open a new shell."],
    see=["unsetv", "vars", "read", "export"])

cmd("unsetv", "forget a setv variable",
    "Remove one or more variables that setv is tracking.",
    "unsetv NAME... unsets the variables and drops them from setv's tracked list and the prompt line. "
    "A plain `unset NAME` also works; setv notices it on the next prompt and stops showing it.",
    combos=[C("unsetv DBPASS", "one", "Forget a single variable.", "", "unset"),
            C("unsetv DBUSER DBPASS", "several", "Forget several at once.", "", "unset")],
    see=["setv", "vars", "unset"])

cmd("vars", "list setv variables",
    "List the variables setv is tracking, with an exp/loc flag; secret values stay masked.",
    "vars prints each tracked variable, whether it is exported (exp) or local (loc), and its value. "
    "Values of secrets set with setv -s are shown masked, never in the clear.",
    see=["setv", "unsetv", "env"])
