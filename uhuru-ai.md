# My Custom AI Framework - Ingredient List

> **Purpose**: This document defines the selected features, skills, and architectural patterns
> for building a custom AI agent framework. Each item includes a description of what it does,
> which reference frameworks implement it, and enough context for Claude Code to understand
> the implementation requirements.
>
> **Reference repos**: Located at `/Users/marwankashef/Desktop/YouTube/OpenClaw Antidote/`
> **Full analysis**: See `FRAMEWORK-DEEP-DIVE.md` in the same directory.

---

**Total selected items: 28**

## Identity & Personality

### 1. Soul.md Personality File

**What it does**: Define your AI's personality, values, and communication style in a simple text file. Like writing a character sheet.

**Reference implementations**: OpenClaw, NanoBot, ZeroClaw, PicoClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- ZeroClaw (`./zeroclaw/`): Rust trait-based, check `src/tools/` directory
- NanoBot (`./nanobot/`): Python, check `nanobot/skills/` and `nanobot/agent/tools/`
- PicoClaw (`./picoclaw/`): Go, check `workspace/skills/` and `pkg/tools/`

---

## Security & Safety

### 1. Encrypted Secret Store

**What it does**: API keys stored with military-grade encryption (ChaCha20). Even if someone steals the file, they can't read it.

**Reference implementations**: ZeroClaw, IronClaw

**Where to find reference code**:
- ZeroClaw (`./zeroclaw/`): Rust trait-based, check `src/tools/` directory
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`

---

### 2. Secret Leak Detection

**What it does**: Scans tool outputs before they reach the AI to ensure your API keys and passwords aren't accidentally exposed.

**Reference implementations**: IronClaw

**Where to find reference code**:
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`

---

### 3. Prompt Injection Defense

**What it does**: Detects and blocks attempts to trick your AI with hidden instructions in web pages or messages. Multi-layered pattern detection.

**Reference implementations**: IronClaw

**Where to find reference code**:
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`

---

## Communication Channels

### 1. Telegram Bot

**What it does**: Easiest setup - just one token. Rich media support, inline buttons, file sharing. Great for teams.

**Reference implementations**: OpenClaw, NanoBot, PicoClaw, ZeroClaw, IronClaw, TinyClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- ZeroClaw (`./zeroclaw/`): Rust trait-based, check `src/tools/` directory
- NanoBot (`./nanobot/`): Python, check `nanobot/skills/` and `nanobot/agent/tools/`
- PicoClaw (`./picoclaw/`): Go, check `workspace/skills/` and `pkg/tools/`
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`
- TinyClaw (`./tinyclaw/`): TS/Bash, check `.agents/skills/` directory

---

### 2. Web Dashboard

**What it does**: Chat with your AI through a web browser. See real-time status, memory, job progress. No app install needed.

**Reference implementations**: OpenClaw, IronClaw, Agent Zero

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`
- Agent Zero (`./agent-zero/`): Python, check `python/tools/` and `python/extensions/`

---

## Memory & Knowledge

### 1. Document Knowledge Base

**What it does**: Upload PDFs, spreadsheets, documents. AI can search and analyze them. Your company's knowledge at its fingertips.

**Reference implementations**: Agent Zero, OpenClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- Agent Zero (`./agent-zero/`): Python, check `python/tools/` and `python/extensions/`

---

### 2. Solution Memory

**What it does**: AI automatically saves successful solutions. Next time it faces a similar problem, it recalls what worked before.

**Reference implementations**: Agent Zero

**Where to find reference code**:
- Agent Zero (`./agent-zero/`): Python, check `python/tools/` and `python/extensions/`

---

### 3. Hybrid Vector+Keyword Search

**What it does**: Combines "understanding what you mean" (semantic) with "finding exact words" (keyword). Best of both worlds for recall.

**Reference implementations**: IronClaw, ZeroClaw, Agent Zero

**Where to find reference code**:
- ZeroClaw (`./zeroclaw/`): Rust trait-based, check `src/tools/` directory
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`
- Agent Zero (`./agent-zero/`): Python, check `python/tools/` and `python/extensions/`

---

## Automation & Scheduling

### 1. Cron Scheduling

**What it does**: Run tasks on a schedule: "every Monday 9am, send me a briefing." Works like a reliable alarm clock for your AI.

