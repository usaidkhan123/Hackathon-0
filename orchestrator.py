"""
orchestrator.py - System Coordinator / Manager

RESPONSIBILITIES:
- Acts as the central coordinator of the system
- Monitors task folders for state transitions
- Triggers Claude Code for reasoning/planning
- Executes approved actions via Claude Code + MCP
- Manages task lifecycle through folder movements

BOUNDARIES (must NOT do):
- Perform reasoning itself (delegates to Claude Code)
- Approve actions (human-in-the-loop required)
- Modify task files during reasoning phase

WORKFLOW:
  Watcher detects event
  → File saved in /Needs_Action
  → Claude reads it
  → Claude creates Plan.md in /Plans
  → If sensitive → approval file in /Pending_Approval
  → Human approves → moves file to /Approved
  → Claude Code + MCP performs action
  → Logs stored
  → Task moved to /Done
"""

import os
import sys
import time
import json
import shutil
import logging
import subprocess
import argparse
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict, Set
from dataclasses import dataclass
from enum import Enum
import hashlib
from cross_domain import run_cross_domain_analysis
from ceo_briefing import generate_ceo_briefing


def find_claude_cli() -> Optional[str]:
    """Find the Claude CLI executable path."""
    claude_path = shutil.which('claude')
    if claude_path:
        return claude_path

    possible_paths = [
        os.path.expandvars(r'%APPDATA%\npm\claude.cmd'),
        os.path.expandvars(r'%APPDATA%\npm\claude'),
        os.path.expandvars(r'%LOCALAPPDATA%\Programs\claude\claude.exe'),
    ]

    for path in possible_paths:
        if os.path.exists(path):
            return path

    return None


# ─────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────

VAULT_PATH = Path(__file__).parent / "AI_Employee_Vault"
LOG_PATH = VAULT_PATH / "Logs"

# Folder paths for state machine
FOLDERS = {
    'needs_action': VAULT_PATH / "Needs_Action",
    'plans': VAULT_PATH / "Plans",
    'pending_approval': VAULT_PATH / "Pending_Approval",
    'approved': VAULT_PATH / "Approved",
    'done': VAULT_PATH / "Done",
    'failed': VAULT_PATH / "Failed"
}

# LinkedIn folder paths
LINKEDIN_FOLDERS = {
    'approved': VAULT_PATH / "LinkedIn" / "Approved",
    'posted': VAULT_PATH / "LinkedIn" / "Posted",
}

# Twitter folder paths
TWITTER_FOLDERS = {
    'approved': VAULT_PATH / "Twitter" / "Approved",
    'posted': VAULT_PATH / "Twitter" / "Posted",
}

# Facebook folder paths
FACEBOOK_FOLDERS = {
    'approved': VAULT_PATH / "Facebook" / "Approved",
    'posted': VAULT_PATH / "Facebook" / "Posted",
}

# Instagram folder paths
INSTAGRAM_FOLDERS = {
    'approved': VAULT_PATH / "Instagram" / "Approved",
    'posted': VAULT_PATH / "Instagram" / "Posted",
}

# Gmail folder paths
GMAIL_FOLDERS = {
    'inbox': VAULT_PATH / "Gmail" / "Inbox",
    'plans': VAULT_PATH / "Gmail" / "Plans",
    'pending_approval': VAULT_PATH / "Gmail" / "Pending_Approval",
    'approved': VAULT_PATH / "Gmail" / "Approved",
    'sent': VAULT_PATH / "Gmail" / "Sent",
    'failed': VAULT_PATH / "Gmail" / "Failed",
}

CHECK_INTERVAL = 15   # seconds between folder checks
CLAUDE_TIMEOUT = 1200  # seconds timeout for Claude Code (20 minutes for 2FA)


class TaskState(Enum):
    NEW = "new"
    PLANNING = "planning"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    EXECUTING = "executing"
    DONE = "done"
    FAILED = "failed"


@dataclass
class TaskContext:
    task_file: Path
    vault_path: Path
    task_id: str
    task_type: str
    created_at: str


# ─────────────────────────────────────────────────────────────
# Multi-Step Task Tracker (Step 7: Ralph Wiggum Loop)
# ─────────────────────────────────────────────────────────────

class MultiStepTracker:
    """
    Tracks multi-step tasks through their lifecycle.
    Each task can have multiple steps, each requiring separate approval.
    The system loops until all steps are done or max iterations reached.

    State file: AI_Employee_vault/.state/multistep_{task_id}.json
    """

    MAX_STEPS = 10  # Safety limit to prevent infinite loops

    def __init__(self, vault_path: Path):
        self.state_dir = vault_path / ".state"
        self.state_dir.mkdir(parents=True, exist_ok=True)

    def _state_file(self, task_id: str) -> Path:
        return self.state_dir / f"multistep_{task_id}.json"

    def load(self, task_id: str) -> Dict:
        """Load task state from disk."""
        sf = self._state_file(task_id)
        if sf.exists():
            try:
                return json.loads(sf.read_text(encoding='utf-8'))
            except Exception:
                pass
        return {}

    def save(self, task_id: str, state: Dict):
        """Persist task state to disk."""
        sf = self._state_file(task_id)
        sf.write_text(json.dumps(state, indent=2, default=str), encoding='utf-8')

    def init_task(self, task_id: str, steps: List[Dict]) -> Dict:
        """
        Initialize a new multi-step task.
        steps: [{"step": 1, "action": "reply_email", "description": "...", "status": "pending"}, ...]
        """
        state = {
            "task_id": task_id,
            "created": datetime.now().isoformat(),
            "current_step": 1,
            "total_steps": len(steps),
            "status": "in_progress",
            "steps": steps,
            "iteration": 0,
        }
        self.save(task_id, state)
        return state

    def get_current_step(self, task_id: str) -> Optional[Dict]:
        """Get the next pending step, or None if all done."""
        state = self.load(task_id)
        if not state:
            return None
        for step in state.get("steps", []):
            if step.get("status") == "pending":
                return step
        return None

    def complete_step(self, task_id: str, step_num: int, result: str = "success"):
        """Mark a step as completed and advance."""
        state = self.load(task_id)
        if not state:
            return
        for step in state.get("steps", []):
            if step.get("step") == step_num:
                step["status"] = "completed"
                step["completed_at"] = datetime.now().isoformat()
                step["result"] = result
                break
        state["iteration"] = state.get("iteration", 0) + 1
        # Check if all steps done
        pending = [s for s in state["steps"] if s["status"] == "pending"]
        if not pending:
            state["status"] = "completed"
            state["completed_at"] = datetime.now().isoformat()
        else:
            state["current_step"] = pending[0]["step"]
        self.save(task_id, state)

    def fail_step(self, task_id: str, step_num: int, error: str):
        """Mark a step as failed."""
        state = self.load(task_id)
        if not state:
            return
        for step in state.get("steps", []):
            if step.get("step") == step_num:
                step["status"] = "failed"
                step["error"] = error
                break
        state["status"] = "failed"
        self.save(task_id, state)

    def is_complete(self, task_id: str) -> bool:
        state = self.load(task_id)
        return state.get("status") == "completed"

    def is_over_limit(self, task_id: str) -> bool:
        state = self.load(task_id)
        return state.get("iteration", 0) >= self.MAX_STEPS

    def cleanup(self, task_id: str):
        """Remove state file after task is fully done."""
        sf = self._state_file(task_id)
        if sf.exists():
            sf.unlink()


