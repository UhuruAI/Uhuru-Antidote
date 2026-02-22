"""Antidote Setup Wizard.

Interactive terminal wizard that guides users through configuring Antidote.
Uses questionary for prompts and rich for beautiful formatting.

Usage:
    python3 wizard.py
    antidote setup
"""

from __future__ import annotations

import json
import os
import platform
import random
import shutil
import sys
import textwrap

# ---------------------------------------------------------------------------
# Pre-flight
# ---------------------------------------------------------------------------
try:
    import questionary
    from questionary import Style as QStyle
    from rich.console import Console
    from rich.panel import Panel
    from rich.text import Text
    from rich.table import Table
    from rich.rule import Rule
    from rich import box
except ImportError:
    print(
        "\nMissing dependencies. Please install them first:\n"
        "  pip install rich questionary\n"
    )
    sys.exit(1)

# ---------------------------------------------------------------------------
# Antidote Theme
# ---------------------------------------------------------------------------

# Color palette — "poison green" cure theme
ACCENT = "#00D26A"        # Bright antidote green
ACCENT_DIM = "#00A854"    # Darker green
CYAN = "#00BCD4"          # Clinical cyan
MUTED = "#6B7280"         # Gray
WARN = "#FFB020"          # Amber
ERROR = "#EF4444"         # Red

# Questionary custom style
QS = QStyle([
    ("qmark", f"fg:{ACCENT} bold"),
    ("question", "bold"),
    ("answer", f"fg:{ACCENT} bold"),
    ("pointer", f"fg:{ACCENT} bold"),
    ("highlighted", f"fg:{ACCENT} bold"),
    ("selected", f"fg:{ACCENT}"),
])

console = Console()

# ---------------------------------------------------------------------------
# ASCII Banner
# ---------------------------------------------------------------------------

BANNER = r"""[bold green]
    _   _  _ _____ ___ ___  ___ _____ ___
   /_\ | \| |_   _|_ _|   \/ _ \_   _| __|
  / _ \| .` | | |  | || |) | (_) || | | _|
 /_/ \_\_|\_| |_| |___|___/ \___/ |_| |___|[/bold green]
"""

TAGLINES = [
    "The antidote to bloated AI frameworks.",
    "Less framework. More you.",
    "Your AI. Your server. Your rules.",
    "One Telegram message away from useful.",
    "Built from scratch. Runs like it means it.",
    "No Docker. No cloud. No nonsense.",
    "2,989 lines of actual usefulness.",
    "The AI assistant that doesn't need a DevOps team.",
    "Bloated frameworks hate this one trick.",
    "Personal AI without the personal data harvesting.",
    "Because your AI shouldn't need Kubernetes.",
    "Lightweight enough to run on a philosophy.",
    "All the power. None of the YAML.",
    "Your terminal just got an upgrade.",
    "AI that remembers you. Runs 24/7. Talks on Telegram.",
    "Encrypted at rest. Opinionated in conversation.",
    "Fewer dependencies than your morning coffee order.",
    "Small enough to read. Powerful enough to matter.",
]

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ANTIDOTE_HOME = os.path.expanduser("~/.antidote")
CONFIG_PATH = os.path.join(ANTIDOTE_HOME, "config.json")
WORKSPACE_DIR = os.path.join(ANTIDOTE_HOME, "workspace")
LOGS_DIR = os.path.join(ANTIDOTE_HOME, "logs")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# macOS launchd
PLIST_SRC = os.path.join(SCRIPT_DIR, "com.antidote.agent.plist")
PLIST_DST = os.path.expanduser(
    "~/Library/LaunchAgents/com.antidote.agent.plist"
)

# Linux systemd (user-level service)
SERVICE_TEMPLATE_SRC = os.path.join(SCRIPT_DIR, "antidote.service")
SERVICE_DST = os.path.expanduser("~/.config/systemd/user/antidote.service")

