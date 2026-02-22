/**
 * PM2 Ecosystem Configuration
 *
 * This file configures PM2 to manage the Personal AI Employee system.
 * PM2 handles:
 * - Auto-start on system boot
 * - Process monitoring and restart on crash
 * - Log management
 * - Graceful shutdown
 *
 * IMPORTANT: Only main_watcher.py is managed by PM2.
 * main_watcher.py internally manages gmail_watcher.py and orchestrator.py
 */

module.exports = {
  apps: [
    {
      // Main supervisor process - the only process PM2 directly manages
      name: 'ai-employee-supervisor',
      script: 'main_watcher.py',
      interpreter: 'python',

      // Working directory
      cwd: __dirname,

      // Restart behavior
      autorestart: true,
      watch: false,  // Don't watch files - main_watcher handles its own children
      max_restarts: 10,
      restart_delay: 5000,  // 5 seconds between restart attempts

      // Logging
      log_file: './AI_Employee_Vault/Logs/pm2_combined.log',
      out_file: './AI_Employee_Vault/Logs/pm2_out.log',
      error_file: './AI_Employee_Vault/Logs/pm2_error.log',
      log_date_format: 'YYYY-MM-DD HH:mm:ss',
      merge_logs: true,

      // Environment
      env: {
        NODE_ENV: 'production',
        PYTHONUNBUFFERED: '1'  // Ensure Python output is not buffered
      },

      // Graceful shutdown
      kill_timeout: 10000,  // 10 seconds to gracefully shutdown
      listen_timeout: 3000,

      // Instance management
      instances: 1,  // Only one supervisor instance
      exec_mode: 'fork',

      // Memory management
      max_memory_restart: '500M'
    }
  ]
};