class Orchestrator:
    """
    Central coordinator that manages task flow through the system.

    Coordinates but does NOT reason:
    - Detects new tasks in Needs_Action
    - Delegates reasoning to Claude Code
    - Waits for human approval
    - Delegates execution to Claude Code + MCP
    - Tracks state transitions and logs everything
    """

    def __init__(self):
        self.running = True
        self.processing_tasks: Set[str] = set()
        # Facebook retry tracking: prevent concurrent races and limit retries
        self._fb_fail_count: Dict[str, int] = {}
        self._fb_max_retries = 3
        self._fb_last_attempt_time = 0.0
        self._fb_cooldown = 120  # seconds between attempts (2 minutes)
        # LinkedIn retry tracking
        self._li_fail_count: Dict[str, int] = {}
        self._li_max_retries = 3
        self._li_last_attempt_time = 0.0
        self._li_cooldown = 60  # seconds between attempts
        # Twitter retry tracking
        self._tw_fail_count: Dict[str, int] = {}
        self._tw_max_retries = 3
        self._tw_last_attempt_time = 0.0
        self._tw_cooldown = 60  # seconds between attempts
        # Instagram retry tracking
        self._ig_fail_count: Dict[str, int] = {}
        self._ig_max_retries = 3
        self._ig_last_attempt_time = 0.0
        self._ig_cooldown = 60  # seconds between attempts
        # Multi-step task tracker (Step 7: Ralph Wiggum Loop)
        self.step_tracker = MultiStepTracker(VAULT_PATH)
        # Cross-domain analysis (Step 8): runs at most once per interval
        self._crossdomain_interval = 3600  # seconds (1 hour)
        self._crossdomain_last_run = 0.0
        # CEO weekly briefing (Step 9): runs once per week (Sunday)
        self._ceo_briefing_day = 0  # 0=Monday ... 6=Sunday; set to 0 for Monday
        self._ceo_briefing_last_date: Optional[str] = self._load_last_briefing_date()

        self.setup_logging()
        self.setup_directories()

    def setup_logging(self):
        LOG_PATH.mkdir(parents=True, exist_ok=True)
        log_file = LOG_PATH / f"orchestrator_{datetime.now().strftime('%Y%m%d')}.log"

        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s | %(levelname)s | ORCHESTRATOR | %(message)s',
            handlers=[
                logging.FileHandler(log_file),
                logging.StreamHandler(sys.stdout)
            ]
        )
        self.logger = logging.getLogger(__name__)

    def setup_directories(self):
        for folder in FOLDERS.values():
            folder.mkdir(parents=True, exist_ok=True)
        for folder in LINKEDIN_FOLDERS.values():
            folder.mkdir(parents=True, exist_ok=True)
        for folder in TWITTER_FOLDERS.values():
            folder.mkdir(parents=True, exist_ok=True)
        for folder in FACEBOOK_FOLDERS.values():
            folder.mkdir(parents=True, exist_ok=True)
        for folder in INSTAGRAM_FOLDERS.values():
            folder.mkdir(parents=True, exist_ok=True)
        for folder in GMAIL_FOLDERS.values():
            folder.mkdir(parents=True, exist_ok=True)

    def get_task_id(self, filepath: Path) -> str:
        return hashlib.md5(str(filepath).encode()).hexdigest()[:12]

    def scan_folder(self, folder_key: str) -> List[Path]:
        folder = FOLDERS.get(folder_key)
        if not folder or not folder.exists():
            return []
        return sorted(folder.glob("*.md"), key=lambda p: p.stat().st_mtime)

    def parse_task_metadata(self, filepath: Path) -> Dict:
        try:
            content = filepath.read_text(encoding='utf-8')
            if content.startswith('---'):
                parts = content.split('---', 2)
                if len(parts) >= 3:
                    import yaml
                    return yaml.safe_load(parts[1]) or {}
        except Exception as e:
            self.logger.warning(f"Could not parse metadata from {filepath}: {e}")
        return {}

    # ─────────────────────────────────────────────────────────────
    # STEP 1: NEEDS_ACTION → Claude reads → Creates Plan + Approval
    # ─────────────────────────────────────────────────────────────

    def process_needs_action(self):
        """
        Monitors /Needs_Action for new task files.
        When found: invokes Claude Code to read, reason, and create plan.
        """
        tasks = self.scan_folder('needs_action')

        for task_file in tasks:
            task_id = self.get_task_id(task_file)

            if task_id in self.processing_tasks:
                continue

            self.processing_tasks.add(task_id)
            self.logger.info(f"[STEP 1] New task detected: {task_file.name}")

            try:
                metadata = self.parse_task_metadata(task_file)
                context = TaskContext(
                    task_file=task_file,
                    vault_path=VAULT_PATH,
                    task_id=task_id,
                    task_type=metadata.get('type', 'unknown'),
                    created_at=metadata.get('created', datetime.now().isoformat())
                )

                success = self.trigger_claude_reasoning(context)

                if success:
                    self.logger.info(f"[STEP 1] Planning completed for: {task_file.name}")
                else:
                    self.logger.warning(f"[STEP 1] Planning failed for: {task_file.name}")
                    self.move_task(task_file, 'failed')

            except Exception as e:
                self.logger.error(f"[STEP 1] Error: {e}")

            finally:
                self.processing_tasks.discard(task_id)

    def trigger_claude_reasoning(self, context: TaskContext) -> bool:
        """
        Invokes Claude Code CLI to:
        1. Read the task file
        2. Create a Plan.md in /Plans
        3. Create an approval file in /Pending_Approval (if action needed)
        4. Move original task to /Plans

        Uses --dangerously-skip-permissions so Claude can write files headlessly.
        Falls back to direct file creation if Claude fails.
        """
        try:
            task_content = context.task_file.read_text(encoding='utf-8')[:3000]
        except:
            task_content = "Could not read task file"

        # Write prompt to temp file (avoids shell escaping issues)
        prompt_file = VAULT_PATH / ".state" / f"prompt_{context.task_id}.txt"
        prompt_file.parent.mkdir(parents=True, exist_ok=True)

        plan_path = FOLDERS['plans'] / f"PLAN_{context.task_id}.md"
        approval_path = FOLDERS['pending_approval'] / f"APPROVE_{context.task_id}_reply.md"

        prompt = f"""You are a reasoning agent for the Personal AI Employee system.

You MUST create files. Do not just analyze or describe - actually WRITE the files using the Write tool.

TASK FILE: {context.task_file.name}
TASK ID: {context.task_id}
TASK TYPE: {context.task_type}

--- TASK CONTENT START ---
{task_content}
--- TASK CONTENT END ---

YOUR INSTRUCTIONS:

1. WRITE a plan file at this EXACT path:
   {plan_path}

   The plan file must contain:
   - YAML frontmatter with task_id, source_file, status, created
   - Summary of what the email/task is about
   - Analysis of what action is needed
   - Step-by-step plan to handle it
   - Risk assessment
   - If this task requires MULTIPLE steps (e.g. reply to email AND post to social media AND create invoice),
     include a `steps` list in the YAML frontmatter:
     steps:
       - step: 1
         action: email_reply
         description: "Reply to sender"
         status: pending
       - step: 2
         action: linkedin_post
         description: "Post update on LinkedIn"
         status: pending

2. WRITE an approval request file at this EXACT path:
   {approval_path}

   The approval file must contain:
   - YAML frontmatter with: task_id, action_type, source_file, status: pending_approval, created
   - If multi-step, add: multistep: true, current_step: 1, total_steps: N
   - What action will be performed (for step 1 if multi-step)
   - Who it affects (sender, recipient)
   - Draft response if it's an email reply
   - Instructions: move to Approved/ folder to approve

YOU MUST USE THE WRITE TOOL TO CREATE BOTH FILES. This is mandatory.
"""
        prompt_file.write_text(prompt, encoding='utf-8')

        try:
            self.logger.info(f"[STEP 2] Invoking Claude Code for reasoning on: {context.task_id}")

            claude_path = find_claude_cli()
            if not claude_path:
                self.logger.warning("[STEP 2] Claude CLI not found. Falling back.")
                return self.fallback_planning(context)

            prompt_content = prompt_file.read_text(encoding='utf-8')
            self.logger.info(f"[STEP 2] Claude CLI path: {claude_path}")

            # Use --dangerously-skip-permissions to allow file writes in headless mode
            # shell=True required on Windows for .cmd scripts
            # input= pipes prompt via stdin to avoid cmd line length limits
            env = os.environ.copy()
            env['PYTHONIOENCODING'] = 'utf-8'

            result = subprocess.run(
                f'"{claude_path}" --dangerously-skip-permissions',
                input=prompt_content,
                capture_output=True,
                text=True,
                timeout=CLAUDE_TIMEOUT,
                cwd=str(VAULT_PATH),
                shell=True,
                env=env,
                encoding='utf-8',
                errors='replace'
            )

            self.logger.info(f"[STEP 2] Claude returned exit code: {result.returncode}")

            # Verify Claude created the files
            if result.returncode == 0 and approval_path.exists():
                self.logger.info(f"[STEP 2] Claude created Plan + Approval files successfully")
                self.logger.info(f"[STEP 2] Plan: {plan_path.name}")
                self.logger.info(f"[STEP 2] Approval: {approval_path.name}")
                # Check if plan contains multi-step definitions
                if plan_path.exists():
                    self._init_multistep_from_plan(context.task_id, plan_path)
                # Copy to Gmail folders if email task
                if context.task_type == 'email':
                    self._copy_to_gmail_folder(plan_path, 'plans')
                    self._copy_to_gmail_folder(approval_path, 'pending_approval')
                self.move_task(context.task_file, 'plans')
                return True
            else:
                self.logger.warning(f"[STEP 2] Claude did not create expected files. Falling back.")
                if result.stdout:
                    self.logger.info(f"Claude stdout: {result.stdout[:500]}")
                if result.stderr:
                    self.logger.info(f"Claude stderr: {result.stderr[:500]}")
                return self.fallback_planning(context)

        except subprocess.TimeoutExpired:
            self.logger.error("[STEP 2] Claude Code timed out. Falling back.")
            return self.fallback_planning(context)
        except Exception as e:
            self.logger.error(f"[STEP 2] Error invoking Claude: {e}")
            return self.fallback_planning(context)
        finally:
            try:
                prompt_file.unlink()
            except:
                pass

    def fallback_planning(self, context: TaskContext) -> bool:
        """
        Fallback: creates plan + approval files directly when Claude fails.
        Ensures the workflow never gets stuck.
        """
        self.logger.info("[STEP 2 FALLBACK] Creating plan and approval files directly")

        try:
            task_content = context.task_file.read_text(encoding='utf-8')
        except:
            task_content = "Could not read task file"

        # Extract email details
        sender = "Unknown"
        subject = "Unknown"
        for line in task_content.split('\n'):
            if '| From |' in line:
                sender = line.split('|')[2].strip()
            if '| Subject |' in line:
                subject = line.split('|')[2].strip()

        # Create Plan file
        plan_content = f'''---
task_id: {context.task_id}
source_file: {context.task_file.name}
status: planned
created: {datetime.now().isoformat()}
---

# Plan: {context.task_id}

## Summary
Email from **{sender}** with subject: **{subject}**

## Analysis
This email requires review and potential response.

## Steps
1. Review email content and determine intent
2. If response needed → approval file created in Pending_Approval
3. Human reviews and approves/rejects
4. If approved → system executes via MCP

## Risk Assessment
- Sending email reply is irreversible
- Requires human approval before any action

## Related Files
- Approval: APPROVE_{context.task_id}_reply.md
'''
        plan_file = FOLDERS['plans'] / f"PLAN_{context.task_id}.md"
        plan_file.write_text(plan_content, encoding='utf-8')
        self.logger.info(f"[STEP 2 FALLBACK] Created plan: {plan_file.name}")

        # Create Approval file
        if context.task_type == 'email':
            approval_content = f'''---
task_id: {context.task_id}
action_type: email_reply
source_file: {context.task_file.name}
status: pending_approval
created: {datetime.now().isoformat()}
---

# Approval Request: Reply to Email

## Action Summary
| Field | Value |
|-------|-------|
| Type | Email Reply |
| To | {sender} |
| Subject | Re: {subject} |
| Risk | Irreversible (cannot unsend) |

## Original Email
**From:** {sender}
**Subject:** {subject}

## Draft Response
*Edit this before approving:*

```
Hi,

Thank you for your email regarding "{subject}".

[Your response here]

Best regards
```

## How to Approve
1. **Edit** the draft response above
2. **Move** this file to the `Approved/` folder
3. System will execute the action automatically

To reject: delete this file or move to `Done/`
'''
            approval_file = FOLDERS['pending_approval'] / f"APPROVE_{context.task_id}_reply.md"
            approval_file.write_text(approval_content, encoding='utf-8')
            self.logger.info(f"[STEP 2 FALLBACK] Created approval: {approval_file.name}")

        # Check if the plan file has multi-step definitions and initialize tracker
        self._init_multistep_from_plan(context.task_id, plan_file)

        # Copy to Gmail folders if email task
        if context.task_type == 'email':
            self._copy_to_gmail_folder(plan_file, 'plans')
            if approval_file.exists():
                self._copy_to_gmail_folder(approval_file, 'pending_approval')

        self.move_task(context.task_file, 'plans')
        return True

    def _init_multistep_from_plan(self, task_id: str, plan_file: Path):
        """
        If a plan file contains a `steps` list in its YAML frontmatter,
        initialize the MultiStepTracker for this task.
        """
        try:
            metadata = self.parse_task_metadata(plan_file)
            steps = metadata.get("steps", [])
            if steps and len(steps) > 1:
                # Ensure each step has required fields
                normalized = []
                for s in steps:
                    normalized.append({
                        "step": s.get("step", len(normalized) + 1),
                        "action": s.get("action", "unknown"),
                        "description": s.get("description", ""),
                        "status": "pending",
                    })
                self.step_tracker.init_task(task_id, normalized)
                self.logger.info(f"[MULTISTEP] Initialized {len(normalized)}-step task: {task_id}")
                self._audit_log("MULTISTEP_INIT", f"task={task_id} steps={len(normalized)}")
        except Exception as e:
            self.logger.warning(f"[MULTISTEP] Could not parse steps from plan: {e}")

    # ─────────────────────────────────────────────────────────────
    # STEP 3: APPROVED → Claude Code + MCP executes action
    # ─────────────────────────────────────────────────────────────

    def process_approved(self):
        """
        Monitors /Approved folder.
        When human moves a file here → triggers Claude Code + MCP to execute.
        Supports multi-step tasks: after completing one step, generates the next
        approval file automatically (Ralph Wiggum Loop).
        """
        approved_tasks = self.scan_folder('approved')

        for approval_file in approved_tasks:
            task_id = self.get_task_id(approval_file)

            if task_id in self.processing_tasks:
                continue

            self.processing_tasks.add(task_id)
            self.logger.info(f"[STEP 3] Approved action detected: {approval_file.name}")

            try:
                metadata = self.parse_task_metadata(approval_file)
                is_multistep = metadata.get('multistep', False)
                current_step = metadata.get('current_step', 1)
                total_steps = metadata.get('total_steps', 1)
                orig_task_id = metadata.get('task_id', task_id)

                success = self.execute_approved_action(approval_file)

                if success:
                    if is_multistep and current_step < total_steps:
                        # Multi-step: mark current step done, create next approval
                        self.step_tracker.complete_step(orig_task_id, current_step)
                        self.logger.info(f"[MULTISTEP] Step {current_step}/{total_steps} completed for {orig_task_id}")
                        self._audit_log("MULTISTEP_STEP_DONE", f"task={orig_task_id} step={current_step}/{total_steps}")

                        # Move current approval to Done
                        self.move_task(approval_file, 'done')

                        # Generate next step's approval file
                        next_step = current_step + 1
                        self._generate_next_step_approval(orig_task_id, next_step, total_steps, metadata)
                        self.logger.info(f"[MULTISTEP] Next step {next_step}/{total_steps} approval created → waiting for human")
                    else:
                        # Single-step or final step of multi-step
                        if is_multistep:
                            self.step_tracker.complete_step(orig_task_id, current_step)
                            self.step_tracker.cleanup(orig_task_id)
                            self.logger.info(f"[MULTISTEP] All {total_steps} steps completed for {orig_task_id}")
                            self._audit_log("MULTISTEP_COMPLETE", f"task={orig_task_id} total_steps={total_steps}")

                        # Copy to Gmail/Sent if email action
                        action_type_str = metadata.get('action_type', '')
                        if 'email' in action_type_str:
                            self._copy_to_gmail_folder(approval_file, 'sent')

                        self.move_task(approval_file, 'done')
                        self.logger.info(f"[STEP 4] Task completed → moved to /Done: {approval_file.name}")
                else:
                    if is_multistep:
                        self.step_tracker.fail_step(orig_task_id, current_step, "execution_failed")
                        self._audit_log("MULTISTEP_STEP_FAILED", f"task={orig_task_id} step={current_step}/{total_steps}")

                    # Copy to Gmail/Failed if email action
                    action_type_str = metadata.get('action_type', '')
                    if 'email' in action_type_str:
                        self._copy_to_gmail_folder(approval_file, 'failed')

                    self.move_task(approval_file, 'failed')
                    self.logger.error(f"[STEP 4] Task failed → moved to /Failed: {approval_file.name}")

            except Exception as e:
                self.logger.error(f"[STEP 3] Error: {e}")
                self.move_task(approval_file, 'failed')

            finally:
                self.processing_tasks.discard(task_id)

    def execute_approved_action(self, approval_file: Path) -> bool:
        """
        Invokes Claude Code + MCP to execute the approved action.
        Claude reads the approval file and uses MCP tools to perform the action.
        """
        try:
            content = approval_file.read_text(encoding='utf-8')
            metadata = self.parse_task_metadata(approval_file)
            action_type = metadata.get('action_type', 'unknown')

            self.logger.info(f"[STEP 3] Executing action: {action_type}")
            self.log_action_execution(approval_file, metadata)

            prompt = f"""You are executing an APPROVED action for the Personal AI Employee system.

The human has approved this action by moving the file to the Approved folder.

ACTION TYPE: {action_type}
TASK ID: {metadata.get('task_id', 'unknown')}

APPROVAL FILE CONTENT:
{content[:3000]}

Execute the action described in the approval file using the Gmail MCP tools:
- Use the `send_email` tool (params: to, subject, body) to send a new email.
- Use the `reply_to_email` tool (params: to, subject, body, thread_id) to reply in an existing thread.

Extract the recipient, subject, body, and thread_id from the approval file content above.

After execution, report what you did.

IMPORTANT: Only execute what is specified. Do not take extra actions.
"""

            claude_path = find_claude_cli()
            if not claude_path:
                self.logger.warning("[STEP 3] Claude CLI not found. Cannot execute action.")
                return False

            self.logger.info(f"[STEP 3] Claude CLI path: {claude_path}")

            # shell=True required on Windows for .cmd scripts
            # input= pipes prompt via stdin to avoid cmd line length limits
            env = os.environ.copy()
            env['PYTHONIOENCODING'] = 'utf-8'

            result = subprocess.run(
                f'"{claude_path}" --dangerously-skip-permissions',
                input=prompt,
                capture_output=True,
                text=True,
                timeout=CLAUDE_TIMEOUT,
                cwd=str(VAULT_PATH),
                shell=True,
                env=env,
                encoding='utf-8',
                errors='replace'
            )

            if result.returncode == 0:
                self.logger.info(f"[STEP 3] Action executed successfully via Claude + MCP")
                self.logger.info(f"Claude output: {result.stdout[:300]}")
                return True
            else:
                self.logger.error(f"[STEP 3] Action failed: {result.stderr[:300]}")
                return False

        except subprocess.TimeoutExpired:
            self.logger.error("[STEP 3] Action execution timed out")
            return False
        except Exception as e:
            self.logger.error(f"[STEP 3] Execution error: {e}")
            return False

    def _generate_next_step_approval(self, task_id: str, next_step: int, total_steps: int, prev_metadata: Dict):
        """
        After completing one step of a multi-step task, generate the next
        approval file by invoking Claude to plan the next step.
        Falls back to a template if Claude fails.
        """
        # Load multi-step state to get the step definitions
        state = self.step_tracker.load(task_id)
        steps = state.get("steps", [])
        next_step_info = None
        for s in steps:
            if s.get("step") == next_step:
                next_step_info = s
                break

        if not next_step_info:
            self.logger.warning(f"[MULTISTEP] No step definition found for step {next_step}")
            # Fall back to generic next step
            next_step_info = {
                "step": next_step,
                "action": "unknown",
                "description": f"Step {next_step} of {total_steps}",
                "status": "pending"
            }

        action_type = next_step_info.get("action", "unknown")
        description = next_step_info.get("description", "")

        # Build summary of completed steps
        completed_summary = ""
        for s in steps:
            if s.get("status") == "completed":
                completed_summary += f"  - Step {s['step']}: {s.get('action', '?')} - DONE ({s.get('result', '')})\n"

        approval_content = f'''---
task_id: {task_id}
action_type: {action_type}
multistep: true
current_step: {next_step}
total_steps: {total_steps}
source_file: {prev_metadata.get('source_file', 'unknown')}
status: pending_approval
created: {datetime.now().isoformat()}
---

# Approval Request: Step {next_step} of {total_steps}

## Multi-Step Task Progress
{completed_summary}  - **Step {next_step}: {action_type} - AWAITING APPROVAL**
{"".join(f"  - Step {s['step']}: {s.get('action', '?')} - pending" + chr(10) for s in steps if s.get('step', 0) > next_step)}

## Current Step Action
| Field | Value |
|-------|-------|
| Step | {next_step} of {total_steps} |
| Action Type | {action_type} |
| Description | {description} |

## Details
{description}

## How to Approve
1. **Review** the action above
2. **Edit** any details if needed
3. **Move** this file to the `Approved/` folder
4. System will execute this step automatically

To reject: delete this file or move to `Done/`
'''

        approval_file = FOLDERS['pending_approval'] / f"APPROVE_{task_id}_step{next_step}.md"
        approval_file.write_text(approval_content, encoding='utf-8')
        self.logger.info(f"[MULTISTEP] Created approval for step {next_step}: {approval_file.name}")

    def process_multistep_pending(self):
        """
        Check for any in-progress multi-step tasks that may have stalled.
        If a task is in_progress but has no pending approval file, re-generate one.
        Also enforces the MAX_STEPS safety limit.
        """
        state_dir = VAULT_PATH / ".state"
        if not state_dir.exists():
            return

        for state_file in state_dir.glob("multistep_*.json"):
            try:
                state = json.loads(state_file.read_text(encoding='utf-8'))
                task_id = state.get("task_id", "")
                status = state.get("status", "")

                if status != "in_progress":
                    continue

                # Safety: check iteration limit
                if self.step_tracker.is_over_limit(task_id):
                    self.logger.error(f"[MULTISTEP] Task {task_id} exceeded {MultiStepTracker.MAX_STEPS} iterations - marking failed")
                    state["status"] = "failed"
                    state["error"] = "exceeded_max_iterations"
                    self.step_tracker.save(task_id, state)
                    self._audit_log("MULTISTEP_LIMIT", f"task={task_id} iterations={state.get('iteration', 0)}")
                    continue

                # Check if there's already a pending approval for this task
                has_pending = False
                for f in FOLDERS['pending_approval'].glob(f"APPROVE_{task_id}*.md"):
                    has_pending = True
                    break
                for f in FOLDERS['approved'].glob(f"APPROVE_{task_id}*.md"):
                    has_pending = True
                    break

                if not has_pending:
                    # No approval file exists - re-generate for current step
                    current = self.step_tracker.get_current_step(task_id)
                    if current:
                        self.logger.info(f"[MULTISTEP] Re-generating approval for stalled task {task_id} step {current['step']}")
                        self._generate_next_step_approval(
                            task_id, current["step"], state.get("total_steps", 1),
                            {"source_file": "recovered"}
                        )

            except Exception as e:
                self.logger.warning(f"[MULTISTEP] Error checking state file {state_file.name}: {e}")

    def _audit_log(self, action: str, details: str):
        """Write to unified audit log shared across all components."""
        audit_file = LOG_PATH / "audit.log"
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        with open(audit_file, 'a', encoding='utf-8') as f:
            f.write(f"[{timestamp}] ORCHESTRATOR | {action} | {details}\n")

    def log_action_execution(self, approval_file: Path, metadata: Dict):
        self._audit_log("EXECUTE_ACTION", f"file={approval_file.name} type={metadata.get('action_type', 'unknown')}")

    # ─────────────────────────────────────────────────────────────
    # Error Recovery: Failure Notification
    # ─────────────────────────────────────────────────────────────

    def _notify_failure(self, platform: str, post_file: Path):
        """
        Called when max retries are reached for a post.
        - Moves file to Failed folder
        - Updates Dashboard with failure notice
        - Logs to audit
        Only runs once per file (checks if already moved).
        """
        failed_dir = VAULT_PATH / platform / "Failed"
        failed_dir.mkdir(parents=True, exist_ok=True)
        failed_path = failed_dir / post_file.name

        # Only process once
        if failed_path.exists():
            return

        if post_file.exists():
            shutil.move(str(post_file), str(failed_path))
            self.logger.error(f"[{platform.upper()}] Max retries reached. Moved to Failed: {post_file.name}")

        self._audit_log(f"{platform.upper()}_MAX_RETRIES", f"file={post_file.name} moved_to=Failed")

        # Update Dashboard with failure notice
        dashboard = VAULT_PATH / "Dashboard.md"
        try:
            content = dashboard.read_text(encoding='utf-8') if dashboard.exists() else ""
            date_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            failure_entry = f"- [{date_str}] FAILED: {platform} post {post_file.name} (max retries reached)\n"

            if "## Failed Actions" in content:
                content = content.replace(
                    "## Failed Actions\n",
                    f"## Failed Actions\n{failure_entry}"
                )
            else:
                content += f"\n## Failed Actions\n{failure_entry}"

            dashboard.write_text(content, encoding='utf-8')
        except Exception as e:
            self.logger.warning(f"Could not update dashboard with failure: {e}")

    # ─────────────────────────────────────────────────────────────
    # LINKEDIN: Watch /LinkedIn/Approved → Post via MCP → Move to /Posted
    # ─────────────────────────────────────────────────────────────

    def process_linkedin_approved(self):
        """
        Monitors /LinkedIn/Approved for files.
        Uses cooldown and retry limits to prevent spam on failures.
        """
        linkedin_approved = LINKEDIN_FOLDERS['approved']
        if not linkedin_approved.exists():
            return

        # Cooldown: don't attempt if we recently tried
        if time.time() - self._li_last_attempt_time < self._li_cooldown:
            return

        for post_file in sorted(linkedin_approved.glob("*.md"), key=lambda p: p.stat().st_mtime):
            task_id = self.get_task_id(post_file)

            if task_id in self.processing_tasks:
                continue

            # Check retry limit
            fail_count = self._li_fail_count.get(task_id, 0)
            if fail_count >= self._li_max_retries:
                self._notify_failure("LinkedIn", post_file)
                continue

            self.processing_tasks.add(task_id)
            self._li_last_attempt_time = time.time()
            self.logger.info(f"[LINKEDIN] Approved post detected: {post_file.name} (attempt {fail_count + 1}/{self._li_max_retries})")

            try:
                success = self.execute_linkedin_post(post_file)

                if success:
                    self.logger.info(f"[LINKEDIN] Posted successfully: {post_file.name}")
                    self._audit_log("LINKEDIN_POSTED", f"file={post_file.name}")
                    self.update_dashboard_linkedin(post_file.name)
                    self._li_fail_count.pop(task_id, None)
                else:
                    self._li_fail_count[task_id] = fail_count + 1
                    self.logger.error(f"[LINKEDIN] Posting failed: {post_file.name} (failures: {self._li_fail_count[task_id]})")
                    self._audit_log("LINKEDIN_FAILED", f"file={post_file.name} attempt={self._li_fail_count[task_id]}/{self._li_max_retries}")

            except Exception as e:
                self._li_fail_count[task_id] = fail_count + 1
                self.logger.error(f"[LINKEDIN] Error: {e}")
                self._audit_log("LINKEDIN_ERROR", f"file={post_file.name} error={e}")

            finally:
                self.processing_tasks.discard(task_id)

    def execute_linkedin_post(self, post_file: Path) -> bool:
        """
        Invokes Claude Code + LinkedIn MCP to post an approved LinkedIn post.
        """
        try:
            file_path_str = str(post_file.resolve())

            prompt = f"""You are executing an APPROVED LinkedIn post for the Personal AI Employee system.

The human has approved this LinkedIn post by moving the file to the LinkedIn/Approved folder.

Use the `post_to_linkedin` tool to publish this post.

Pass this EXACT file path to the tool:
{file_path_str}

After execution, report whether it succeeded or failed.

IMPORTANT: Only post. Do not take any extra actions.
"""

            claude_path = find_claude_cli()
            if not claude_path:
                self.logger.warning("[LINKEDIN] Claude CLI not found.")
                return False

            env = os.environ.copy()
            env['PYTHONIOENCODING'] = 'utf-8'

            result = subprocess.run(
                f'"{claude_path}" --dangerously-skip-permissions',
                input=prompt,
                capture_output=True,
                text=True,
                timeout=CLAUDE_TIMEOUT,
                cwd=str(VAULT_PATH),
                shell=True,
                env=env,
                encoding='utf-8',
                errors='replace'
            )

            if result.returncode == 0 and "SUCCESS" in (result.stdout or ""):
                self.logger.info(f"[LINKEDIN] Post published via Claude + MCP")
                return True
            else:
                self.logger.error(f"[LINKEDIN] Post failed: {result.stderr[:300] if result.stderr else 'no stderr'}")
                self.logger.info(f"[LINKEDIN] stdout: {result.stdout[:300] if result.stdout else 'no stdout'}")
                # Check if the MCP tool already moved the file to Posted
                if not post_file.exists():
                    self.logger.info(f"[LINKEDIN] File was moved by MCP tool (post likely succeeded)")
                    return True
                return False

        except subprocess.TimeoutExpired:
            self.logger.error("[LINKEDIN] Post execution timed out")
            return False
        except Exception as e:
            self.logger.error(f"[LINKEDIN] Execution error: {e}")
            return False

    def update_dashboard_linkedin(self, filename: str):
        """Update Dashboard.md with LinkedIn post activity."""
        dashboard = VAULT_PATH / "Dashboard.md"
        try:
            if dashboard.exists():
                content = dashboard.read_text(encoding='utf-8')
                date_str = datetime.now().strftime('%Y-%m-%d')
                new_entry = f"- [{date_str}] Posted: {filename}\n"

                if "## LinkedIn Activity" in content:
                    content = content.replace(
                        "## LinkedIn Activity\n",
                        f"## LinkedIn Activity\n{new_entry}"
                    )
                else:
                    content += f"\n## LinkedIn Activity\n{new_entry}"

                dashboard.write_text(content, encoding='utf-8')
                self.logger.info(f"[LINKEDIN] Dashboard updated with post: {filename}")
        except Exception as e:
            self.logger.warning(f"[LINKEDIN] Could not update dashboard: {e}")

    # ─────────────────────────────────────────────────────────────
    # TWITTER: Watch /Twitter/Approved → Post via MCP → Move to /Posted
    # ─────────────────────────────────────────────────────────────

    def process_twitter_approved(self):
        """
        Monitors /Twitter/Approved for files.
        Uses cooldown and retry limits to prevent spam on failures.
        """
        twitter_approved = TWITTER_FOLDERS['approved']
        if not twitter_approved.exists():
            return

        # Cooldown: don't attempt if we recently tried
        if time.time() - self._tw_last_attempt_time < self._tw_cooldown:
            return

        for post_file in sorted(twitter_approved.glob("*.md"), key=lambda p: p.stat().st_mtime):
            task_id = self.get_task_id(post_file)

            if task_id in self.processing_tasks:
                continue

            # Check retry limit
            fail_count = self._tw_fail_count.get(task_id, 0)
            if fail_count >= self._tw_max_retries:
                self._notify_failure("Twitter", post_file)
                continue

            self.processing_tasks.add(task_id)
            self._tw_last_attempt_time = time.time()
            self.logger.info(f"[TWITTER] Approved tweet detected: {post_file.name} (attempt {fail_count + 1}/{self._tw_max_retries})")

            try:
                success = self.execute_twitter_post(post_file)

                if success:
                    self.logger.info(f"[TWITTER] Posted successfully: {post_file.name}")
                    self._audit_log("TWITTER_POSTED", f"file={post_file.name}")
                    self.update_dashboard_twitter(post_file.name)
                    self._tw_fail_count.pop(task_id, None)
                else:
                    self._tw_fail_count[task_id] = fail_count + 1
                    self.logger.error(f"[TWITTER] Posting failed: {post_file.name} (failures: {self._tw_fail_count[task_id]})")
                    self._audit_log("TWITTER_FAILED", f"file={post_file.name} attempt={self._tw_fail_count[task_id]}/{self._tw_max_retries}")

            except Exception as e:
                self._tw_fail_count[task_id] = fail_count + 1
                self.logger.error(f"[TWITTER] Error: {e}")
                self._audit_log("TWITTER_ERROR", f"file={post_file.name} error={e}")

            finally:
                self.processing_tasks.discard(task_id)

    def execute_twitter_post(self, post_file: Path) -> bool:
        """
        Calls Twitter MCP directly via Python subprocess to avoid browser profile conflicts.
        """
        try:
            file_path_str = str(post_file.resolve())

            # Call the MCP server's post_to_twitter function directly using venv Python
            venv_python = Path(__file__).parent / "venv" / "Scripts" / "python.exe"
            if not venv_python.exists():
                venv_python = sys.executable  # Fallback to current Python

            self.logger.info(f"[TWITTER] Calling Twitter MCP directly: {file_path_str}")

            result = subprocess.run(
                [
                    str(venv_python),
                    "-c",
                    f"import asyncio; from social_mcp_server import post_to_twitter; print(asyncio.run(post_to_twitter(r'{file_path_str}')))"
                ],
                capture_output=True,
                text=True,
                timeout=CLAUDE_TIMEOUT,
                cwd=str(Path(__file__).parent),
                encoding='utf-8',
                errors='replace'
            )

            output = result.stdout if result.stdout else ""
            self.logger.info(f"[TWITTER] MCP output: {output[:500]}")

            if result.returncode == 0 and "SUCCESS" in output:
                self.logger.info(f"[TWITTER] Tweet published successfully")
                return True
            else:
                self.logger.error(f"[TWITTER] Tweet failed: {output[:300]}")
                if result.stderr:
                    self.logger.error(f"[TWITTER] stderr: {result.stderr[:300]}")
                # Check if file was moved despite error message
                if not post_file.exists():
                    self.logger.info(f"[TWITTER] File was moved (tweet likely succeeded)")
                    return True
                return False

        except subprocess.TimeoutExpired:
            self.logger.error("[TWITTER] Tweet execution timed out")
            return False
        except Exception as e:
            self.logger.error(f"[TWITTER] Execution error: {e}")
            return False

    def update_dashboard_twitter(self, filename: str):
        """Update Dashboard.md with Twitter post activity."""
        dashboard = VAULT_PATH / "Dashboard.md"
        try:
            if dashboard.exists():
                content = dashboard.read_text(encoding='utf-8')
                date_str = datetime.now().strftime('%Y-%m-%d')
                new_entry = f"- [{date_str}] Tweeted: {filename}\n"

                if "## Twitter Activity" in content:
                    content = content.replace(
                        "## Twitter Activity\n",
                        f"## Twitter Activity\n{new_entry}"
                    )
                else:
                    content += f"\n## Twitter Activity\n{new_entry}"

                dashboard.write_text(content, encoding='utf-8')
                self.logger.info(f"[TWITTER] Dashboard updated with tweet: {filename}")
        except Exception as e:
            self.logger.warning(f"[TWITTER] Could not update dashboard: {e}")

    def process_facebook_approved(self):
        """
        Monitors /Facebook/Approved for files.
        When found: invokes Facebook MCP to post.
        Uses cooldown and retry limits to prevent concurrent browser races.
        """
        facebook_approved = FACEBOOK_FOLDERS['approved']
        if not facebook_approved.exists():
            return

        # Cooldown: don't attempt if we recently tried (prevents concurrent races)
        if time.time() - self._fb_last_attempt_time < self._fb_cooldown:
            return

        for post_file in sorted(facebook_approved.glob("*.md"), key=lambda p: p.stat().st_mtime):
            task_id = self.get_task_id(post_file)

            if task_id in self.processing_tasks:
                continue

            # Check retry limit
            fail_count = self._fb_fail_count.get(task_id, 0)
            if fail_count >= self._fb_max_retries:
                self._notify_failure("Facebook", post_file)
                continue

            self.processing_tasks.add(task_id)
            self._fb_last_attempt_time = time.time()
            self.logger.info(f"[FACEBOOK] Approved post detected: {post_file.name} (attempt {fail_count + 1}/{self._fb_max_retries})")

            try:
                success = self.execute_facebook_post(post_file)

                if success:
                    self.logger.info(f"[FACEBOOK] Posted successfully: {post_file.name}")
                    self._audit_log("FACEBOOK_POSTED", f"file={post_file.name}")
                    self.update_dashboard_facebook(post_file.name)
                    self._fb_fail_count.pop(task_id, None)
                else:
                    self._fb_fail_count[task_id] = fail_count + 1
                    self.logger.error(f"[FACEBOOK] Posting failed: {post_file.name} (failures: {self._fb_fail_count[task_id]})")
                    self._audit_log("FACEBOOK_FAILED", f"file={post_file.name} attempt={self._fb_fail_count[task_id]}/{self._fb_max_retries}")

            except Exception as e:
                self._fb_fail_count[task_id] = fail_count + 1
                self.logger.error(f"[FACEBOOK] Error: {e}")
                self._audit_log("FACEBOOK_ERROR", f"file={post_file.name} error={e}")

            finally:
                self.processing_tasks.discard(task_id)

    def execute_facebook_post(self, post_file: Path) -> bool:
        """
        Posts to Facebook via Graph API (no browser needed).
        Calls the MCP server function which uses requests internally.
        """
        try:
            file_path_str = str(post_file.resolve())

            venv_python = Path(__file__).parent / "venv" / "Scripts" / "python.exe"
            if not venv_python.exists():
                venv_python = sys.executable

            self.logger.info(f"[FACEBOOK] Posting via Graph API: {file_path_str}")

            result = subprocess.run(
                [
                    str(venv_python),
                    "-c",
                    f"import asyncio; from social_mcp_server import post_to_facebook; print(asyncio.run(post_to_facebook(r'{file_path_str}')))"
                ],
                capture_output=True,
                text=True,
                timeout=60,  # Graph API is fast, 60s is plenty
                cwd=str(Path(__file__).parent),
                encoding='utf-8',
                errors='replace'
            )

            output = result.stdout if result.stdout else ""
            self.logger.info(f"[FACEBOOK] Output: {output[:500]}")

            if result.returncode == 0 and "SUCCESS" in output:
                self.logger.info(f"[FACEBOOK] Post published successfully via Graph API")
                return True
            else:
                self.logger.error(f"[FACEBOOK] Post failed: {output[:300]}")
                if result.stderr:
                    self.logger.error(f"[FACEBOOK] stderr: {result.stderr[:300]}")
                if not post_file.exists():
                    self.logger.info(f"[FACEBOOK] File was moved (post likely succeeded)")
                    return True
                return False

        except subprocess.TimeoutExpired:
            self.logger.error("[FACEBOOK] Graph API request timed out")
            return False
        except Exception as e:
            self.logger.error(f"[FACEBOOK] Unexpected error: {e}")
            return False

    def update_dashboard_facebook(self, filename: str):
        """Update Dashboard.md with Facebook post activity."""
        dashboard = VAULT_PATH / "Dashboard.md"
        try:
            if dashboard.exists():
                content = dashboard.read_text(encoding='utf-8')
                date_str = datetime.now().strftime('%Y-%m-%d')
                new_entry = f"- [{date_str}] Posted: {filename}\n"

                if "## Facebook Activity" in content:
                    content = content.replace(
                        "## Facebook Activity\n",
                        f"## Facebook Activity\n{new_entry}"
                    )
                else:
                    content += f"\n## Facebook Activity\n{new_entry}"

                dashboard.write_text(content, encoding='utf-8')
                self.logger.info(f"[FACEBOOK] Dashboard updated with post: {filename}")
        except Exception as e:
            self.logger.warning(f"[FACEBOOK] Could not update dashboard: {e}")

    # ─────────────────────────────────────────────────────────────
    # INSTAGRAM: Watch /Instagram/Approved → Post via MCP → Move to /Posted
    # ─────────────────────────────────────────────────────────────

    def process_instagram_approved(self):
        """
        Monitors /Instagram/Approved for files.
        Uses cooldown and retry limits to prevent spam on failures.
        """
        instagram_approved = INSTAGRAM_FOLDERS['approved']
        if not instagram_approved.exists():
            return

        if time.time() - self._ig_last_attempt_time < self._ig_cooldown:
            return

        for post_file in sorted(instagram_approved.glob("*.md"), key=lambda p: p.stat().st_mtime):
            task_id = self.get_task_id(post_file)

            if task_id in self.processing_tasks:
                continue

            fail_count = self._ig_fail_count.get(task_id, 0)
            if fail_count >= self._ig_max_retries:
                self._notify_failure("Instagram", post_file)
                continue

            self.processing_tasks.add(task_id)
            self._ig_last_attempt_time = time.time()
            self.logger.info(f"[INSTAGRAM] Approved post detected: {post_file.name} (attempt {fail_count + 1}/{self._ig_max_retries})")

            try:
                success = self.execute_instagram_post(post_file)

                if success:
                    self.logger.info(f"[INSTAGRAM] Posted successfully: {post_file.name}")
                    self._audit_log("INSTAGRAM_POSTED", f"file={post_file.name}")
                    self.update_dashboard_instagram(post_file.name)
                    self._ig_fail_count.pop(task_id, None)
                else:
                    self._ig_fail_count[task_id] = fail_count + 1
                    self.logger.error(f"[INSTAGRAM] Posting failed: {post_file.name} (failures: {self._ig_fail_count[task_id]})")
                    self._audit_log("INSTAGRAM_FAILED", f"file={post_file.name} attempt={self._ig_fail_count[task_id]}/{self._ig_max_retries}")

            except Exception as e:
                self._ig_fail_count[task_id] = fail_count + 1
                self.logger.error(f"[INSTAGRAM] Error: {e}")
                self._audit_log("INSTAGRAM_ERROR", f"file={post_file.name} error={e}")

            finally:
                self.processing_tasks.discard(task_id)

    def execute_instagram_post(self, post_file: Path) -> bool:
        """
        Calls Instagram MCP directly via Python subprocess.
        """
        try:
            file_path_str = str(post_file.resolve())

            venv_python = Path(__file__).parent / "venv" / "Scripts" / "python.exe"
            if not venv_python.exists():
                venv_python = sys.executable

            self.logger.info(f"[INSTAGRAM] Calling Instagram MCP directly: {file_path_str}")

            result = subprocess.run(
                [
                    str(venv_python),
                    "-c",
                    f"import asyncio; from social_mcp_server import post_to_instagram; print(asyncio.run(post_to_instagram(r'{file_path_str}')))"
                ],
                capture_output=True,
                text=True,
                timeout=CLAUDE_TIMEOUT,
                cwd=str(Path(__file__).parent),
                encoding='utf-8',
                errors='replace'
            )

            output = result.stdout if result.stdout else ""
            self.logger.info(f"[INSTAGRAM] MCP output: {output[:500]}")

            if result.returncode == 0 and "SUCCESS" in output:
                self.logger.info(f"[INSTAGRAM] Post published successfully")
                return True
            else:
                self.logger.error(f"[INSTAGRAM] Post failed: {output[:300]}")
                if result.stderr:
                    self.logger.error(f"[INSTAGRAM] stderr: {result.stderr[:300]}")
                if not post_file.exists():
                    self.logger.info(f"[INSTAGRAM] File was moved (post likely succeeded)")
                    return True
                return False

        except subprocess.TimeoutExpired:
            self.logger.error("[INSTAGRAM] Post execution timed out")
            return False
        except Exception as e:
            self.logger.error(f"[INSTAGRAM] Execution error: {e}")
            return False

    def update_dashboard_instagram(self, filename: str):
        """Update Dashboard.md with Instagram post activity."""
        dashboard = VAULT_PATH / "Dashboard.md"
        try:
            if dashboard.exists():
                content = dashboard.read_text(encoding='utf-8')
                date_str = datetime.now().strftime('%Y-%m-%d')
                new_entry = f"- [{date_str}] Posted: {filename}\n"

                if "## Instagram Activity" in content:
                    content = content.replace(
                        "## Instagram Activity\n",
                        f"## Instagram Activity\n{new_entry}"
                    )
                else:
                    content += f"\n## Instagram Activity\n{new_entry}"

                dashboard.write_text(content, encoding='utf-8')
                self.logger.info(f"[INSTAGRAM] Dashboard updated with post: {filename}")
        except Exception as e:
            self.logger.warning(f"[INSTAGRAM] Could not update dashboard: {e}")

    # ─────────────────────────────────────────────────────────────
    # STEP 8: Cross-Domain Intelligence
    # ─────────────────────────────────────────────────────────────

    def process_cross_domain(self):
        """
        Runs the cross-domain analysis engine periodically.
        Connects Odoo business data with social media metrics to detect
        triggers that create tasks in Needs_Action.
        Runs at most once per _crossdomain_interval (1 hour by default).
        """
        now = time.time()
        if now - self._crossdomain_last_run < self._crossdomain_interval:
            return

        self._crossdomain_last_run = now
        self.logger.info("[CROSS_DOMAIN] Running periodic cross-domain analysis...")

        try:
            result = run_cross_domain_analysis()
            self.logger.info(
                f"[CROSS_DOMAIN] Complete: "
                f"triggers={result['triggers_detected']}, "
                f"tasks_created={result['tasks_created']}, "
                f"odoo={'ok' if result['odoo_available'] else 'n/a'}, "
                f"social={'ok' if result['social_available'] else 'n/a'}"
            )
            if result["triggers"]:
                for t in result["triggers"]:
                    self.logger.info(f"  [{t['severity'].upper()}] {t['title']}")
        except Exception as e:
            self.logger.error(f"[CROSS_DOMAIN] Analysis error: {e}")

    # ─────────────────────────────────────────────────────────────
    # STEP 9: Weekly CEO Briefing
    # ─────────────────────────────────────────────────────────────

    def _load_last_briefing_date(self) -> Optional[str]:
        """Load the date of the last CEO briefing from state."""
        state_file = VAULT_PATH / ".state" / "ceo_briefing_last.json"
        if state_file.exists():
            try:
                data = json.loads(state_file.read_text(encoding='utf-8'))
                return data.get("date")
            except Exception:
                pass
        return None

    def process_ceo_briefing(self):
        """
        Generates the weekly CEO briefing on the configured day.
        Checks if today is the briefing day and if a briefing hasn't
        already been generated today. Runs at most once per week.
        """
        today = datetime.now()
        today_str = today.strftime('%Y-%m-%d')

        # Skip if already generated today
        if self._ceo_briefing_last_date == today_str:
            return

        # Check if today is the briefing day (default: Monday=0)
        if today.weekday() != self._ceo_briefing_day:
            return

        self.logger.info("[CEO_BRIEFING] Generating weekly CEO briefing...")
        self._audit_log("CEO_BRIEFING_START", f"date={today_str}")

        try:
            report_path = generate_ceo_briefing()
            self._ceo_briefing_last_date = today_str
            self.logger.info(f"[CEO_BRIEFING] Report generated: {report_path}")
            self._audit_log("CEO_BRIEFING_COMPLETE", f"file={Path(report_path).name}")
        except Exception as e:
            self.logger.error(f"[CEO_BRIEFING] Generation error: {e}")
            self._audit_log("CEO_BRIEFING_ERROR", f"error={e}")

    def generate_ceo_briefing_now(self):
        """Force-generate CEO briefing regardless of day. For manual/test use."""
        self.logger.info("[CEO_BRIEFING] Force-generating CEO briefing...")
        try:
            report_path = generate_ceo_briefing()
            self._ceo_briefing_last_date = datetime.now().strftime('%Y-%m-%d')
            self.logger.info(f"[CEO_BRIEFING] Report generated: {report_path}")
            return report_path
        except Exception as e:
            self.logger.error(f"[CEO_BRIEFING] Generation error: {e}")
            return None

    # ─────────────────────────────────────────────────────────────
    # Helper Methods
    # ─────────────────────────────────────────────────────────────

    def _copy_to_gmail_folder(self, filepath: Path, gmail_folder_key: str):
        """Copy a file to the corresponding Gmail subfolder for organized tracking."""
        dest_folder = GMAIL_FOLDERS.get(gmail_folder_key)
        if not dest_folder:
            return
        dest_folder.mkdir(parents=True, exist_ok=True)
        dest_path = dest_folder / filepath.name
        try:
            shutil.copy2(str(filepath), str(dest_path))
            self.logger.info(f"[GMAIL] Copied {filepath.name} → Gmail/{gmail_folder_key}/")
        except Exception as e:
            self.logger.warning(f"[GMAIL] Could not copy to Gmail/{gmail_folder_key}/: {e}")

    def move_task(self, filepath: Path, destination_folder: str):
        dest_folder = FOLDERS.get(destination_folder)
        if not dest_folder:
            self.logger.error(f"Unknown destination: {destination_folder}")
            return
        dest_path = dest_folder / filepath.name
        try:
            shutil.move(str(filepath), str(dest_path))
            self.logger.info(f"Moved {filepath.name} → /{destination_folder}")
        except Exception as e:
            self.logger.error(f"Failed to move {filepath.name}: {e}")

    # ─────────────────────────────────────────────────────────────
    # Main Loop
    # ─────────────────────────────────────────────────────────────

    def run_once(self):
        """
        SCHEDULED MODE: Single pass through all folders, then exit.
        Designed for Windows Task Scheduler - runs once per trigger.
        """
        self.logger.info("=" * 60)
        self.logger.info("Orchestrator running in SCHEDULED mode (single pass)")
        self.logger.info(f"Vault: {VAULT_PATH}")
        self.logger.info("=" * 60)
        self._audit_log("SYSTEM_START", "mode=scheduled")

        try:
            self.process_needs_action()
            self.process_approved()
            self.process_multistep_pending()
            self.process_linkedin_approved()
            self.process_twitter_approved()
            self.process_facebook_approved()
            self.process_instagram_approved()
            self.process_cross_domain()
            self.process_ceo_briefing()
        except Exception as e:
            self.logger.error(f"Scheduled run error: {e}")

        self._audit_log("SYSTEM_STOP", "mode=scheduled run_complete")
        self.logger.info("Scheduled run complete. Exiting.")

    def run(self):
        self.logger.info("=" * 60)
        self.logger.info("Orchestrator starting in CONTINUOUS mode...")
        self._audit_log("SYSTEM_START", "mode=continuous")
        self.logger.info(f"Vault: {VAULT_PATH}")
        self.logger.info(f"Check interval: {CHECK_INTERVAL}s")
        self.logger.info("Monitoring folders:")
        for name, path in FOLDERS.items():
            self.logger.info(f"  /{name}: {path}")
        self.logger.info("LinkedIn folders:")
        for name, path in LINKEDIN_FOLDERS.items():
            self.logger.info(f"  /LinkedIn/{name}: {path}")
        self.logger.info("Twitter folders:")
        for name, path in TWITTER_FOLDERS.items():
            self.logger.info(f"  /Twitter/{name}: {path}")
        self.logger.info("Facebook folders:")
        for name, path in FACEBOOK_FOLDERS.items():
            self.logger.info(f"  /Facebook/{name}: {path}")
        self.logger.info("Instagram folders:")
        for name, path in INSTAGRAM_FOLDERS.items():
            self.logger.info(f"  /Instagram/{name}: {path}")
        self.logger.info("Gmail folders:")
        for name, path in GMAIL_FOLDERS.items():
            self.logger.info(f"  /Gmail/{name}: {path}")
        self.logger.info(f"Multi-step state: {self.step_tracker.state_dir}")
        self.logger.info("=" * 60)

        while self.running:
            try:
                self.process_needs_action()
                self.process_approved()
                self.process_multistep_pending()
                self.process_linkedin_approved()
                self.process_twitter_approved()
                self.process_facebook_approved()
                self.process_instagram_approved()
                self.process_cross_domain()
                self.process_ceo_briefing()
                time.sleep(CHECK_INTERVAL)

            except KeyboardInterrupt:
                self.logger.info("Shutting down...")
                self.running = False

            except Exception as e:
                self.logger.error(f"Main loop error: {e}")
                time.sleep(CHECK_INTERVAL)

        self.logger.info("Orchestrator stopped.")


def main():
    parser = argparse.ArgumentParser(description="AI Employee Orchestrator")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--continuous", action="store_true",
        help="Run continuously, polling every 15s (default, use with PM2)"
    )
    group.add_argument(
        "--scheduled", action="store_true",
        help="Run once and exit (use with Windows Task Scheduler)"
    )
    args = parser.parse_args()

    orchestrator = Orchestrator()

    if args.scheduled:
        orchestrator.run_once()
    else:
        orchestrator.run()


if __name__ == "__main__":
    main()
