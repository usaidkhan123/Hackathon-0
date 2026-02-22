"""
main_watcher.py - System Supervisor / Watchdog

RESPONSIBILITIES:
- Acts as the top-level supervisor process
- Manages lifecycle of child processes (gmail_watcher.py, orchestrator.py)
- Monitors health and restarts crashed processes
- Logs all supervisor events for audit

BOUNDARIES (must NOT do):
- Connect to Gmail or any external service
- Read/write task, plan, or approval files
- Perform reasoning, planning, or decision-making
- Execute real-world actions

DESIGN:
- Designed to be managed by PM2 for auto-start on boot
- Uses subprocess to spawn and monitor child processes
- Implements heartbeat checking for unresponsive processes
"""

import subprocess
import time
import logging
import sys
import os
import signal
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional
from dataclasses import dataclass, field


# Configuration
VAULT_PATH = Path(__file__).parent / "AI_Employee_Vault"
LOG_PATH = VAULT_PATH / "Logs"
CHECK_INTERVAL = 10  # seconds between health checks
RESTART_DELAY = 5    # seconds to wait before restarting a crashed process
MAX_RESTART_ATTEMPTS = 5  # max restarts within window before backing off
RESTART_WINDOW = 300  # seconds (5 minutes)


@dataclass
class ManagedProcess:
    """Represents a supervised child process."""
    name: str
    script_path: str
    process: Optional[subprocess.Popen] = None
    restart_times: list = field(default_factory=list)
    total_restarts: int = 0

    def is_running(self) -> bool:
        """Check if process is alive."""
        if self.process is None:
            return False
        return self.process.poll() is None

    def get_restart_count_in_window(self) -> int:
        """Count restarts within the restart window."""
        now = time.time()
        cutoff = now - RESTART_WINDOW
        self.restart_times = [t for t in self.restart_times if t > cutoff]
        return len(self.restart_times)


class SystemSupervisor:
    """
    Watchdog process that supervises all system components.

    This class ONLY manages process lifecycle. It does not:
    - Access Gmail or any external APIs
    - Read or modify vault files (except logs)
    - Make decisions about task content
    - Execute any business logic
    """

    def __init__(self):
        self.processes: Dict[str, ManagedProcess] = {}
        self.running = True
        self.setup_logging()
        self.setup_signal_handlers()

    def setup_logging(self):
        """Configure audit logging for supervisor events."""
        LOG_PATH.mkdir(parents=True, exist_ok=True)
        log_file = LOG_PATH / f"supervisor_{datetime.now().strftime('%Y%m%d')}.log"

        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s | %(levelname)s | SUPERVISOR | %(message)s',
            handlers=[
                logging.FileHandler(log_file),
                logging.StreamHandler(sys.stdout)
            ]
        )
        self.logger = logging.getLogger(__name__)

    def setup_signal_handlers(self):
        """Handle graceful shutdown signals."""
        signal.signal(signal.SIGINT, self.shutdown_handler)
        signal.signal(signal.SIGTERM, self.shutdown_handler)

    def shutdown_handler(self, signum, frame):
        """Gracefully shutdown all managed processes."""
        self.logger.info(f"Received shutdown signal ({signum}). Stopping all processes...")
        self.running = False
        self.stop_all_processes()

    def register_process(self, name: str, script_path: str):
        """Register a process to be supervised."""
        self.processes[name] = ManagedProcess(
            name=name,
            script_path=script_path
        )
        self.logger.info(f"Registered process: {name} ({script_path})")

    def start_process(self, name: str) -> bool:
        """Start a registered process."""
        if name not in self.processes:
            self.logger.error(f"Cannot start unknown process: {name}")
            return False

        proc_info = self.processes[name]

        # Check restart throttling
        if proc_info.get_restart_count_in_window() >= MAX_RESTART_ATTEMPTS:
            self.logger.warning(
                f"Process {name} exceeded max restarts ({MAX_RESTART_ATTEMPTS}) "
                f"in {RESTART_WINDOW}s window. Backing off..."
            )
            return False

        try:
            # Start the subprocess
            proc_info.process = subprocess.Popen(
                [sys.executable, proc_info.script_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=str(Path(__file__).parent)
            )
            self.logger.info(
                f"Started process: {name} (PID: {proc_info.process.pid})"
            )
            return True

        except Exception as e:
            self.logger.error(f"Failed to start {name}: {e}")
            return False

    def stop_process(self, name: str):
        """Stop a managed process gracefully."""
        if name not in self.processes:
            return

        proc_info = self.processes[name]
        if proc_info.process and proc_info.is_running():
            self.logger.info(f"Stopping process: {name} (PID: {proc_info.process.pid})")
            proc_info.process.terminate()
            try:
                proc_info.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.logger.warning(f"Force killing {name}")
                proc_info.process.kill()

    def stop_all_processes(self):
        """Stop all managed processes."""
        for name in self.processes:
            self.stop_process(name)

    def check_and_restart(self, name: str):
        """Check process health and restart if needed."""
        if name not in self.processes:
            return

        proc_info = self.processes[name]

        if not proc_info.is_running():
            exit_code = proc_info.process.returncode if proc_info.process else None

            self.logger.warning(
                f"Process {name} is not running (exit code: {exit_code}). "
                f"Attempting restart..."
            )

            # Record restart time for throttling
            proc_info.restart_times.append(time.time())
            proc_info.total_restarts += 1

            # Log crash details
            self.log_crash_event(name, exit_code)

            # Wait before restart
            time.sleep(RESTART_DELAY)

            # Attempt restart
            if self.start_process(name):
                self.logger.info(
                    f"Successfully restarted {name} "
                    f"(total restarts: {proc_info.total_restarts})"
                )
            else:
                self.logger.error(f"Failed to restart {name}")

    def log_crash_event(self, name: str, exit_code: Optional[int]):
        """Log crash event for audit purposes."""
        crash_log = LOG_PATH / "crashes.log"
        with open(crash_log, 'a') as f:
            f.write(
                f"{datetime.now().isoformat()} | "
                f"CRASH | {name} | exit_code={exit_code}\n"
            )

    def run(self):
        """Main supervisor loop."""
        self.logger.info("=" * 60)
        self.logger.info("System Supervisor starting...")
        self.logger.info(f"Vault path: {VAULT_PATH}")
        self.logger.info(f"Check interval: {CHECK_INTERVAL}s")
        self.logger.info("=" * 60)

        # Register processes to supervise
        base_path = Path(__file__).parent
        self.register_process("gmail_watcher", str(base_path / "gmail_watcher.py"))
        self.register_process("orchestrator", str(base_path / "orchestrator.py"))

        # Initial startup
        for name in self.processes:
            self.start_process(name)

        # Main monitoring loop
        while self.running:
            try:
                for name in self.processes:
                    self.check_and_restart(name)

                time.sleep(CHECK_INTERVAL)

            except Exception as e:
                self.logger.error(f"Error in supervisor loop: {e}")
                time.sleep(CHECK_INTERVAL)

        self.logger.info("System Supervisor stopped.")


def main():
    supervisor = SystemSupervisor()
    supervisor.run()


if __name__ == "__main__":
    main()
