# cmdhelp

An interactive helper for shell commands. Start typing a command (`tar`, `awk`, `tcpdump`, `iptables`...) and it suggests options and ready-made combinations, each with an explanation. You pick one and the finished line lands in your shell prompt, ready to edit or run.

## Install

### Fedora / RHEL / Rocky / Alma / Oracle Linux / CentOS 7 (dnf or yum)

```sh
sudo curl -fsSL -o /etc/yum.repos.d/cmdhelp.repo https://arkadiese.github.io/cmdhelp/cmdhelp.repo
sudo dnf install cmdhelp
```

Or a single RPM without adding the repo:

```sh
sudo dnf install https://github.com/arkadiese/cmdhelp/releases/download/v0.2.0/cmdhelp-0.2.0-1.noarch.rpm
```

On EL7 (CentOS 7, RHEL 7, OL7), use `yum install cmdhelp`. Python 3.6 comes along from the base repo, and the package is
built to be readable by rpm 4.11.

On EL6 (CentOS 6, RHEL 6, OL6), enable EPEL first. yum then installs EPEL's `python34` along with cmdhelp. `??`,
`cmdhelp -e`, `cmdhelp -s` and `--context` work in full. The keybinding opens a **plain numbered menu** instead
of the live one, because the bundled prompt_toolkit needs Python 3.6. It has the same suggestions: type a number
to put it on your prompt, type words to filter, or press Enter to keep your line.
If the box also has a Python 3.6+ from somewhere else (IUS `python36u`, Software Collections), `/usr/bin/cmdhelp` uses
the newest `python3.x` it finds, and you get the full live menu.
You can force the plain menu anywhere with `CMDHELP_SIMPLE=1`, for example in a terminal where the live menu misbehaves.

The package installs `/usr/bin/cmdhelp` and changes nobody's shell until they opt in:

```sh
cmdhelp --enable        # for your user: keybindings + ?? in new bash shells (cmdhelp --disable to undo)
```

- For zsh, also add `source /usr/share/cmdhelp/cmdhelp.zsh` to `~/.zshrc`.
- An admin can enable it for every user with `sudo touch /etc/cmdhelp/enable-all`.
- `CMDHELP_DISABLE=1` always wins.

### Debian / Ubuntu (apt)

```sh
sudo curl -fsSL -o /usr/share/keyrings/cmdhelp.gpg https://arkadiese.github.io/cmdhelp/cmdhelp-archive-keyring.gpg
echo "deb [signed-by=/usr/share/keyrings/cmdhelp.gpg] https://arkadiese.github.io/cmdhelp/deb/ ./" | sudo tee /etc/apt/sources.list.d/cmdhelp.list
sudo apt update && sudo apt install cmdhelp
```

Or a single file: download `cmdhelp_<version>-1_all.deb` from the GitHub release and run `sudo apt install ./cmdhelp_<version>-1_all.deb`.
Tested on Debian 12 and Ubuntu 20.04, 22.04 and 24.04 (Debian 11 is end of life and its mirrors no longer serve it, so CI skips it). It is the same key as the RPM repo, and apt rejects an index
or a Release file that was altered after signing.

Enable it the same way as on RPM systems (`cmdhelp --enable`, then `cmdhelp --enable setv` if you want setv). Debian and Ubuntu only
read `/etc/profile.d` in login shells, so `--enable` also adds a small marked block to your own `~/.bashrc`, so new terminal tabs and
tmux windows load it too. `cmdhelp --disable` removes the block again and leaves the rest of the file untouched.

### Anywhere else

```sh
sh install.sh            # copies cmdhelp.pyz to ~/.local/bin, adds a line to ~/.bashrc and ~/.zshrc
```

Requirements: Python 3.6 or newer, nothing else (prompt_toolkit is bundled inside the .pyz).
For a server where you don't want to install anything, copy only `cmdhelp.pyz` (attached to every GitHub release) and run `python3 cmdhelp.pyz`.

## Use

