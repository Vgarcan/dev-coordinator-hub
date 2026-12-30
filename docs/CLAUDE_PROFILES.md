# Claude Code accounts on Linux

Use one profile per account. For example, open two terminals in your approved
working directories and run `claude-profile personal` in one and
`claude-profile trabajo` in the other. Each process selects its own settings,
login and conversation history through `CLAUDE_CONFIG_DIR`.

This is a manual setup for the Linux user running the CLI. The Django installer
does not create profiles. The dashboard does not launch agents or select accounts.

## Install once per Linux user

Run as the intended user in Bash. If `$HOME/.local/bin/claude --version`
already works, skip the installer. A VS Code extension alone may only provide
a binary inside the extension directory.

```bash
curl -fsSL https://claude.ai/install.sh | bash -s -- stable
export PATH="$HOME/.local/bin:$PATH"
claude --version
```

Keep the PATH export in ~/.bashrc if needed. For a service, use the absolute
path to the launcher and set HOME to the intended user's home directory.
The Python virtual environment is independent of Claude Code.

## Install the profile launcher

Run this block once on a new host. It writes the local launcher outside Git.

```bash
mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/claude-profile" <<'LAUNCHER'
#!/bin/bash
set -eu
umask 077
if [[ ! ${1-} =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$ ]]; then
    echo 'Uso: claude-profile CUENTA [argumentos de Claude]' >&2
    exit 2
fi
export CLAUDE_CONFIG_DIR="$HOME/.config/claude-profiles/$1"
mkdir -p "$CLAUDE_CONFIG_DIR"
shift
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_BASE_URL
exec "$HOME/.local/bin/claude" "$@"
LAUNCHER
chmod 700 "$HOME/.local/bin/claude-profile"
```

## Create and authenticate accounts

The first invocation creates the directory. Choose a stable name of 1–64
ASCII letters, digits, underscores or hyphens, starting with a letter or digit.
A new spelling creates a new profile. These names are local aliases.

```bash
claude-profile personal auth login
claude-profile personal auth status --text
claude-profile trabajo auth login
claude-profile trabajo auth status --text
```

Follow each CLI prompt. On a headless host, open the displayed link in
your browser and complete the flow in the originating terminal. Use separate
browser profiles or a private window to avoid reusing the first account.
Verify the account and organisation before approving each login. Confirm
organisation permission before using a work account. For required SSO use
`claude-profile trabajo auth login --sso`.

Check both identities locally before assigning work. For each profile,
`auth status --json` should show `loggedIn: true` and the corresponding
`configDirectory` under `~/.config/claude-profiles/`. If the identity is
unclear, run `/status` inside that profile's interactive session.
Keep login links, codes, credentials and account details out of Git and logs.

## Use and switch profiles

```bash
# Interactive session
claude-profile personal

# Add another account on demand
claude-profile revision auth login
claude-profile revision auth status --text

# Sign out of one profile before changing its account
claude-profile trabajo auth logout
claude-profile trabajo auth login
```

Plain `claude` uses the shell's default configuration. Existing credentials
are not copied. If a profile appears signed out, check the Linux user, HOME
and exact alias, then repeat login for that profile. The project preflight
only checks CLI availability. It cannot confirm authentication or quota.

The launcher clears common inherited API credentials and the base URL.
Use a clean shell for Claude subscription accounts. Profiles share the Linux
user's file permissions and project settings. Use separate OS users or
isolated workers when tasks require a security boundary. For future automation,
select an approved profile explicitly per task and verify its identity before
execution. Keep credentials on the host.
