# Personal AI Employee System - Setup Guide

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                          PM2                                     │
│                    (Process Manager)                             │
│                          │                                       │
│                          ▼                                       │
│              ┌───────────────────────┐                          │
│              │   main_watcher.py     │ ◄── System Supervisor     │
│              │      (Watchdog)       │                          │
│              └───────────┬───────────┘                          │
│                          │                                       │
│           ┌──────────────┼──────────────┐                       │
│           ▼                             ▼                        │
│  ┌─────────────────┐          ┌─────────────────┐               │
│  │ gmail_watcher.py│          │  orchestrator.py │               │
│  │    (Sense)      │          │   (Coordinate)   │               │
│  └────────┬────────┘          └────────┬────────┘               │
│           │                            │                         │
│           ▼                            ▼                         │
│  ┌─────────────────────────────────────────────────┐            │
│  │              AI_Employee_Vault/                  │            │
│  │  ┌─────────────┐  ┌────────┐  ┌───────────────┐ │            │
│  │  │Needs_Action │→ │ Plans  │→ │Pending_Approval│ │            │
│  │  └─────────────┘  └────────┘  └───────┬───────┘ │            │
│  │                                       │ HUMAN   │            │
│  │                               ┌───────▼───────┐ │            │
│  │                               │   Approved    │ │            │
│  │                               └───────┬───────┘ │            │
│  │                                       ▼         │            │
│  │                               ┌───────────────┐ │            │
│  │                               │   Completed   │ │            │
│  │                               └───────────────┘ │            │
│  └─────────────────────────────────────────────────┘            │
└─────────────────────────────────────────────────────────────────┘
```

## Component Responsibilities

### 1. main_watcher.py (Supervisor)

**Role:** System watchdog and process manager

| DOES | DOES NOT |
|------|----------|
| ✓ Start child processes | ✗ Connect to Gmail |
| ✓ Monitor process health | ✗ Read/write task files |
| ✓ Restart crashed processes | ✗ Perform reasoning |
| ✓ Log supervisor events | ✗ Execute actions |
| ✓ Handle graceful shutdown | ✗ Make decisions |

### 2. gmail_watcher.py (Sense)

**Role:** Gmail sensor - detects incoming emails

| DOES | DOES NOT |
|------|----------|
| ✓ Connect to Gmail (OAuth) | ✗ Send/reply to emails |
| ✓ Check for new emails | ✗ Create approval requests |
| ✓ Create task files | ✗ Execute actions |
| ✓ Track processed emails | ✗ Perform reasoning |
| ✓ Write neutral summaries | ✗ Make decisions |

### 3. orchestrator.py (Coordinator)

**Role:** Central coordinator managing task flow

| DOES | DOES NOT |
|------|----------|
| ✓ Monitor task folders | ✗ Perform reasoning itself |
| ✓ Trigger Claude Code | ✗ Approve actions |
| ✓ Execute approved actions | ✗ Modify pending tasks |
| ✓ Manage state transitions | ✗ Skip approval step |
| ✓ Log all transitions | ✗ Connect to Gmail |

## Folder Structure

```
AI_Employee_Vault/
├── Needs_Action/      # New tasks from watchers
├── Plans/             # Reasoning plans from Claude
├── Pending_Approval/  # Actions awaiting human approval
├── Approved/          # Human-approved actions
├── Completed/         # Successfully executed actions
├── Failed/            # Failed actions for review
├── Logs/              # All system logs
└── .state/            # Internal state files
```

## Setup Instructions

### Prerequisites

1. **Python 3.8+**
2. **Node.js and npm** (for PM2)
3. **Claude Code CLI** (optional but recommended)
4. **Google Cloud Project** with Gmail API enabled

### Step 1: Install Dependencies

```bash
# Install Python dependencies
pip install -r requirements.txt

# Install PM2 globally
npm install -g pm2
```

### Step 2: Configure Gmail OAuth

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project or select existing
3. Enable the Gmail API
4. Create OAuth 2.0 credentials (Desktop application)
5. Download `credentials.json` to this directory

### Step 3: First-Time Gmail Authentication

Run gmail_watcher.py manually once to complete OAuth:

```bash
python gmail_watcher.py
```

A browser window will open for authorization. After approval, a `token.pickle` file is created.

### Step 4: Start with PM2

```bash
# Start the system
pm2 start ecosystem.config.js

# Configure auto-start on boot
pm2 startup
pm2 save

# View logs
pm2 logs ai-employee-supervisor

# Monitor processes
pm2 monit
```

### Step 5: Verify System is Running

```bash
# Check PM2 status
pm2 status

# Check logs
pm2 logs
```

## PM2 Commands Reference

| Command | Description |
|---------|-------------|
| `pm2 start ecosystem.config.js` | Start the system |
| `pm2 stop ai-employee-supervisor` | Stop the system |
| `pm2 restart ai-employee-supervisor` | Restart the system |
| `pm2 logs` | View live logs |
| `pm2 monit` | Monitor dashboard |
| `pm2 status` | Process status |
| `pm2 startup` | Configure auto-start |
| `pm2 save` | Save current process list |

## Human-in-the-Loop Workflow

1. **Email arrives** → gmail_watcher creates task in `Needs_Action/`
2. **Orchestrator detects task** → Triggers Claude Code
3. **Claude creates plan** → Plan in `Plans/`, approval requests in `Pending_Approval/`
4. **Human reviews** → Moves file from `Pending_Approval/` to `Approved/`
5. **Orchestrator executes** → Runs approved action
6. **Completion** → File moved to `Completed/` or `Failed/`

## Troubleshooting

### Gmail authentication fails
- Delete `token.pickle` and re-run authentication
- Verify `credentials.json` is in the correct location
- Check Google Cloud Console for API enablement

### Process keeps restarting
- Check logs: `pm2 logs ai-employee-supervisor`
- Verify all dependencies are installed
- Check `AI_Employee_Vault/Logs/` for detailed errors

### Claude Code not found
- Install Claude Code CLI
- The system falls back to manual planning mode if Claude CLI is unavailable

## Security Notes

- **OAuth tokens** (`token.pickle`) should not be shared
- **Credentials** (`credentials.json`) should not be committed to git
- **Gmail scope** is read-only - cannot send or modify emails
- **All actions** require human approval before execution