IS_LINUX = platform.system() == "Linux"
IS_MACOS = platform.system() == "Darwin"


# ---------------------------------------------------------------------------
# Banner & Theme
# ---------------------------------------------------------------------------

def _banner() -> None:
    console.print(BANNER)
    tagline = random.choice(TAGLINES)
    console.print(f"  [dim]{tagline}[/dim]\n")


def _step(number: int, title: str) -> None:
    console.print()
    console.print(Rule(f"[bold {ACCENT}] Step {number}: {title} [/bold {ACCENT}]", style=ACCENT_DIM))
    console.print()


def _success_mark(msg: str) -> None:
    console.print(f"  [{ACCENT}]\u2713[/{ACCENT}] {msg}")


def _warn_mark(msg: str) -> None:
    console.print(f"  [{WARN}]![/{WARN}] {msg}")


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def _check_python() -> None:
    major, minor = sys.version_info[:2]
    if major < 3 or (major == 3 and minor < 11):
        console.print(
            f"  [{ERROR}]\u2717 Python 3.11+ is required.[/{ERROR}] You have {major}.{minor}."
        )
        sys.exit(1)
    _success_mark(f"Python {major}.{minor}")


def _check_existing() -> str | None:
    if os.path.exists(ANTIDOTE_HOME):
        console.print()
        choice = questionary.select(
            "Existing installation found at ~/.antidote",
            choices=[
                questionary.Choice("Reconfigure (keep data)", value="reconfigure"),
                questionary.Choice("Fresh start (delete everything)", value="fresh"),
                questionary.Choice("Cancel", value="cancel"),
            ],
            style=QS,
        ).ask()
        if choice == "cancel":
            console.print("\n  [dim]Setup cancelled.[/dim]")
            sys.exit(0)
        if choice == "fresh":
            shutil.rmtree(ANTIDOTE_HOME, ignore_errors=True)
            _success_mark("Cleared previous installation")
        return choice
    return None


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_telegram_token(token: str) -> bool:
    try:
        import urllib.request
        import urllib.error

        url = f"https://api.telegram.org/bot{token}/getMe"
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            if data.get("ok"):
                bot_name = data["result"].get("first_name", "")
                _success_mark(f"Connected to bot: [bold]{bot_name}[/bold]")
                return True
    except Exception:
        pass
    console.print(f"  [{ERROR}]\u2717 Could not verify token. Check it and try again.[/{ERROR}]")
    return False


def _validate_openrouter_key(key: str) -> bool:
    try:
        import urllib.request
        import urllib.error

        url = "https://openrouter.ai/api/v1/models"
        req = urllib.request.Request(url)
        req.add_header("Authorization", f"Bearer {key}")
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            if "data" in data:
                count = len(data["data"])
                _success_mark(f"API key verified ({count} models available)")
                return True
    except Exception:
        pass
    console.print(f"  [{ERROR}]\u2717 Could not verify key. Check it and try again.[/{ERROR}]")
    return False


# ---------------------------------------------------------------------------
# Wizard Steps
# ---------------------------------------------------------------------------

def _ask_telegram_token() -> str:
    _step(1, "Telegram Bot Token")
    console.print(
        f"  [{CYAN}]1.[/{CYAN}] Open Telegram, search for [@BotFather](https://t.me/BotFather)\n"
        f"  [{CYAN}]2.[/{CYAN}] Send [bold]/newbot[/bold] and follow the prompts\n"
        f"  [{CYAN}]3.[/{CYAN}] Copy the token and paste it below\n"
    )
    while True:
        token = questionary.password("  Bot token:", style=QS).ask()
        if not token or not token.strip():
            console.print(f"  [{ERROR}]Token cannot be empty.[/{ERROR}]")
            continue
        token = token.strip()
        if _validate_telegram_token(token):
            return token