| Key / command | What it does |
|---|---|
| **Ctrl+Space**, **Alt+h** (or **Esc** then **h**), **Ctrl+X** then **h** in bash/zsh | Opens the helper with whatever you already typed. Ctrl+X h works in terminals that swallow the others (MobaXterm, PuTTY). |
| **Ctrl+Space** or **Ctrl+]** on bash 4.1/4.2 (EL6, EL7) | Those bash versions can't run a keybinding function from a two-key sequence, so they get two single keys instead. |
| `cmdhelp` | Opens the helper standalone (prints the chosen line) |
| `?? <command line>` | Explains a command line token by token |
| `??` (no args) | Explains your previous command, what its exit code means, and what to try next |
| `cmdhelp --context` | Just the suggestions for where you are and what you last ran |
| `cmdhelp -s tar` | Cheat sheet for a command |
| `cmdhelp -m verbose ...` | Picks a mode (`min`, `normal`, `verbose`; or set `CMDHELP_MODE`) |

Inside the helper:

- **Type a command name** to get suggestions ranked by your own shell history first, then by the top-500 list.
- **Type a word that isn't a command** (`compress`, `firewall`, `dns`) to see commands that do that.
- **`-`** lists options with explanations. Keep typing letters to build bundles: `tar -xz` suggests `v` and `f` next, learned from real use cases.
- **Space, then keywords** filters ready-made combos: `tar exclude`, `find delete`, `tcpdump syn`, `rsync mirror`, `ssh tunnel`.
- **Related commands** are suggested for the tool you typed (`lpstat` points to `lpadmin`, `lpq`, `cancel`, `cupsenable`...; `tar` to `gzip`, `zip`, `rsync`). On a bare command they appear as `[related]` completions you can pick to jump straight to that tool. Drawn from curated families, hand-written see-also lists, and same-category tools.
- **Enter** on a combo puts the whole line in your prompt. Enter on an option inserts it and you keep typing. Enter with nothing highlighted accepts the line.
- **F2** cycles the mode (minimal, normal, verbose). **F3** shows the cheat sheet. **F1** shows help. **PgUp/PgDn** scroll. **Esc** quits.

Nothing is ever executed. The helper only edits your prompt line.

## Subcommands and keys

For tools built around subcommands (tmux, virsh, ...), cmdhelp reads the subcommand list straight from **your** man
page. That includes aliases (`attach` = `attach-session`) and each subcommand's own options, explained from the man
text. So `tmux capture-pane -S -100` explains `-S` as the start line, not tmux's global socket option.
Tools that accept abbreviations are understood too: `tmux a` = attach-session, `ip a` = addr, `ip r` = route.

Key bindings used *inside* a program (`Ctrl+b d` in tmux, and the `<Ctrl ...>` examples on 119 tldr pages) are shown
as hints under "Keys inside ..." and are never pasted onto your prompt.

While you type, the pane shows how much there is for the command, for example
`tmux: 25 use cases · 8 options (type -) · 95 subcommands · 21 keys · F3 cheat sheet`.

## Your own history first

Type `curl ` and the first suggestions are **your own past curl lines** (`curl -skv https://host.something/api  [history] used 5x`),
then the ready-made use cases. They're ranked by how recently, then how often, you used them, and they narrow as you type:
`curl -s` keeps lines starting that way, and `curl host` keeps lines containing "host". This works for your own scripts too
(`./deploy.sh `). Highlighting a line explains it in the pane below, so you can see what `-skv` does.

The history files (`~/.bash_history`, `~/.zsh_history`, fish) are read locally and nothing is stored. bash writes its history
file only when the shell exits, so the keybinding also passes along the current session's last 300 commands through the
environment, the same way as the last command.

Passwords and tokens are **masked on screen** (`curl -u admin:****`, `Authorization: Bearer ****`, `mysql -p****`,
`sqlplus scott/****@db`, `https://user:****@host`). Picking the line still inserts the exact text, the same as Ctrl+R.

## setv: variables without passwords in history

`setv` defines shell variables through `read`, so values never appear on the command line or in `~/.bash_history`.
A line above the prompt shows what's set, with secrets masked:

```
$ setv DBUSER
DBUSER: aviv_ro
$ setv -sl DBPASS
DBPASS:
[ DBUSER=aviv_ro DBPASS=•••••• ]
$ PGPASSWORD=$DBPASS psql -h db1 -U $DBUSER app
```

It ships with the RPM as its own opt-in, `cmdhelp --enable setv` (bash 4.0+, EL6 included). cmdhelp only gets the
variable *names*, never their values. That's enough for it to explain `$DBPASS` as a setv secret and, after a command
that put a password into history, to offer deleting that history entry plus the setv way of running it.
Design, security model and details: [docs/setv.md](docs/setv.md).

## Context: it knows what you just did

When you open the helper on an empty line, it starts from three things the shell already knows:
- **The last command and its exit code:**
  - after a failure: `[fix]` suggestions, picked by what failed and how (exit code)
  - after a success: `[next]` steps
- **The current directory:** `[here]` suggestions for the files in it.

| You just ran | Exit | It offers |
|---|---|---|
| `tar -xzf backup.tgz` | 2 | `file backup.tgz` (gzip, xz, or an HTML error page?), `tar -tvf backup.tgz \| head` |
| `curl https://api.example.com` | 7 | `nc -zv -w3 api.example.com 443`, `ip route get ...`, `curl -sSv ...` |
| `curl https://...` | 60 | `openssl s_client ... \| openssl x509 -noout -dates -issuer` |
| `systemctl restart nginx` | 1 | `systemctl status nginx -l --no-pager`, `journalctl -xeu nginx` |
| `ssh -p 2222 root@10.0.0.5` | 255 | `ssh -vvv -p 2222 ...`, `nc -zv 10.0.0.5 2222` |
| `grep a.b conf` | 1 | it says "no match is not an error", then `grep -i`, `grep -rn`, `grep -F` |
| `sl -la` | 127 | `ls -la` (only commands installed on this box) |
| `make` | 137 | "killed by SIGKILL, often the OOM killer", then `dmesg -T \| grep -i 'killed process'` |
| `sqlplus / as sysdba` | 1 | `echo $ORACLE_HOME $ORACLE_SID`, `lsnrctl status`, `ps -ef \| grep [p]mon_` |
| `vim /etc/ssh/sshd_config` | 0 | `sshd -t` (check before you restart and lock yourself out) |
| `firewall-cmd --add-port=8080/tcp` | 0 | `firewall-cmd --runtime-to-permanent` |
| `wget .../pkg.tar.gz` | 0 | `tar -tvf pkg.tar.gz`, `sha256sum`, `file` |

**Version-aware:** examples on the internet (and in tldr) are written for the newest version of each tool.
cmdhelp compares every `--option` with the man page of the version installed on that box. In use cases, options
your version doesn't have get a red `[not in your rsync: --fsync]` label and move to the bottom. In explanations they
show in red. After a command fails because of one (`rsync: --fsync: unknown option`, exit 1), the first `[fix]` is
your exact line without it, globs and quotes untouched.

Ready-made use cases marked `*` have real file names from the current folder filled in:
`tar -xzvf archive.tar.gz` becomes `tar -xzvf backup-2026-11-25.tgz`.
Names the command would **write** (`tar -czf OUT`, `zip OUT`, `-o`, `-w`, `> file`) are never filled, so a suggestion can't overwrite an existing file.

**What it does not do:** it never reads command output or file contents, and it records nothing. It looks only at:
- names, sizes and dates in the current folder (at most 400 entries)
- the last command and its exit code

The shell passes these in environment variables of a short-lived subshell, never as arguments, so a password in your last command doesn't show up in `ps`.

## Modes

- **minimal**: a few words per token, e.g. `-c (create) -z (gzip) -v (verbose) -f (archive file)`
- **normal**: one clear sentence per token
- **verbose**: the full explanation with why and when, examples, the common traps people hit on StackOverflow and ServerFault, related combos, and "see also"

## Where the knowledge comes from