**Reference implementations**: OpenClaw, NanoClaw, NanoBot, PicoClaw, ZeroClaw, TinyClaw, IronClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- ZeroClaw (`./zeroclaw/`): Rust trait-based, check `src/tools/` directory
- NanoClaw (`./nanoclaw/`): TypeScript 5.2K lines, check `.claude/skills/` and `container/skills/`
- NanoBot (`./nanobot/`): Python, check `nanobot/skills/` and `nanobot/agent/tools/`
- PicoClaw (`./picoclaw/`): Go, check `workspace/skills/` and `pkg/tools/`
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`
- TinyClaw (`./tinyclaw/`): TS/Bash, check `.agents/skills/` directory

---

### 2. Browser Automation

**What it does**: AI controls a web browser: fills forms, clicks buttons, scrapes data, takes screenshots. Automates web-based work.

**Reference implementations**: OpenClaw, NanoClaw, Agent Zero, TinyClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- NanoClaw (`./nanoclaw/`): TypeScript 5.2K lines, check `.claude/skills/` and `container/skills/`
- TinyClaw (`./tinyclaw/`): TS/Bash, check `.agents/skills/` directory
- Agent Zero (`./agent-zero/`): Python, check `python/tools/` and `python/extensions/`

---

### 3. Webhook Triggers

**What it does**: External services (Zapier, n8n, Shopify) can trigger your AI via URL. Connects to any automation ecosystem.

**Reference implementations**: OpenClaw, ZeroClaw, IronClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- ZeroClaw (`./zeroclaw/`): Rust trait-based, check `src/tools/` directory
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`

---

### 4. Background Sub-Agents

**What it does**: Spawn helper AI workers for long tasks. Main agent stays responsive while workers handle heavy lifting in background.

**Reference implementations**: PicoClaw, NanoBot, Agent Zero, TinyClaw

**Where to find reference code**:
- NanoBot (`./nanobot/`): Python, check `nanobot/skills/` and `nanobot/agent/tools/`
- PicoClaw (`./picoclaw/`): Go, check `workspace/skills/` and `pkg/tools/`
- TinyClaw (`./tinyclaw/`): TS/Bash, check `.agents/skills/` directory
- Agent Zero (`./agent-zero/`): Python, check `python/tools/` and `python/extensions/`

---

### 5. Agent Team Collaboration

**What it does**: Multiple specialized agents (@coder, @reviewer, @writer) pass work to each other automatically. Like a small AI company.

**Reference implementations**: TinyClaw, NanoClaw, Agent Zero

**Where to find reference code**:
- NanoClaw (`./nanoclaw/`): TypeScript 5.2K lines, check `.claude/skills/` and `container/skills/`
- TinyClaw (`./tinyclaw/`): TS/Bash, check `.agents/skills/` directory
- Agent Zero (`./agent-zero/`): Python, check `python/tools/` and `python/extensions/`

---

## Integrations & Protocols

### 1. MCP Protocol

**What it does**: Universal standard for connecting AI to external tools. One protocol, thousands of integrations. The "USB" of AI tools.

**Reference implementations**: OpenClaw, NanoBot, IronClaw, Agent Zero

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- NanoBot (`./nanobot/`): Python, check `nanobot/skills/` and `nanobot/agent/tools/`
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`
- Agent Zero (`./agent-zero/`): Python, check `python/tools/` and `python/extensions/`

---

### 2. Skills System

**What it does**: Install new capabilities like apps on a phone. "Install weather skill" or "install GitHub skill." No coding needed.

**Reference implementations**: OpenClaw, PicoClaw, NanoClaw, Agent Zero, TinyClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- NanoClaw (`./nanoclaw/`): TypeScript 5.2K lines, check `.claude/skills/` and `container/skills/`
- PicoClaw (`./picoclaw/`): Go, check `workspace/skills/` and `pkg/tools/`
- TinyClaw (`./tinyclaw/`): TS/Bash, check `.agents/skills/` directory
- Agent Zero (`./agent-zero/`): Python, check `python/tools/` and `python/extensions/`

---

### 3. Multi-Provider Failover

**What it does**: If Claude goes down, automatically switch to GPT. If GPT is slow, try Gemini. Never lose service.

**Reference implementations**: IronClaw, OpenClaw, ZeroClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- ZeroClaw (`./zeroclaw/`): Rust trait-based, check `src/tools/` directory
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`

---

### 4. Local LLM Support

**What it does**: Run AI models on your own computer. Zero API costs. Complete privacy. No internet needed.