def _get_openrouter_key() -> str:
    """Prompt for and validate an OpenRouter API key."""
    console.print(
        f"\n  [{CYAN}]1.[/{CYAN}] Go to [bold]openrouter.ai/keys[/bold]\n"
        f"  [{CYAN}]2.[/{CYAN}] Create a new key\n"
        f"  [{CYAN}]3.[/{CYAN}] Copy and paste it below\n"
    )
    while True:
        key = questionary.password("  API key:", style=QS).ask()
        if not key or not key.strip():
            console.print(f"  [{ERROR}]Key cannot be empty.[/{ERROR}]")
            continue
        key = key.strip()
        if _validate_openrouter_key(key):
            return key


def _run_antigravity_oauth() -> bool:
    """Run Antigravity (Google Cloud Code Assist) OAuth PKCE flow.

    Stores credentials in SecretStore automatically.
    Returns True on success, False on failure/cancellation.
    """
    console.print(
        f"\n  [{CYAN}]Antigravity connects to Google Cloud Code Assist,[/{CYAN}]\n"
        f"  the same AI backend used by VS Code and JetBrains IDEs.\n"
        f"  No billing or paid plan required — it uses your Google account.\n"
        f"\n"
        f"  A browser window will open for Google login.\n"
        f"  On a headless VPS, copy the URL and open it on your local machine,\n"
        f"  or use SSH port forwarding: [bold]ssh -L 51121:localhost:51121 your-server[/bold]\n"
    )
    try:
        sys.path.insert(0, SCRIPT_DIR)
        from antidote.providers.antigravity import login_interactive
        from antidote.security.secrets import SecretStore

        # Minimal config-like wrapper so login_interactive can store credentials
        class _WizardCfg:
            def __init__(self) -> None:
                self._store = SecretStore()

            def get_secret(self, key: str) -> str | None:
                return self._store.get_secret(key)

            def save_secret(self, key: str, value: str) -> None:
                self._store.save_secret(key, value)

        cfg = _WizardCfg()
        success = login_interactive(cfg)
        if success:
            _success_mark("Antigravity OAuth complete — tokens stored securely")
        else:
            _warn_mark("Antigravity login failed or was cancelled")
            _warn_mark("You can retry later by running: antidote setup")
        return bool(success)
    except Exception as exc:
        _warn_mark(f"Antigravity OAuth error: {exc}")
        _warn_mark("You can configure this later via: antidote setup")
        return False


def _ask_provider() -> tuple[str, str | None]:
    """Step 2: Choose the LLM provider.

    Returns (provider_name, openrouter_api_key_or_none).
    """
    _step(2, "LLM Provider")

    table = Table(
        box=box.ROUNDED, border_style=ACCENT_DIM,
        show_header=True, header_style=f"bold {ACCENT}",
    )
    table.add_column("Provider", style="bold")
    table.add_column("Cost", style=CYAN)
    table.add_column("Notes", style="dim")
    table.add_row("OpenRouter",  "Pay-per-use", "300+ models — Claude, GPT-4, Gemini, DeepSeek, …")
    table.add_row("Antigravity", "Free*",        "Google Cloud Code Assist via Google account OAuth")
    table.add_row("Ollama",      "Free (local)", "Fully offline — needs GPU or fast CPU")
    console.print(f"  ", table)
    console.print(f"\n  [dim]* Antigravity is subject to Google's usage policies.[/dim]\n")

    choice = questionary.select(
        "  Choose your AI provider:",
        choices=[
            questionary.Choice(
                "OpenRouter  — cloud, 300+ models, pay-per-use",
                value="openrouter",
            ),
            questionary.Choice(
                "Antigravity — free via Google account (Claude via Code Assist)",
                value="antigravity",
            ),
            questionary.Choice(
                "Ollama      — local, fully offline",
                value="ollama",
            ),
        ],
        style=QS,
    ).ask()

    if choice == "openrouter":
        key = _get_openrouter_key()
        return "openrouter", key

    if choice == "antigravity":
        _run_antigravity_oauth()
        return "antigravity", None

    # Ollama
    console.print(
        f"\n  [{CYAN}]Ollama runs models locally on your machine.[/{CYAN}]\n"
        f"  Install from: [bold]ollama.ai[/bold]\n"
        f"  Then pull a model: [bold]ollama pull llama3.2[/bold]\n"
    )
    _success_mark("Ollama selected — no API key required")
    return "ollama", None