| Source | Coverage |
|---|---|
| Hand-curated entries | 42 core tools in depth: dnf, tmux, tar, gzip, gunzip, zip, unzip, xz, grep, awk, sed, find, xargs, sort, uniq, cut, cat, head, tail, wc, tr, tcpdump, iptables, ss, ip, curl, ssh, rsync, nc, nmap, dig, ls, ps, kill, systemctl, journalctl, chmod, chown, du, df, lsof, openssl. Every flag has 3 text levels, plus use cases and pitfalls drawn from the most-voted StackOverflow/unix.SE/ServerFault questions. |
| tldr-pages (GitHub, CC-BY 4.0) | 6,830 commands with community-written use cases (common + linux pages) |
| Your local man pages | Parsed in a background thread the first time you use a command, so typing never waits on `man`. Cached in `~/.cache/cmdhelp`, and re-parsed when the man page changes (path + mtime) or the parser version changes. Best-effort: curated and tldr text always wins. |
| Ranking | A list of 544 commands in 60+ categories (`build/top500.txt`), re-ranked live by your `~/.bash_history` / `~/.zsh_history` |

## Rebuild / extend

```sh
git clone --depth 1 https://github.com/tldr-pages/tldr.git ../tldr
python3 build/build_kb.py ../tldr cmdhelp/data/kb.json.gz
python3 build/make_pyz.py          # writes dist/cmdhelp.pyz
sh packaging/build_rpm.sh          # writes dist/cmdhelp-<ver>-1.noarch.rpm (needs rpm-build)
sh packaging/build_deb.sh          # writes dist/cmdhelp_<ver>-1_all.deb (needs dpkg-deb)
CMDHELP_GPG_KEY_FILE=key.asc sh packaging/sign_and_repo.sh dist site https://example/cmdhelp   # sign + repo (rpm-sign, createrepo_c)
```

### Tests

```sh
python3 -m unittest discover -s tests -t .
```

The tests use stdlib `unittest` only, so they run unchanged on Python 3.6. They cover the tokenizer, the explainer
(bundles, `ps aux`, `find -exec`, `sudo`, pipelines, redirects), ranking and history parsing, the man parser
(GNU/BSD layouts, malformed input), cache invalidation and atomic writes, background enrichment, the completer,
the CLI, shell snippet syntax, and the opt-in gating of the profile.d hook. They also cover the context rules,
safe filling of file names, a guard that fails if the context code ever opens a file, and real bash/zsh sessions
on a terminal that confirm the widget passes exit code and last command via the environment, not argv.
CI (`.github/workflows/tests.yml`) runs them on every push to `main`, on CentOS 7 (Python 3.6, bash 4.2), Rocky 8, Rocky 9,
Fedora and Python 3.12. It also builds the RPM on Fedora and installs that exact file with yum/dnf on CentOS 6 (EPEL
python34), CentOS 7, Rocky 8, Rocky 9 and Fedora, then drives the plain menu on each.

### Supported shell syntax

The explainer understands:
- simple commands, `VAR=x` and wrapper prefixes (`sudo`, `time`, `nohup`, `env`, `timeout`...)
- pipes and `&&` `||` `;` `&`
- redirections (`>`, `>>`, `<`, `2>`, `2>&1`, `&>`, here-string `<<<`)
- quoted arguments, `--`, short-option bundles, BSD letter style (`ps aux`, `tar xzf`), and `find -exec ... \;` / `+`

Process substitution `<( )`, subshells `( )`, `$( )`, and multi-line heredocs are not parsed. They don't crash; the affected tokens are shown as plain arguments.

### Releasing

Bump `__version__` in `cmdhelp/__init__.py`, push, then publish a GitHub Release tagged `vX.Y.Z`
(Releases > Draft a new release, or `gh release create vX.Y.Z --generate-notes`).
The GitHub Actions workflow then does the following:
1. Builds and smoke-tests the RPM in a Fedora container and the .deb in an Ubuntu one.
2. Signs both repositories with the same key and installs from them on Debian, Ubuntu, EL6 to EL9 and Fedora.
3. Attaches the RPM, the .deb and the .pyz to a GitHub Release.
4. Republishes the dnf and apt repos on GitHub Pages.

