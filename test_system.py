"""
test_system.py - System Verification Script

Run this script to verify all components are correctly configured.
"""

import sys
from pathlib import Path


def check_python_version():
    """Check Python version is 3.8+"""
    print("Checking Python version...", end=" ")
    if sys.version_info >= (3, 8):
        print(f"✓ Python {sys.version_info.major}.{sys.version_info.minor}")
        return True
    else:
        print(f"✗ Python {sys.version_info.major}.{sys.version_info.minor} (need 3.8+)")
        return False


def check_dependencies():
    """Check required packages are installed."""
    print("\nChecking dependencies...")
    deps = {
        'google.oauth2.credentials': 'google-auth',
        'google_auth_oauthlib.flow': 'google-auth-oauthlib',
        'googleapiclient.discovery': 'google-api-python-client',
        'yaml': 'PyYAML'
    }

    all_ok = True
    for module, package in deps.items():
        try:
            __import__(module.split('.')[0])
            print(f"  ✓ {package}")
        except ImportError:
            print(f"  ✗ {package} (run: pip install {package})")
            all_ok = False

    return all_ok


def check_credentials():
    """Check credentials file exists."""
    print("\nChecking Gmail credentials...", end=" ")
    creds_path = Path("credentials.json")
    if creds_path.exists():
        print("✓ credentials.json found")
        return True
    else:
        print("✗ credentials.json not found")
        print("  → Download from Google Cloud Console")
        return False


def check_vault_structure():
    """Check vault folder structure."""
    print("\nChecking vault structure...")
    vault = Path("AI_Employee_Vault")
    folders = ['Needs_Action', 'Plans', 'Pending_Approval', 'Approved', 'Completed', 'Logs']

    all_ok = True
    for folder in folders:
        path = vault / folder
        if path.exists():
            print(f"  ✓ {folder}/")
        else:
            print(f"  ✗ {folder}/ (will be created on first run)")
            all_ok = False

    return all_ok


def check_pm2():
    """Check PM2 is installed."""
    print("\nChecking PM2...", end=" ")
    import subprocess
    try:
        result = subprocess.run(['pm2', '--version'], capture_output=True, text=True)
        if result.returncode == 0:
            print(f"✓ PM2 {result.stdout.strip()}")
            return True
        else:
            print("✗ PM2 not found")
            return False
    except FileNotFoundError:
        print("✗ PM2 not installed (run: npm install -g pm2)")
        return False


def check_component_files():
    """Check all component files exist."""
    print("\nChecking component files...")
    files = [
        'main_watcher.py',
        'gmail_watcher.py',
        'orchestrator.py',
        'base_watcher.py',
        'ecosystem.config.js'
    ]

    all_ok = True
    for f in files:
        if Path(f).exists():
            print(f"  ✓ {f}")
        else:
            print(f"  ✗ {f}")
            all_ok = False

    return all_ok


def main():
    print("=" * 50)
    print("Personal AI Employee System - Verification")
    print("=" * 50)

    results = []
    results.append(("Python", check_python_version()))
    results.append(("Dependencies", check_dependencies()))
    results.append(("Credentials", check_credentials()))
    results.append(("Vault", check_vault_structure()))
    results.append(("PM2", check_pm2()))
    results.append(("Components", check_component_files()))

    print("\n" + "=" * 50)
    print("Summary:")
    print("=" * 50)

    all_pass = True
    for name, passed in results:
        status = "✓ PASS" if passed else "✗ FAIL"
        print(f"  {name}: {status}")
        if not passed:
            all_pass = False

    print()
    if all_pass:
        print("All checks passed! System ready to start.")
        print("\nTo start the system:")
        print("  pm2 start ecosystem.config.js")
    else:
        print("Some checks failed. Please fix issues before starting.")

    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