**Reference implementations**: OpenClaw, ZeroClaw, PicoClaw, Agent Zero, NanoBot

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- ZeroClaw (`./zeroclaw/`): Rust trait-based, check `src/tools/` directory
- NanoBot (`./nanobot/`): Python, check `nanobot/skills/` and `nanobot/agent/tools/`
- PicoClaw (`./picoclaw/`): Go, check `workspace/skills/` and `pkg/tools/`
- Agent Zero (`./agent-zero/`): Python, check `python/tools/` and `python/extensions/`

---

## Built-in Skills & Ready-Made Tools

### 1. Notion Integration

**What it does**: Create and manage Notion pages, databases, and blocks. AI-powered workspace management.

**Reference implementations**: OpenClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories

---

### 2. Whisper Speech-to-Text

**What it does**: Convert voice recordings to text. Works locally (no API key) or via OpenAI Whisper API.

**Reference implementations**: OpenClaw, NanoClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- NanoClaw (`./nanoclaw/`): TypeScript 5.2K lines, check `.claude/skills/` and `container/skills/`

---

### 3. ElevenLabs Text-to-Speech

**What it does**: Convert text to natural speech. Cloud via ElevenLabs or offline via sherpa-onnx. Your AI talks back.

**Reference implementations**: OpenClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories

---

### 4. Image Generation

**What it does**: Generate images via OpenAI API or Google Gemini. Supports inpainting, masking, and batch generation.

**Reference implementations**: OpenClaw, TinyClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- TinyClaw (`./tinyclaw/`): TS/Bash, check `.agents/skills/` directory

---

### 5. URL/Video/Podcast Summarizer

**What it does**: Summarize web pages, YouTube videos, podcasts, and local files. Get the gist without reading/watching everything.

**Reference implementations**: OpenClaw, NanoBot, PicoClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- NanoBot (`./nanobot/`): Python, check `nanobot/skills/` and `nanobot/agent/tools/`
- PicoClaw (`./picoclaw/`): Go, check `workspace/skills/` and `pkg/tools/`

---

### 6. Weather Skill

**What it does**: Get current weather and forecasts using free services. No API key required.

**Reference implementations**: OpenClaw, NanoBot, PicoClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- NanoBot (`./nanobot/`): Python, check `nanobot/skills/` and `nanobot/agent/tools/`
- PicoClaw (`./picoclaw/`): Go, check `workspace/skills/` and `pkg/tools/`

---

### 7. Google Places Search

**What it does**: Search for businesses, restaurants, and places. Get details, reviews, and ratings.

**Reference implementations**: OpenClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories

---

### 8. Composio 1000+ App Integration

**What it does**: One-click OAuth access to 1000+ apps: Gmail, Notion, GitHub, Slack, and more via Composio.

**Reference implementations**: ZeroClaw

**Where to find reference code**:
- ZeroClaw (`./zeroclaw/`): Rust trait-based, check `src/tools/` directory

---

### 9. Skill Creator Tool

**What it does**: Framework for building and packaging new skills with scripts, references, and assets. Extend your AI's abilities.

**Reference implementations**: OpenClaw, NanoBot, PicoClaw, TinyClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- NanoBot (`./nanobot/`): Python, check `nanobot/skills/` and `nanobot/agent/tools/`
- PicoClaw (`./picoclaw/`): Go, check `workspace/skills/` and `pkg/tools/`
- TinyClaw (`./tinyclaw/`): TS/Bash, check `.agents/skills/` directory

---

## Architecture Patterns

### 1. Gateway WebSocket Hub

**What it does**: Central server that all channels connect to via real-time WebSockets. The "control tower" pattern.

**Reference implementations**: OpenClaw, IronClaw

**Where to find reference code**:
- OpenClaw (`./openclaw/`): TypeScript, check `skills/` and `extensions/` directories
- IronClaw (`./ironclaw/`): Rust + WASM, check `src/tools/builtin/` and `tools-src/`

---

## Implementation Notes for Claude Code

When building this framework, follow these principles:

1. **Start with the reference code** - Each item above lists which repos implement it. Read those implementations first.
2. **Prefer simplicity** - If NanoClaw (5.2K lines) and OpenClaw (large) both implement a feature, start with NanoClaw's approach.
3. **Keep it modular** - Use ZeroClaw/IronClaw's trait-based pattern so components can be swapped later.
4. **Security by default** - Apply sandboxing, command blocklists, and pairing codes from the start.
5. **Full deep-dive reference** - See `FRAMEWORK-DEEP-DIVE.md` for complete architectural analysis of all 9 repos.

---

*Generated from the AI Agent Framework Grocery Store comparison tool.*