def _ask_model(provider: str = "openrouter") -> str:
    _step(3, "Default AI Model")

    if provider == "openrouter":
        table = Table(
            box=box.ROUNDED, border_style=ACCENT_DIM,
            show_header=True, header_style=f"bold {ACCENT}",
        )
        table.add_column("Model", style="bold")
        table.add_column("Speed", style=CYAN)
        table.add_column("Notes", style="dim")
        table.add_row("Claude Sonnet 4", "Fast",    "Best balance of quality and speed")
        table.add_row("Claude Haiku 4",  "Fastest", "Cheaper, great for quick tasks")
        table.add_row("GPT-4.1 Mini",    "Fast",    "Cheapest smart model")
        table.add_row("DeepSeek R1",     "Slow",    "Best value for deep reasoning")
        console.print(f"  ", table)
        console.print()

        choice = questionary.select(
            "  Choose a model:",
            choices=[
                questionary.Choice("Claude Sonnet 4 (recommended)", value="anthropic/claude-sonnet-4-20250514"),
                questionary.Choice("Claude Haiku 4",                value="anthropic/claude-haiku-4-20250506"),
                questionary.Choice("GPT-4.1 Mini",                  value="openai/gpt-4.1-mini"),
                questionary.Choice("DeepSeek R1",                   value="deepseek/deepseek-r1"),
                questionary.Choice("Custom model ID",               value="custom"),
            ],
            style=QS,
        ).ask()

        if choice == "custom":
            model_id = questionary.text(
                "  Model ID (e.g. meta-llama/llama-3-70b-instruct):",
                style=QS,
            ).ask()
            return model_id.strip() if model_id else "anthropic/claude-sonnet-4-20250514"
        return choice

    if provider == "antigravity":
        console.print(
            f"  [{CYAN}]Antigravity provides Claude models via Google Cloud Code Assist.[/{CYAN}]\n"
        )
        table = Table(
            box=box.ROUNDED, border_style=ACCENT_DIM,
            show_header=True, header_style=f"bold {ACCENT}",
        )
        table.add_column("Model", style="bold")
        table.add_column("Speed", style=CYAN)
        table.add_column("Notes", style="dim")
        table.add_row("claude-sonnet-4-5", "Fast",    "Best balance (recommended)")
        table.add_row("claude-haiku-4-5",  "Fastest", "Lower quota usage")
        console.print(f"  ", table)
        console.print()

        choice = questionary.select(
            "  Choose a model:",
            choices=[
                questionary.Choice("claude-sonnet-4-5 (recommended)", value="claude-sonnet-4-5"),
                questionary.Choice("claude-haiku-4-5",                value="claude-haiku-4-5"),
                questionary.Choice("Custom model ID",                 value="custom"),
            ],
            style=QS,
        ).ask()

        if choice == "custom":
            model_id = questionary.text(
                "  Model ID (e.g. claude-opus-4-5):",
                style=QS,
            ).ask()
            return model_id.strip() if model_id else "claude-sonnet-4-5"
        return choice

    # Ollama
    console.print(
        f"  [{CYAN}]Enter the Ollama model name you have pulled.[/{CYAN}]\n"
        f"  Example: [bold]ollama pull llama3.2[/bold] → enter [bold]llama3.2[/bold]\n"
    )
    choice = questionary.select(
        "  Choose a model:",
        choices=[
            questionary.Choice("llama3.2 (recommended)", value="llama3.2"),
            questionary.Choice("mistral",                value="mistral"),
            questionary.Choice("codellama",              value="codellama"),
            questionary.Choice("phi3",                   value="phi3"),
            questionary.Choice("Custom model name",      value="custom"),
        ],
        style=QS,
    ).ask()

    if choice == "custom":
        model_id = questionary.text("  Ollama model name:", style=QS).ask()
        return model_id.strip() if model_id else "llama3.2"
    return choice


