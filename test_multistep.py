"""
Test script for Multi-Step Task Tracker (Step 7: Ralph Wiggum Loop)

Tests the MultiStepTracker class and the orchestrator's multi-step flow
without invoking Claude CLI.
"""

import sys
import json
import shutil
from pathlib import Path
from datetime import datetime

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from orchestrator import MultiStepTracker, Orchestrator, VAULT_PATH, FOLDERS


def test_tracker_lifecycle():
    """Test the basic tracker: init → complete steps → cleanup."""
    print("=" * 60)
    print("TEST 1: MultiStepTracker lifecycle")
    print("=" * 60)

    tracker = MultiStepTracker(VAULT_PATH)
    task_id = "test_multi_001"

    # Clean up any previous test state
    tracker.cleanup(task_id)

    # Define a 3-step task
    steps = [
        {"step": 1, "action": "email_reply", "description": "Reply to client email", "status": "pending"},
        {"step": 2, "action": "linkedin_post", "description": "Post project update on LinkedIn", "status": "pending"},
        {"step": 3, "action": "create_invoice", "description": "Create invoice in Odoo", "status": "pending"},
    ]

    # Init
    state = tracker.init_task(task_id, steps)
    assert state["status"] == "in_progress"
    assert state["total_steps"] == 3
    assert state["current_step"] == 1
    print(f"  PASS: Initialized 3-step task")

    # Get current step
    current = tracker.get_current_step(task_id)
    assert current["step"] == 1
    assert current["action"] == "email_reply"
    print(f"  PASS: Current step = 1 (email_reply)")

    # Complete step 1
    tracker.complete_step(task_id, 1, "email sent successfully")
    assert not tracker.is_complete(task_id)
    current = tracker.get_current_step(task_id)
    assert current["step"] == 2
    print(f"  PASS: Step 1 completed, current = 2")

    # Complete step 2
    tracker.complete_step(task_id, 2, "linkedin posted")
    assert not tracker.is_complete(task_id)
    current = tracker.get_current_step(task_id)
    assert current["step"] == 3
    print(f"  PASS: Step 2 completed, current = 3")

    # Complete step 3
    tracker.complete_step(task_id, 3, "invoice created")
    assert tracker.is_complete(task_id)
    assert tracker.get_current_step(task_id) is None
    print(f"  PASS: Step 3 completed, task is COMPLETE")

    # Verify state file
    state = tracker.load(task_id)
    assert state["status"] == "completed"
    assert "completed_at" in state
    completed_steps = [s for s in state["steps"] if s["status"] == "completed"]
    assert len(completed_steps) == 3
    print(f"  PASS: All 3 steps show completed in state file")

    # Cleanup
    tracker.cleanup(task_id)
    assert tracker.load(task_id) == {}
    print(f"  PASS: State file cleaned up")
    print()


def test_tracker_failure():
    """Test that failing a step marks the task as failed."""
    print("=" * 60)
    print("TEST 2: MultiStepTracker failure handling")
    print("=" * 60)

    tracker = MultiStepTracker(VAULT_PATH)
    task_id = "test_fail_001"
    tracker.cleanup(task_id)

    steps = [
        {"step": 1, "action": "email_reply", "description": "Reply", "status": "pending"},
        {"step": 2, "action": "post", "description": "Post", "status": "pending"},
    ]

    tracker.init_task(task_id, steps)
    tracker.complete_step(task_id, 1, "ok")
    tracker.fail_step(task_id, 2, "MCP tool returned error")

    state = tracker.load(task_id)
    assert state["status"] == "failed"
    failed_step = [s for s in state["steps"] if s["step"] == 2][0]
    assert failed_step["status"] == "failed"
    assert failed_step["error"] == "MCP tool returned error"
    print(f"  PASS: Step 2 failed, task status = failed")

    tracker.cleanup(task_id)
    print()


def test_tracker_iteration_limit():
    """Test the safety limit on iterations."""
    print("=" * 60)
    print("TEST 3: MultiStepTracker iteration safety limit")
    print("=" * 60)

    tracker = MultiStepTracker(VAULT_PATH)
    task_id = "test_limit_001"
    tracker.cleanup(task_id)

    # Create a task with many steps
    steps = [{"step": i, "action": f"action_{i}", "description": f"Step {i}", "status": "pending"} for i in range(1, 4)]
    tracker.init_task(task_id, steps)

    # Artificially inflate iteration count
    state = tracker.load(task_id)
    state["iteration"] = MultiStepTracker.MAX_STEPS + 1
    tracker.save(task_id, state)

    assert tracker.is_over_limit(task_id)
    print(f"  PASS: Over-limit detected after {MultiStepTracker.MAX_STEPS} iterations")

    tracker.cleanup(task_id)
    print()


