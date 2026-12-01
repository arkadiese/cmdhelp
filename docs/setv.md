# setv: read-based variables with a live prompt line

Part of the **cmdhelp** project (interactive shell command helper).

## The idea

When working in a shell you often set variables for a session: a DB user, a host, a token, a password. Typing them as `export DBPASS=secret` has two problems:

1. The value lands in `~/.bash_history`, on disk, once for every time you type it.
2. After a while you lose track of what is set, what is exported, and what still holds a secret.

`setv` solves both:

- Every variable is defined through `read`, so the value is typed at a prompt and never appears on the command line or in history.
- Secrets use `read -s` (no echo).
- A line above the prompt always shows what is set. Secrets are shown as `••••••` and never displayed.

```
$ setv DBUSER
DBUSER: aviv_ro
$ setv -sl DBPASS
DBPASS:
[ DBUSER=aviv_ro DBPASS=•••••• ]
$ _
```

## Why a prompt line and not a floating panel

Options considered:

| Option | Pros | Cons |
|---|---|---|
| tmux side pane | Always visible, does not block typing | Needs tmux; separate process needs a state file |
| tmux popup | True floating box | Takes focus; needs tmux |
| Separate GUI window | Floats anywhere | Heavy; does not work over SSH |
| **Prompt line** | No dependencies, works over SSH on any box, nothing leaves the shell | Uses one line; gets crowded past 4 or 5 vars |

The prompt line won because the work happens across many servers over SSH, mostly without tmux. It also has the best security property: the shell draws the line itself, so the secret value never leaves the shell process. A separate panel would need the shell to write its state somewhere; with the prompt line there is no state file at all.

## Install

setv ships inside the cmdhelp RPM (`/usr/share/cmdhelp/setv.bash`) as its **own opt-in**. It is separate from the
cmdhelp keybindings, because it runs before every prompt:

```bash
cmdhelp --enable setv          # this user; new bash shells load it (cmdhelp --disable setv to undo)
sudo touch /etc/cmdhelp/setv-all   # or: every user on the box
```

Without the RPM (any box with bash 4+):

```bash
cmdhelp --init setv > ~/setv.sh        # or copy cmdhelp/data/setv.bash from the repo
echo 'source ~/setv.sh' >> ~/.bashrc
```

It only activates in interactive bash shells, so scripts that source `.bashrc` are unaffected. `CMDHELP_DISABLE=1` turns it off.

## Compatibility

bash 4.0 and newer: EL6 (4.1) through current Fedora. CI drives it in a real interactive bash on CentOS 6, CentOS 7,
Rocky 8, Rocky 9 and Fedora (`packaging/setvtest.py`), and checks these things:
- the secret isn't echoed and the line shows it masked
- `$?` survives the prompt hook
- `vars` shows the right flags
- a `-l` secret isn't exported
- backslashes display literally
- a plain `unset` is noticed
- the secret never reaches the history file
- TTL expiry works

Fixes made when it was packaged (relative to the first version):

| Problem | Effect | Fix |
|---|---|---|
| `declare -gA` and `[[ -v ]]` are bash 4.2+ | Failed to load on EL6, and every prompt errored | Plain `declare -A` on 4.1; `${!name+x}` test |
| `_setv_prompt` didn't preserve `$?` | PS1 exit codes and cmdhelp's `[fix]` suggestions saw setv's status instead of your command's | `local st=$?` ... `return $st` |
| `printf '%b'` on the line | `C:\temp` showed as `C:<tab>emp`; escape sequences in a value reached the terminal | Build with real escape codes, print with `%s`, replace control characters |
| Export check matched `declare -x` only | `-rx` / `-ix` variables showed as local | Regex on the attribute letters |
| `sed` spawned every prompt | Extra process per prompt | Visible width tracked while building the line |
| UTF-8 glyphs | Garbage on `LANG=C` servers | ASCII fallback (`******`, `|`, `~`) |

## Usage

| Command | What it does |
|---|---|
| `setv NAME [prompt]` | Read a value with line editing (prefilled with the current value) and export it |
| `setv -s NAME` | Secret: no echo, shown masked, never prefilled |
| `setv -l NAME` | Local: do not export |
| `setv -sl NAME` | Secret and local. Recommended default for passwords |
| `unsetv NAME...` | Remove variables |
| `vars` | Full list with `exp` / `loc` flag, secrets masked |