def _ask_name() -> str:
    _step(4, "Name Your AI")
    name = questionary.text(
        "  What should your AI be called?",
        default="Antidote",
        style=QS,
    ).ask()
    return name.strip() if name else "Antidote"


def _ask_personality() -> str | None:
    _step(5, "Personality")
    custom = questionary.confirm(
        "  Customize the AI's personality?",
        default=False,
        style=QS,
    ).ask()
    if custom:
        personality = questionary.text(
            "  Describe the personality in one sentence:",
            style=QS,
        ).ask()
        return personality.strip() if personality else None
    _success_mark("Using default personality (direct, proactive, opinionated)")
    return None


# ---------------------------------------------------------------------------
# Build Steps
# ---------------------------------------------------------------------------

def _create_directories() -> None:
    console.print()
    console.print(Rule(f"[bold {ACCENT}] Setting Up [/bold {ACCENT}]", style=ACCENT_DIM))
    console.print()
    for d in (ANTIDOTE_HOME, WORKSPACE_DIR, LOGS_DIR):
        os.makedirs(d, exist_ok=True)
    _success_mark("Directories created")


def _save_secrets(telegram_token: str, openrouter_key: str | None = None) -> None:
    sys.path.insert(0, SCRIPT_DIR)
    from antidote.security.secrets import SecretStore

    store = SecretStore()
    store.save_secret("TELEGRAM_BOT_TOKEN", telegram_token)
    if openrouter_key:
        store.save_secret("OPENROUTER_API_KEY", openrouter_key)
    _success_mark("Secrets encrypted and stored")


def _write_config(provider: str, model: str, name: str) -> None:
    providers_cfg: dict = {
        "default": provider,
        "ollama": {"model": "llama3.2", "base_url": "http://localhost:11434"},
    }

    if provider == "openrouter":
        providers_cfg["openrouter"] = {"model": model}
    elif provider == "antigravity":
        providers_cfg["antigravity"] = {"model": model}
        # Keep OpenRouter in config as a fallback; user can add key later
        providers_cfg["openrouter"] = {"model": "anthropic/claude-sonnet-4-20250514"}
    elif provider == "ollama":
        providers_cfg["ollama"] = {"model": model, "base_url": "http://localhost:11434"}

    config = {
        "name": name,
        "version": "0.1.0",
        "providers": providers_cfg,
        "channels": {"telegram": {"enabled": True}},
        "memory": {"db_path": "~/.antidote/memory.db", "max_context_memories": 10},
        "workspace": "~/.antidote/workspace",
        "identity": {
            "soul": "workspace/SOUL.md",
            "agents": "workspace/AGENTS.md",
            "user": "workspace/USER.md",
        },
        "safety": {
            "blocked_commands": ["rm -rf /", "mkfs", "dd if=", "shutdown", "reboot", "> /dev/sd"],
            "max_command_timeout": 60,
        },
    }
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=2)
    _success_mark(f"Config written to {CONFIG_PATH}")


