"""Antidote entry point.

Wires all components together (Config, Provider, Memory, Tools, Context,
AgentLoop, TelegramChannel) and runs the bot with graceful shutdown on
SIGINT / SIGTERM.

Usage:
    antidote          # run the bot (auto-launches wizard if no config)
    antidote setup    # run the setup wizard
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import signal
import sys

BANNER = r"""[bold green]
    _   _  _ _____ ___ ___  ___ _____ ___
   /_\ | \| |_   _|_ _|   \/ _ \_   _| __|
  / _ \| .` | | |  | || |) | (_) || | | _|
 /_/ \_\_|\_| |_| |___|___/ \___/ |_| |___|[/bold green]"""

TAGLINES = [
    "The antidote to bloated AI frameworks.",
    "Less framework. More you.",
    "Your AI. Your server. Your rules.",
    "One Telegram message away from useful.",
    "No Docker. No cloud. No nonsense.",
    "All the power. None of the YAML.",
    "AI that remembers you. Runs 24/7. Talks on Telegram.",
    "Encrypted at rest. Opinionated in conversation.",
    "Small enough to read. Powerful enough to matter.",
]

CONFIG_PATH = os.path.expanduser("~/.antidote/config.json")


def _print_banner() -> None:
    try:
        from rich.console import Console
        c = Console()
        c.print(BANNER)
        c.print(f"  [dim]{random.choice(TAGLINES)}[/dim]\n")
    except ImportError:
        print("\n  ANTIDOTE")
        print(f"  {random.choice(TAGLINES)}\n")


def _run_wizard() -> None:
    """Import and run the setup wizard."""
    script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    wizard_path = os.path.join(script_dir, "wizard.py")

    if os.path.exists(wizard_path):
        # Run wizard as a module
        import importlib.util
        spec = importlib.util.spec_from_file_location("wizard", wizard_path)
        wizard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wizard)
        wizard.run()
    else:
        print(f"  Wizard not found at {wizard_path}")
        print("  Set env vars manually:")
        print("    export OPENROUTER_API_KEY=your-key")
        print("    export TELEGRAM_BOT_TOKEN=your-token")
        sys.exit(1)


async def main() -> None:
    from antidote.config import Config
    from antidote.providers import get_provider
    from antidote.memory.store import MemoryStore
    from antidote.memory.docs import DocStore
    from antidote.memory.activity_log import ActivityLog
    from antidote.memory.tasks import TaskStore
    from antidote.memory.media import MediaStore
    from antidote.memory.metrics import MetricsStore
    from antidote.tools.registry import ToolRegistry
    from antidote.tools.filesystem import ReadFileTool, WriteFileTool, ListDirTool
    from antidote.tools.shell import RunCommandTool
    from antidote.tools.knowledge import (
        IngestDocumentTool,
        ListDocumentsTool,
        ScheduleTaskTool,
        SearchDocumentsTool,
    )
    from antidote.tools.whisper_tool import TranscribeAudioTool
    from antidote.tools.summarizer import (
        SummarizePodcastTool,
        SummarizeURLTool,
        SummarizeYouTubeTool,
    )
    from antidote.scheduler.cron import CronScheduler
    from antidote.agent.context import ContextBuilder
    from antidote.agent.loop import AgentLoop
    from antidote.channels.telegram import TelegramChannel
    from antidote.channels.webhook import WebhookChannel
    from antidote.channels.web_dashboard import WebDashboard
    from antidote.tools.tts_tool import TextToSpeechTool
    from antidote.tools.image_gen import GenerateImageTool
    from antidote.tools.browser import (
        BrowseURLTool,
        ClickElementTool,
        FillFormTool,
        TakeScreenshotTool,
    )
    from antidote.providers.mcp_client import MCPClient
    from antidote.agent.subagent import SubAgentManager, SpawnSubAgentTool, CheckTaskTool, CancelTaskTool, ListTasksTool
    from antidote.agent.team import AgentTeam, DelegateToSpecialistTool, ListSpecialistsTool
    from antidote.tools.create_skill import CreateSkillTool
    from antidote.tools.dashboard_tools import (
        LogMetricTool,
        ProposeTaskTool,
        UploadContentTool,
        ReadTasksTool,
        ReadMetricsTool,
    )

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
    )
    logger = logging.getLogger("antidote")

    config = Config()

    # --- Provider ---
    provider = get_provider()

    # --- Web dashboard (created early so it can be attached to memory/scheduler) ---
    dashboard = WebDashboard(config)

    # --- Memory ---
    memory = MemoryStore(config.memory.db_path)
    await memory.initialize()

    # --- Document knowledge base ---
    doc_db_path = os.path.join(os.path.expanduser("~/.antidote"), "documents.db")
    doc_store = DocStore(doc_db_path)
    await doc_store.initialize()

    # --- Activity log (persistent, SAST timestamps) ---
    activity_log = ActivityLog(os.path.join(os.path.expanduser("~/.antidote"), "activity.db"))
    await activity_log.initialize()

    # --- Kanban task store ---
    task_store = TaskStore(os.path.join(os.path.expanduser("~/.antidote"), "tasks.db"))
    await task_store.initialize()

    # --- Media / content store ---
    media_cfg = config.get("media", {})
    if hasattr(media_cfg, "to_dict"):
        media_cfg = media_cfg.to_dict()
    media_cfg = media_cfg or {}
    media_store = MediaStore(
        os.path.join(os.path.expanduser("~/.antidote"), "media.db"),
        os.path.expanduser(media_cfg.get("storage_dir", "~/.antidote/media")),
    )
    await media_store.initialize()

    # --- Business metrics store ---
    metrics_store = MetricsStore(os.path.join(os.path.expanduser("~/.antidote"), "metrics.db"))
    await metrics_store.initialize()

    # --- Whisper config ---
    whisper_cfg = config.get("whisper", {})
    if hasattr(whisper_cfg, "to_dict"):
        whisper_cfg = whisper_cfg.to_dict()
    whisper_model = (whisper_cfg.get("model", "base") if whisper_cfg else "base")
    whisper_device = (whisper_cfg.get("device", "cpu") if whisper_cfg else "cpu")

    # --- Tools ---
    tools = ToolRegistry(activity_log=activity_log)
    # Core tools
    tools.register(ReadFileTool(config))
    tools.register(WriteFileTool(config))
    tools.register(ListDirTool(config))
    tools.register(RunCommandTool(config))
    # Document knowledge base
    tools.register(IngestDocumentTool(doc_store))
    tools.register(SearchDocumentsTool(doc_store))
    tools.register(ListDocumentsTool(doc_store))
    # Voice transcription
    tools.register(TranscribeAudioTool(model_name=whisper_model, device=whisper_device))
    # Summarizers
    tools.register(SummarizeURLTool())
    tools.register(SummarizeYouTubeTool())
    tools.register(SummarizePodcastTool())
    # Browser automation
    tools.register(BrowseURLTool(config))
    tools.register(ClickElementTool(config))
    tools.register(FillFormTool(config))
    tools.register(TakeScreenshotTool(config))

    # --- Agent ---
    context = ContextBuilder(config, memory, tools, doc_store=doc_store)
    agent = AgentLoop(provider, context, memory, tools)

    # --- Channels: create objects early so closures can reference them ---
    telegram = TelegramChannel(config)
    webhook = WebhookChannel(config)

    # Shared response sender: routes AI replies back to Telegram
    async def _send_response(chat_id: str, text: str) -> None:
        from antidote.channels.base import OutgoingMessage
        await telegram.send(OutgoingMessage(text=text, chat_id=chat_id))

    # Dashboard-aware process_message wrapper: logs messages for the web UI
    _base_process = agent.process_message

    async def _tracked_process(msg) -> str:
        dashboard.record_message("user", msg.text, msg.chat_id)
        response = await _base_process(msg)
        if response:
            dashboard.record_message("assistant", response, msg.chat_id)
        return response

    agent.process_message = _tracked_process

    # --- Cron scheduler ---
    scheduler = CronScheduler(
        on_message=agent.process_message,
        send_response=_send_response,
    )
    # schedule_task tool registered after scheduler is ready
    tools.register(ScheduleTaskTool(scheduler))

    # Attach memory + scheduler + new stores to dashboard
    dashboard.attach(
        memory=memory,
        scheduler=scheduler,
        task_store=task_store,
        media_store=media_store,
        metrics_store=metrics_store,
        activity_log=activity_log,
        doc_store=doc_store,
    )

    # --- Composio (optional — only registered when API key is present) ---
    composio_key = config.get_secret("COMPOSIO_API_KEY")
    if composio_key:
        from antidote.tools.composio_tool import (
            ComposioActionTool,
            ComposioListAppsTool,
            ComposioListActionsTool,
        )
        composio_cfg = config.get("composio", {})
        if hasattr(composio_cfg, "to_dict"):
            composio_cfg = composio_cfg.to_dict()
        entity_id = (composio_cfg.get("entity_id", "default") if composio_cfg else "default")
        tools.register(ComposioActionTool(composio_key, entity_id))
        tools.register(ComposioListAppsTool(composio_key, entity_id))
        tools.register(ComposioListActionsTool(composio_key, entity_id))
        logger.info("Composio integration enabled (entity: %s)", entity_id)
    else:
        logger.info(
            "Composio not configured — set COMPOSIO_API_KEY in secrets to enable "
            "Gmail, Calendar, Slack, Notion, and 1000+ app integrations."
        )

    # --- MCP servers (optional — loaded from config.mcp.servers) ---
    mcp_client = MCPClient(config)
    mcp_tools = await mcp_client.load_tools()
    for mcp_tool in mcp_tools:
        tools.register(mcp_tool)
    if mcp_tools:
        logger.info("MCP: registered %d tool(s) from external servers", len(mcp_tools))

    # --- Skills system ---
    skills_cfg = config.get("skills", {})
    if hasattr(skills_cfg, "to_dict"):
        skills_cfg = skills_cfg.to_dict()
    skills_cfg = skills_cfg or {}
    enabled_skills = skills_cfg.get("enabled", []) or []
    user_skills_dir = os.path.expanduser(
        skills_cfg.get("user_skills_dir", "~/.antidote/skills")
    )
    # Load built-in skills
    builtin_skills_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills")
    n_builtin = tools.scan_skills_dir(builtin_skills_dir, config=config, enabled=enabled_skills or None)
    # Load user skills from ~/.antidote/skills/
    os.makedirs(user_skills_dir, exist_ok=True)
    n_user = tools.scan_skills_dir(user_skills_dir, config=config, enabled=enabled_skills or None)
    logger.info("Skills loaded: %d built-in + %d user-defined", n_builtin, n_user)
    # Skill creator tool (always available)
    tools.register(CreateSkillTool(user_skills_dir))

    # --- Phase 5: TTS and image generation ---
    tools.register(TextToSpeechTool(config))
    tools.register(GenerateImageTool(config))

    # --- Dashboard tools (agent-facing, read/propose only) ---
    tools.register(LogMetricTool(metrics_store))
    tools.register(ProposeTaskTool(task_store, activity_log))
    tools.register(UploadContentTool(media_store, activity_log))
    tools.register(ReadTasksTool(task_store))
    tools.register(ReadMetricsTool(metrics_store))

    # --- Background sub-agents ---
    # Agent must be created before SubAgentManager so we can pass process_message
    sub_manager = SubAgentManager(on_message=agent.process_message)
    tools.register(SpawnSubAgentTool(sub_manager))
    tools.register(CheckTaskTool(sub_manager))
    tools.register(CancelTaskTool(sub_manager))
    tools.register(ListTasksTool(sub_manager))

    # --- Agent team (specialist delegation) ---
    team_cfg = config.get("team", {})
    if hasattr(team_cfg, "to_dict"):
        team_cfg = team_cfg.to_dict()
    team_enabled = (team_cfg.get("enabled", True) if team_cfg else True)
    if team_enabled:
        team = AgentTeam(config, provider)
        team.load()
        tools.register(DelegateToSpecialistTool(team, tools))
        tools.register(ListSpecialistsTool(team))

    # --- Graceful shutdown ---
    shutdown_event = asyncio.Event()

    def _request_shutdown() -> None:
        logger.info("Shutdown signal received")
        shutdown_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _request_shutdown)

    _print_banner()
    logger.info("Antidote is running. Send a message on Telegram.")

    scheduler.start()
    await dashboard.start()
    await telegram.start(on_message=agent.process_message)
    await webhook.start(on_message=agent.process_message, send_response=_send_response)

    # Block until shutdown is requested
    await shutdown_event.wait()

    logger.info("Shutting down gracefully...")
    scheduler.stop()
    await dashboard.stop()
    await webhook.stop()
    await telegram.stop()
    await mcp_client.close()
    await memory.close()
    await activity_log.close()
    await task_store.close()
    await media_store.close()
    await metrics_store.close()
    logger.info("Goodbye.")


def cli() -> None:
    """Entry point: `antidote` or `antidote setup`"""
    # Handle subcommands
    if len(sys.argv) > 1 and sys.argv[1] == "setup":
        _run_wizard()
        return

    # Auto-launch wizard if no config exists
    if not os.path.exists(CONFIG_PATH):
        _print_banner()
        print("  No configuration found. Starting setup wizard...\n")
        _run_wizard()
        # After wizard, ask if they want to start
        try:
            answer = input("  Start Antidote now? [Y/n] ").strip().lower()
            if answer in ("", "y", "yes"):
                pass  # fall through to main()
            else:
                print("\n  Run `antidote` when you're ready.")
                return
        except (KeyboardInterrupt, EOFError):
            print()
            return

    # Run the bot
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except ValueError as e:
        print(f"\n  Error: {e}")
        print("\n  Run `antidote setup` to reconfigure.\n")
        sys.exit(1)
    except Exception as e:
        print(f"\n  Fatal error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    cli()