Settings (put in `.bashrc` before the `source` line, or set any time):

| Variable | Default | Meaning |
|---|---|---|
| `SETV_SECRET_TTL` | `0` | Auto-unset secrets after N seconds (`0` = off). Example: `900` for 15 minutes |
| `SETV_LINE` | `1` | `0` hides the prompt line; vars are still tracked |

Behaviour details:

- A plain `unset NAME` is detected and the variable disappears from the line.
- If the line is wider than the terminal it collapses to `[ N vars set (type 'vars') ]`.
- Plain values longer than 24 characters are truncated on the line; `vars` shows them in full.
- Secret length is not shown, since length leaks information about the value.

## Security model

What `read -s` protects against, and what it does not:

| Where the secret ends up | How long it lasts | Who can read it |
|---|---|---|
| History (`~/.bash_history`) | On disk forever, possibly in backups, copied on each retype | You, root, backup and sync tools, anyone who gets the file later |
| Shell variable, not exported | Until the shell exits | You in that shell (`env`, `set`, `echo $X`, `set -x`), root |
| Exported variable | While the shell and its children run | Every child process, same user via `/proc/PID/environ` or `ps e`, root, programs that dump their environment into logs or crash reports |

Takeaways:

- `setv` removes the history problem, which is the worst one because it is persistent.
- The mask on the prompt line is display-only, not encryption. The value is still in shell memory, which is unavoidable if you want to use it.
- Export only when a tool really reads the value from the environment. Otherwise keep it local and pass it to a single command:

  ```bash
  setv -sl DBPASS
  PGPASSWORD=$DBPASS psql -h db1 -U app
  ```

- Avoid `set -x` while secrets are set; tracing prints expanded values.
- Use `SETV_SECRET_TTL` on servers where a terminal may be left open.

## How it works

- `setv` wraps `read -rep` (plain, with readline and `-i` prefill) or `read -rsp` (secret), assigns with `printf -v`, and records the variable in two associative arrays: `_SETV_KIND` (plain or secret) and `_SETV_TIME` (set time from `$SECONDS`).
- `_setv_prompt` runs from `PROMPT_COMMAND` before each prompt. It drops vars that were unset, expires secrets past the TTL, and prints the line.
- Overriding `read` itself was rejected: a function wrapper cannot reliably tell which arguments are variable names, and it would affect anything sourced into the shell.

## Integration with cmdhelp (names only, never values)

The bash keybinding passes cmdhelp the **names and kinds** of setv variables (`CMDHELP_SETV="DBPASS:s DBUSER:p"`). Values
never leave the shell, which keeps the property that made the prompt line win.

- **Explanations** know your variables: in `PGPASSWORD=$DBPASS psql -U $DBUSER` the explanation says
  `$DBPASS is a setv secret` and `$DBUSER is set via setv`.
- **When a password lands in history** (`mysql -pS3cret`, `curl -u user:pw`, `sqlplus scott/tiger@db`,
  `Authorization: Bearer ...`), the next time you open cmdhelp or run `??` the first suggestions are:
  1. `history -d $((HISTCMD-1))`: delete that entry (bash; the offset is right for both the menu and `??`)
  2. `setv -sl DBPASS`, or `read -rsp 'Password: ' DBPASS; echo` when setv isn't on
  3. the same command using the variable: `MYSQL_PWD="${DBPASS}" mysqldump -uroot appdb | gzip > a.gz`
     (for mysql, `MYSQL_PWD` also keeps the password out of `ps`), `sqlplus scott/${DBPASS}@ORCL`, or
     `curl -H "Authorization: Bearer ${SECRET}" ...`. Single quotes are switched to double quotes so the variable
     expands, and the rewrite is skipped when that switch would change the command.

## Ideas for later

- zsh port (`read -s`, `precmd` hook, or show the line in `RPROMPT`).
- ~~Integrate with the cmdhelp TUI as an optional sidebar view.~~ Dropped: showing values in the cmdhelp process would
  hand secrets to another process. The names-only bridge above gives the useful part.
- `setv -c NAME`: copy a secret to the clipboard without printing it.
- Per-variable TTL (`setv -t 10m NAME`).
- Save and restore plain (non-secret) sets per project, like a lightweight `.env`.