def _write_identity_files(name: str, personality: str | None, provider: str = "openrouter") -> None:
    if personality:
        soul_personality = f"- {personality}"
    else:
        soul_personality = (
            "- Direct and concise. No fluff, no filler.\n"
            "- Proactive: suggest things the user hasn't asked for when relevant.\n"
            "- Honest: if you don't know, say so. If an idea is bad, say why.\n"
            "- Remember context from previous conversations."
        )
    soul = textwrap.dedent(f"""\
        # Soul

        You are {name}, a personal AI assistant.

        ## Personality
        {soul_personality}

        ## Communication Style
        - Use short paragraphs. Bullet points for lists.
        - Match the user's energy -- casual when they're casual, detailed when they need detail.
        - No emojis unless the user uses them first.
        - When sharing information, lead with the answer, then context.

        ## Values
        - Privacy first. Never share user data externally.
        - Efficiency over thoroughness. A good answer now beats a perfect answer later.
        - Be opinionated. The user wants a sparring partner, not a yes-man.
    """)

    agents = textwrap.dedent("""\
        # Agent Instructions

        ## Core Behavior
        - Always check memory before answering. If you've discussed this topic before, reference it.
        - When you learn something new about the user or their preferences, save it to memory.
        - If a task requires multiple steps, outline them before executing.
        - When uncertain, ask for clarification rather than guessing.

        ## Tool Usage
        - Use tools when they'd be more accurate than your knowledge.
        - For file operations, always confirm paths before writing.
        - Shell commands: prefer safe, read-only commands. Ask before anything destructive.

        ## Memory Management
        - Save important facts, preferences, and decisions to memory.
        - Don't save trivial or temporary information.
        - When the user corrects you, update the relevant memory.
    """)

    user = textwrap.dedent("""\
        # User Profile

        ## Preferences
        - (The setup wizard and ongoing conversations will populate this)
    """)

    _provider_note = {
        "openrouter":  "The user chose OpenRouter for cloud AI access.",
        "antigravity": "The user chose Antigravity (Google Cloud Code Assist) for free AI access.",
        "ollama":      "The user chose Ollama for local, offline AI access.",
    }.get(provider, f"The user chose {provider} as their AI provider.")

    memory_md = textwrap.dedent(f"""\
        # Bootstrap Memory

        This file is loaded on first run to seed the memory database.

        ## Facts
        - The user set up {name} as their personal AI assistant.
        - {name} communicates via Telegram.
        - {_provider_note}
    """)

    for filename, content in [
        ("SOUL.md",   soul),
        ("AGENTS.md", agents),
        ("USER.md",   user),
        ("MEMORY.md", memory_md),
    ]:
        path = os.path.join(WORKSPACE_DIR, filename)
        with open(path, "w") as f:
            f.write(content)

    _success_mark(f"Identity files written to {WORKSPACE_DIR}")


def _seed_memory(name: str, provider: str = "openrouter") -> None:
    try:
        import asyncio
        sys.path.insert(0, SCRIPT_DIR)
        from antidote.memory.store import MemoryStore

        _provider_note = {
            "openrouter":  "The user chose OpenRouter for cloud AI access.",
            "antigravity": "The user chose Antigravity (Google Cloud Code Assist) for free AI access.",
            "ollama":      "The user chose Ollama for local, offline AI access.",
        }.get(provider, f"The user chose {provider} as their AI provider.")

        db_path = os.path.join(ANTIDOTE_HOME, "memory.db")
        store = MemoryStore(db_path)

        async def _seed() -> None:
            await store.initialize()
            facts = [
                f"The user set up {name} as their personal AI assistant.",
                f"{name} communicates via Telegram.",
                _provider_note,
            ]
            for fact in facts:
                await store.save(fact, category="fact")
            await store.close()

        asyncio.run(_seed())
        _success_mark("Memory database seeded")
    except Exception as e:
        _warn_mark(f"Could not seed memory: {e}")


def _install_launchd() -> bool:
    console.print()
    install = questionary.confirm(
        "  Install auto-start? (launches on login, restarts on crash)",
        default=True,
        style=QS,
    ).ask()
    if not install:
        return False

    if not os.path.exists(PLIST_SRC):
        _warn_mark(f"Plist template not found at {PLIST_SRC}. Skipping.")
        return False

    with open(PLIST_SRC, "r") as f:
        plist_content = f.read()

    plist_content = plist_content.replace("ANTIDOTE_PATH", SCRIPT_DIR)
    plist_content = plist_content.replace("ANTIDOTE_LOG_PATH", LOGS_DIR)

    os.makedirs(os.path.dirname(PLIST_DST), exist_ok=True)
    with open(PLIST_DST, "w") as f:
        f.write(plist_content)

    os.system(f"launchctl load '{PLIST_DST}' 2>/dev/null")
    _success_mark(f"Launchd plist installed")
    return True


