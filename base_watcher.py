"""
base_watcher.py - Abstract Base Class for Watchers

Provides common functionality for all watcher components:
- Directory management
- Polling loop structure
- Logging setup
- Graceful shutdown handling

All watchers (gmail_watcher, calendar_watcher, etc.) inherit from this base.
"""

import time
import logging
import sys
from pathlib import Path
from abc import ABC, abstractmethod
from datetime import datetime
from typing import List, Any


class BaseWatcher(ABC):
    """
    Abstract base class for all watcher/sense components.

    Watchers are responsible for:
    - Monitoring a specific data source
    - Detecting changes or new items
    - Creating task files in Needs_Action folder
    - Running continuously as long-lived processes

    Watchers must NOT:
    - Perform reasoning or planning
    - Execute actions
    - Create or manage approvals
    """

    def __init__(self, vault_path: str, check_interval: int = 60):
        """
        Initialize the base watcher.

        Args:
            vault_path: Path to the AI_Employee_Vault directory
            check_interval: Seconds between checks (default 60)
        """
        self.vault_path = Path(vault_path)
        self.check_interval = check_interval
        self.running = True

        # Standard paths
        self.needs_action = self.vault_path / "Needs_Action"
        self.logs_path = self.vault_path / "Logs"
        self.state_path = self.vault_path / ".state"

        # Ensure directories exist
        self._setup_directories()

        # Setup logging
        self._setup_logging()

    def _setup_directories(self):
        """Create required directories if they don't exist."""
        self.needs_action.mkdir(parents=True, exist_ok=True)
        self.logs_path.mkdir(parents=True, exist_ok=True)
        self.state_path.mkdir(parents=True, exist_ok=True)

    def _setup_logging(self):
        """Configure logging for this watcher."""
        log_file = self.logs_path / f"{self.__class__.__name__.lower()}_{datetime.now().strftime('%Y%m%d')}.log"

        logging.basicConfig(
            level=logging.INFO,
            format=f'%(asctime)s | %(levelname)s | {self.__class__.__name__} | %(message)s',
            handlers=[
                logging.FileHandler(log_file),
                logging.StreamHandler(sys.stdout)
            ]
        )
        self.logger = logging.getLogger(self.__class__.__name__)

    @abstractmethod
    def check_for_updates(self) -> List[Any]:
        """
        Check for new items from the data source.

        Returns:
            List of new items to process (implementation-specific type)

        Subclasses must implement this method to:
        - Connect to their data source
        - Check for new or changed items
        - Return a list of items that need processing
        """
        pass

    @abstractmethod
    def create_action_file(self, item: Any) -> Path:
        """
        Create a task file for an item.

        Args:
            item: The item to create a task file for

        Returns:
            Path to the created task file

        Subclasses must implement this method to:
        - Extract relevant information from the item
        - Create a structured Markdown file
        - Write the file to self.needs_action directory
        - Return the path to the created file
        """
        pass

    def process_updates(self):
        """Process any new updates from the data source."""
        try:
            updates = self.check_for_updates()

            if updates:
                self.logger.info(f"Found {len(updates)} new items to process")

            for item in updates:
                try:
                    filepath = self.create_action_file(item)
                    self.logger.info(f"Created action file: {filepath.name}")
                except Exception as e:
                    self.logger.error(f"Failed to create action file: {e}")

        except Exception as e:
            self.logger.error(f"Error checking for updates: {e}")

    def run(self):
        """
        Main watcher loop.

        Runs continuously, checking for updates at regular intervals.
        Can be stopped by setting self.running = False or sending interrupt.
        """
        self.logger.info("=" * 60)
        self.logger.info(f"{self.__class__.__name__} starting...")
        self.logger.info(f"Vault path: {self.vault_path}")
        self.logger.info(f"Check interval: {self.check_interval}s")
        self.logger.info("=" * 60)

        while self.running:
            try:
                self.process_updates()
                time.sleep(self.check_interval)

            except KeyboardInterrupt:
                self.logger.info("Received interrupt signal. Shutting down...")
                self.running = False

            except Exception as e:
                self.logger.error(f"Error in main loop: {e}")
                time.sleep(self.check_interval)

        self.logger.info(f"{self.__class__.__name__} stopped.")

    def stop(self):
        """Stop the watcher gracefully."""
        self.running = False