To add or deepen a command, add a `cmd(...)` block in `build/curated/*.py`. The DSL is in `_dsl.py`: `F()` defines a flag and `C()` a combo, each taking `min` / `normal` / `verbose` text. Then rebuild.

## Layout

```
cmdhelp/            runtime package (stdlib only + vendored prompt_toolkit 3.0.36)
  kb.py             KB loading, history ranking, man-page option parser
  explain.py        tokenizer + explainer (pipes, redirects, sudo, bundles like -xzvf / ps aux, subcommands)
  tui.py            prompt_toolkit interface
  data/kb.json.gz   built knowledge base (1.1 MB)
build/              knowledge-base sources and build scripts
packaging/          RPM spec, .deb and apt repo scripts, profile.d hook, bash/zsh snippets, build_rpm.sh
.github/workflows/  release pipeline (RPM + .deb + GitHub Release + dnf and apt repos on Pages)
install.sh
```

## Signing

Releases are GPG-signed in two places: every RPM, and the repository metadata (`repomd.xml.asc`). So the repo file uses
`gpgcheck=1` and `repo_gpgcheck=1`, and yum/dnf reject a package or an index that was altered after signing.

Public key: https://arkadiese.github.io/cmdhelp/RPM-GPG-KEY-cmdhelp (also attached to each release).
yum/dnf import it on the first install and show its fingerprint. Compare that fingerprint with the one published in
`RPM-GPG-KEY-cmdhelp.fingerprint` next to it, or better, with one you got some other way.

How it is built:
- The key must be **RSA** (3072+ bits). rpm on EL7/EL8 can't verify Ed25519/ECC signatures, and the pipeline refuses other keys.
- Packages are signed with Rocky 8's `rpmsign`. Fedora's newest rpm can write signature formats that EL7 can't read.
- Before anything is published, the release pipeline installs the signed repo with `gpgcheck=1` on CentOS 7, Rocky 8,
  Rocky 9 and Fedora, and checks that a tampered RPM is rejected. CI runs the same chain on every push with a throwaway key.

### Setting up the release key (once)

Generate the key on a machine you trust, not in CI and not in a chat:

```sh
export GNUPGHOME=$(mktemp -d)        # keep it out of your everyday keyring
gpg --quick-gen-key "cmdhelp release signing <arkadiese@users.noreply.github.com>" rsa4096 sign 3y
gpg --armor --export-secret-keys > cmdhelp-signing.key    # private: goes into the GitHub secret
gpg --fingerprint                                          # write the fingerprint down
```

1. Go to Repo > **Settings > Secrets and variables > Actions > New repository secret**:
   - `RPM_GPG_PRIVATE_KEY`: the whole contents of `cmdhelp-signing.key`, including the BEGIN/END lines
   - `RPM_GPG_PASSPHRASE`: the passphrase you chose (leave this secret out if the key has none)
2. Keep an offline backup of `$GNUPGHOME` (an encrypted USB stick, a password manager). Losing the key means rotating
   it, and then every machine has to import a new one.
3. Then remove the local copies: `shred -u cmdhelp-signing.key; rm -rf "$GNUPGHOME"`.

The next published release is signed. Machines that already have the old `cmdhelp.repo` (with `gpgcheck=0`)
should fetch it again:

```sh
sudo curl -fsSL -o /etc/yum.repos.d/cmdhelp.repo https://arkadiese.github.io/cmdhelp/cmdhelp.repo
sudo yum clean metadata && sudo yum upgrade cmdhelp      # answer y to the key import after checking the fingerprint
```

## License

MIT for cmdhelp itself. Bundled third-party material:
- tldr-pages content (in `cmdhelp/data/kb.json.gz`), CC-BY 4.0, https://github.com/tldr-pages/tldr
- prompt_toolkit 3.0.36 (BSD-3-Clause) and wcwidth 0.2.13 (MIT), in `cmdhelp/_vendor/`