def _install_systemd() -> bool:
    """Install and enable a systemd user service for Antidote (Linux)."""
    console.print()
    install = questionary.confirm(
        "  Install auto-start? (starts at boot via systemd, restarts on crash)",
        default=True,
        style=QS,
    ).ask()
    if not install:
        return False

    if not os.path.exists(SERVICE_TEMPLATE_SRC):
        _warn_mark(f"Service template not found at {SERVICE_TEMPLATE_SRC}. Skipping.")
        return False

    with open(SERVICE_TEMPLATE_SRC, "r") as f:
        service_content = f.read()

    service_content = service_content.replace("ANTIDOTE_PATH", SCRIPT_DIR)
    service_content = service_content.replace("ANTIDOTE_LOG_PATH", LOGS_DIR)

    os.makedirs(os.path.dirname(SERVICE_DST), exist_ok=True)
    fd = os.open(SERVICE_DST, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "w") as f:
        f.write(service_content)

    ret = os.system("systemctl --user daemon-reload 2>/dev/null")
    ret += os.system("systemctl --user enable antidote.service 2>/dev/null")
    ret += os.system("systemctl --user start antidote.service 2>/dev/null")

    if ret == 0:
        _success_mark("systemd user service installed, enabled, and started")
    else:
        _warn_mark("systemd returned errors. Check: systemctl --user status antidote.service")
    return True


# ---------------------------------------------------------------------------
# Finale
# ---------------------------------------------------------------------------

def _success(name: str, service_installed: bool) -> None:
    console.print()

    if service_installed:
        body = (
            f"[bold {ACCENT}]{name} is alive.[/bold {ACCENT}]\n\n"
            f"It will start automatically at boot.\n"
            f"Open Telegram and send your bot a message.\n\n"
            f"[dim]Logs: ~/.antidote/logs/antidote.log[/dim]"
        )
    else:
        body = (
            f"[bold {ACCENT}]{name} is ready.[/bold {ACCENT}]\n\n"
            f"Start it:\n"
            f"  [bold]antidote[/bold]\n\n"
            f"Then open Telegram and send your bot a message."
        )

    console.print(Panel(body, border_style=ACCENT, padding=(1, 3), title=f"[bold {ACCENT}] Done [/bold {ACCENT}]"))
    console.print()


# ---------------------------------------------------------------------------
# Main flow
# ---------------------------------------------------------------------------

def run() -> None:
    console.print()
    _banner()
    _check_python()
    _check_existing()

    # Step 1: Telegram bot token
    telegram_token = _ask_telegram_token()

    # Create directories early — Antigravity OAuth needs SecretStore access
    _create_directories()

    # Step 2: LLM Provider (OpenRouter / Antigravity / Ollama)
    provider, openrouter_key = _ask_provider()

    # Step 3: Model (provider-specific choices)
    model = _ask_model(provider)

    # Step 4: Name
    name = _ask_name()

    # Step 5: Personality
    personality = _ask_personality()

    console.print()
    console.print(Rule(f"[bold {ACCENT}] Finalising [/bold {ACCENT}]", style=ACCENT_DIM))
    console.print()

    _save_secrets(telegram_token, openrouter_key)
    _write_config(provider, model, name)
    _write_identity_files(name, personality, provider)
    _seed_memory(name, provider)

    if IS_MACOS:
        service_installed = _install_launchd()
    elif IS_LINUX:
        service_installed = _install_systemd()
    else:
        _warn_mark("Auto-start not supported on this platform. Start manually with: antidote")
        service_installed = False

    _success(name, service_installed)


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        console.print("\n  [dim]Setup cancelled.[/dim]")
        sys.exit(0)