def test_approval_file_generation():
    """Test that the orchestrator generates proper next-step approval files."""
    print("=" * 60)
    print("TEST 4: Next-step approval file generation")
    print("=" * 60)

    orch = Orchestrator()
    task_id = "test_approve_001"

    # Initialize a multi-step task
    steps = [
        {"step": 1, "action": "email_reply", "description": "Reply to client about project timeline", "status": "pending"},
        {"step": 2, "action": "linkedin_post", "description": "Post milestone update on LinkedIn", "status": "pending"},
        {"step": 3, "action": "create_invoice", "description": "Invoice client for milestone delivery", "status": "pending"},
    ]
    orch.step_tracker.init_task(task_id, steps)

    # Complete step 1
    orch.step_tracker.complete_step(task_id, 1, "email sent")

    # Generate approval for step 2
    prev_metadata = {"source_file": "test_email_001.md"}
    orch._generate_next_step_approval(task_id, 2, 3, prev_metadata)

    # Check the file was created
    approval_file = FOLDERS['pending_approval'] / f"APPROVE_{task_id}_step2.md"
    assert approval_file.exists(), f"Approval file not created at {approval_file}"

    content = approval_file.read_text(encoding='utf-8')
    assert "Step 2 of 3" in content
    assert "linkedin_post" in content
    assert "AWAITING APPROVAL" in content
    assert "Step 1:" in content  # Should show completed step
    print(f"  PASS: Step 2 approval file created with correct content")
    print(f"  File: {approval_file}")

    # Cleanup
    approval_file.unlink()
    orch.step_tracker.cleanup(task_id)
    print()


def test_end_to_end_multistep_simulation():
    """
    Simulate the full multi-step flow:
    1. Create a task file in Needs_Action with multi-step plan
    2. Fallback planning creates plan + approval with multistep metadata
    3. "Approve" step 1 → execute → next approval auto-created
    4. "Approve" step 2 → execute → task completed
    """
    print("=" * 60)
    print("TEST 5: End-to-end multi-step simulation")
    print("=" * 60)

    task_id = "test_e2e_multi"

    # Create plan file with multi-step YAML
    plan_content = f'''---
task_id: {task_id}
source_file: test_email.md
status: planned
created: {datetime.now().isoformat()}
steps:
  - step: 1
    action: email_reply
    description: Reply to the client
    status: pending
  - step: 2
    action: linkedin_post
    description: Post project update
    status: pending
---

# Plan: Multi-step demo

## Steps
1. Reply to client email
2. Post LinkedIn update
'''
    plan_file = FOLDERS['plans'] / f"PLAN_{task_id}.md"
    plan_file.write_text(plan_content, encoding='utf-8')

    # Test that _init_multistep_from_plan picks up the steps
    orch = Orchestrator()
    orch._init_multistep_from_plan(task_id, plan_file)

    state = orch.step_tracker.load(task_id)
    assert state.get("status") == "in_progress"
    assert state.get("total_steps") == 2
    assert len(state.get("steps", [])) == 2
    print(f"  PASS: Multi-step task initialized from plan YAML (2 steps)")

    # Verify step 1 is current
    current = orch.step_tracker.get_current_step(task_id)
    assert current["step"] == 1
    assert current["action"] == "email_reply"
    print(f"  PASS: Current step = 1 (email_reply)")

    # Simulate completing step 1 and generating step 2 approval
    orch.step_tracker.complete_step(task_id, 1, "email sent")
    orch._generate_next_step_approval(task_id, 2, 2, {"source_file": "test_email.md"})

    approval_step2 = FOLDERS['pending_approval'] / f"APPROVE_{task_id}_step2.md"
    assert approval_step2.exists()
    print(f"  PASS: Step 2 approval auto-generated")

    # Simulate completing step 2
    orch.step_tracker.complete_step(task_id, 2, "linkedin posted")
    assert orch.step_tracker.is_complete(task_id)
    print(f"  PASS: All steps completed, task is DONE")

    # Cleanup
    plan_file.unlink()
    approval_step2.unlink()
    orch.step_tracker.cleanup(task_id)
    print()


if __name__ == "__main__":
    print("\nMulti-Step Task Tracker Tests")
    print("=" * 60)
    print()

    test_tracker_lifecycle()
    test_tracker_failure()
    test_tracker_iteration_limit()
    test_approval_file_generation()
    test_end_to_end_multistep_simulation()

    print("=" * 60)
    print("ALL TESTS PASSED")
    print("=" * 60)
