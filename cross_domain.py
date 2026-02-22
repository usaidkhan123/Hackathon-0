"""
cross_domain.py - Cross-Domain Intelligence Engine (Step 8)

RESPONSIBILITIES:
- Connects business data (Odoo accounting) with social media metrics
- Detects triggers/patterns across domains
- Creates actionable tasks in Needs_Action when thresholds are crossed
- Updates Dashboard with cross-domain insights

TRIGGERS:
- Revenue drop (week-over-week) → suggest social media strategy adjustment
- Expense spike → flag for weekly report
- Low social engagement → suggest content strategy review
- Revenue milestone → suggest celebration post
- New invoices created → suggest client success post
- No recent posts → suggest content reminder

BOUNDARIES (must NOT do):
- Execute any action itself (only creates task files)
- Approve or reject tasks
- Modify Odoo data
- Post to social media

WORKFLOW:
  Runs periodically (called by orchestrator)
  → Reads Odoo data (revenue, expenses via subprocess)
  → Reads social media reports from /Reports/
  → Reads posting activity from Dashboard
  → Compares against thresholds + previous snapshots
  → Creates task files in /Needs_Action if triggers fire
  → Saves snapshot for next comparison
"""

import json
import logging
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, List, Optional


# ─────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).parent
VAULT_PATH = PROJECT_ROOT / "AI_Employee_Vault"
REPORTS_PATH = VAULT_PATH / "Reports"
NEEDS_ACTION = VAULT_PATH / "Needs_Action"
STATE_DIR = VAULT_PATH / ".state"
LOG_PATH = VAULT_PATH / "Logs"

# Thresholds for triggers
THRESHOLDS = {
    "revenue_drop_pct": 20,         # % drop week-over-week to trigger alert
    "expense_spike_pct": 30,        # % spike week-over-week to trigger alert
    "low_engagement_avg": 2.0,      # avg engagement/tweet threshold
    "days_without_post": 3,         # days without posting to trigger reminder
    "revenue_milestone_step": 1000, # every $1000 milestone triggers celebration
}


# ─────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────

logger = logging.getLogger("cross_domain")


def _audit_log(action: str, details: str):
    """Write to unified audit log."""
    audit_file = LOG_PATH / "audit.log"
    LOG_PATH.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with open(audit_file, 'a', encoding='utf-8') as f:
        f.write(f"[{timestamp}] CROSS_DOMAIN | {action} | {details}\n")


# ─────────────────────────────────────────────────────────────
# Snapshot Persistence
# ─────────────────────────────────────────────────────────────

def _load_snapshot() -> Dict:
    """Load the previous cross-domain snapshot for comparison."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_file = STATE_DIR / "cross_domain_snapshot.json"
    if snapshot_file.exists():
        try:
            return json.loads(snapshot_file.read_text(encoding='utf-8'))
        except Exception:
            pass
    return {}


def _save_snapshot(snapshot: Dict):
    """Save current snapshot for next comparison."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_file = STATE_DIR / "cross_domain_snapshot.json"
    snapshot["saved_at"] = datetime.now().isoformat()
    snapshot_file.write_text(json.dumps(snapshot, indent=2, default=str), encoding='utf-8')


# ─────────────────────────────────────────────────────────────
# Data Collection: Odoo (Accounting)
# ─────────────────────────────────────────────────────────────

def _fetch_odoo_data(period: str = "week") -> Dict:
    """
    Fetch revenue and expense data from Odoo via the MCP server functions.
    Calls Odoo XML-RPC directly to avoid subprocess overhead.
    Returns dict with revenue, expenses, invoice_count, bill_count.
    Falls back gracefully if Odoo is not configured.
    """
    result = {
        "revenue": 0.0,
        "expenses": 0.0,
        "invoice_count": 0,
        "bill_count": 0,
        "net_profit": 0.0,
        "available": False,
        "error": None,
    }

    try:
        # Import Odoo connection helper directly
        sys.path.insert(0, str(PROJECT_ROOT))
        from odoo_mcp_server import _connect, _execute

        now = datetime.now()
        if period == "week":
            start = (now - timedelta(days=7)).strftime('%Y-%m-%d')
        elif period == "month":
            start = now.replace(day=1).strftime('%Y-%m-%d')
        else:
            start = (now - timedelta(days=7)).strftime('%Y-%m-%d')

        # Revenue (posted invoices)
        rev_domain = [
            ['move_type', '=', 'out_invoice'],
            ['state', '=', 'posted'],
            ['invoice_date', '>=', start]
        ]
        invoices = _execute(
            'account.move', 'search_read',
            [rev_domain],
            {'fields': ['amount_total']}
        )
        result["revenue"] = sum(inv['amount_total'] for inv in invoices)
        result["invoice_count"] = len(invoices)

        # Expenses (posted vendor bills)
        exp_domain = [
            ['move_type', '=', 'in_invoice'],
            ['state', '=', 'posted'],
            ['invoice_date', '>=', start]
        ]
        bills = _execute(
            'account.move', 'search_read',
            [exp_domain],
            {'fields': ['amount_total']}
        )
        result["expenses"] = sum(bill['amount_total'] for bill in bills)
        result["bill_count"] = len(bills)

        result["net_profit"] = result["revenue"] - result["expenses"]
        result["available"] = True

    except ImportError:
        result["error"] = "odoo_mcp_server not found"
    except ConnectionError as e:
        result["error"] = f"Odoo not configured: {e}"
    except Exception as e:
        result["error"] = f"Odoo error: {e}"

    return result


def _fetch_odoo_previous_period() -> Dict:
    """Fetch Odoo data for the previous week (for comparison)."""
    result = {
        "revenue": 0.0,
        "expenses": 0.0,
        "available": False,
    }

    try:
        from odoo_mcp_server import _execute

        now = datetime.now()
        start = (now - timedelta(days=14)).strftime('%Y-%m-%d')
        end = (now - timedelta(days=7)).strftime('%Y-%m-%d')

        rev_domain = [
            ['move_type', '=', 'out_invoice'],
            ['state', '=', 'posted'],
            ['invoice_date', '>=', start],
            ['invoice_date', '<', end]
        ]
        invoices = _execute(
            'account.move', 'search_read',
            [rev_domain],
            {'fields': ['amount_total']}
        )
        result["revenue"] = sum(inv['amount_total'] for inv in invoices)

        exp_domain = [
            ['move_type', '=', 'in_invoice'],
            ['state', '=', 'posted'],
            ['invoice_date', '>=', start],
            ['invoice_date', '<', end]
        ]
        bills = _execute(
            'account.move', 'search_read',
            [exp_domain],
            {'fields': ['amount_total']}
        )
        result["expenses"] = sum(bill['amount_total'] for bill in bills)
        result["available"] = True

    except Exception:
        pass

    return result


# ─────────────────────────────────────────────────────────────
# Data Collection: Social Media
# ─────────────────────────────────────────────────────────────

def _fetch_social_engagement() -> Dict:
    """
    Read the most recent Twitter analytics report from /Reports/.
    Returns engagement metrics.
    """
    result = {
        "total_likes": 0,
        "total_retweets": 0,
        "total_replies": 0,
        "total_views": 0,
        "avg_engagement": 0.0,
        "tweets_analyzed": 0,
        "available": False,
        "report_date": None,
    }

    try:
        REPORTS_PATH.mkdir(parents=True, exist_ok=True)
        reports = sorted(REPORTS_PATH.glob("Twitter_Analytics_*.md"), reverse=True)
        if not reports:
            return result

        latest = reports[0]
        content = latest.read_text(encoding='utf-8')
        result["report_date"] = latest.stem.replace("Twitter_Analytics_", "")

        # Parse metrics from the report
        for line in content.split('\n'):
            if "Total Likes:" in line:
                try:
                    result["total_likes"] = int(line.split(":")[-1].strip().replace("**", ""))
                except ValueError:
                    pass
            elif "Total Retweets:" in line:
                try:
                    result["total_retweets"] = int(line.split(":")[-1].strip().replace("**", ""))
                except ValueError:
                    pass
            elif "Total Replies:" in line:
                try:
                    result["total_replies"] = int(line.split(":")[-1].strip().replace("**", ""))
                except ValueError:
                    pass
            elif "Avg Engagement/Tweet:" in line:
                try:
                    result["avg_engagement"] = float(line.split(":")[-1].strip().replace("**", ""))
                except ValueError:
                    pass
            elif "Tweets Analyzed:" in line and "**" in line:
                try:
                    result["tweets_analyzed"] = int(line.split(":")[-1].strip().replace("**", ""))
                except ValueError:
                    pass

        # Calculate total views from table rows
        total_views = 0
        for line in content.split('\n'):
            if line.startswith('|') and '|' in line:
                parts = [p.strip() for p in line.split('|')]
                if len(parts) >= 7:
                    try:
                        views = int(parts[6])
                        total_views += views
                    except (ValueError, IndexError):
                        pass
        result["total_views"] = total_views
        result["available"] = True

    except Exception as e:
        logger.warning(f"Could not read social engagement data: {e}")

    return result


def _get_last_post_dates() -> Dict[str, Optional[str]]:
    """
    Read Dashboard.md to find the most recent post date per platform.
    Returns {"linkedin": "2026-02-13", "twitter": "2026-02-13", ...}
    """
    dates = {"linkedin": None, "twitter": None, "facebook": None, "instagram": None}

    dashboard = VAULT_PATH / "Dashboard.md"
    if not dashboard.exists():
        return dates

    try:
        content = dashboard.read_text(encoding='utf-8')
        current_platform = None

        for line in content.split('\n'):
            if "## LinkedIn Activity" in line:
                current_platform = "linkedin"
            elif "## Twitter Activity" in line:
                current_platform = "twitter"
            elif "## Facebook Activity" in line:
                current_platform = "facebook"
            elif "## Instagram Activity" in line:
                current_platform = "instagram"
            elif line.startswith("## "):
                current_platform = None
            elif current_platform and line.startswith("- ["):
                # Extract date: "- [2026-02-13] Posted: ..."
                try:
                    date_str = line.split("[")[1].split("]")[0]
                    if dates[current_platform] is None:
                        dates[current_platform] = date_str
                except (IndexError, KeyError):
                    pass

    except Exception as e:
        logger.warning(f"Could not parse dashboard dates: {e}")

    return dates


# ─────────────────────────────────────────────────────────────
# Trigger Detection
# ─────────────────────────────────────────────────────────────

def _detect_triggers(
    current_odoo: Dict,
    previous_odoo: Dict,
    social: Dict,
    last_posts: Dict[str, Optional[str]],
    prev_snapshot: Dict,
) -> List[Dict]:
    """
    Analyze all cross-domain data and return list of triggered actions.
    Each trigger: {"type": str, "severity": str, "title": str, "description": str, "suggested_action": str}
    """
    triggers = []
    now = datetime.now()

    # ── Trigger 1: Revenue Drop ──
    if current_odoo["available"] and previous_odoo["available"]:
        prev_rev = previous_odoo["revenue"]
        curr_rev = current_odoo["revenue"]
        if prev_rev > 0:
            change_pct = ((curr_rev - prev_rev) / prev_rev) * 100
            if change_pct <= -THRESHOLDS["revenue_drop_pct"]:
                triggers.append({
                    "type": "revenue_drop",
                    "severity": "high",
                    "title": f"Revenue dropped {abs(change_pct):.0f}% week-over-week",
                    "description": (
                        f"Revenue went from ${prev_rev:,.2f} to ${curr_rev:,.2f} "
                        f"({change_pct:+.1f}%). This may require adjusting business strategy "
                        f"or increasing outreach and social media visibility."
                    ),
                    "suggested_action": (
                        "1. Review recent client communications for issues\n"
                        "2. Increase LinkedIn posting frequency (thought leadership)\n"
                        "3. Create promotional content highlighting services\n"
                        "4. Consider special offers or outreach campaigns"
                    ),
                    "data": {"prev_revenue": prev_rev, "curr_revenue": curr_rev, "change_pct": change_pct}
                })

    # ── Trigger 2: Expense Spike ──
    if current_odoo["available"] and previous_odoo["available"]:
        prev_exp = previous_odoo["expenses"]
        curr_exp = current_odoo["expenses"]
        if prev_exp > 0:
            change_pct = ((curr_exp - prev_exp) / prev_exp) * 100
            if change_pct >= THRESHOLDS["expense_spike_pct"]:
                triggers.append({
                    "type": "expense_spike",
                    "severity": "medium",
                    "title": f"Expenses increased {change_pct:.0f}% week-over-week",
                    "description": (
                        f"Expenses went from ${prev_exp:,.2f} to ${curr_exp:,.2f} "
                        f"({change_pct:+.1f}%). This should be flagged in the weekly report "
                        f"and reviewed for cost optimization."
                    ),
                    "suggested_action": (
                        "1. Flag in weekly CEO briefing\n"
                        "2. Review vendor bills for anomalies\n"
                        "3. Identify largest expense categories"
                    ),
                    "data": {"prev_expenses": prev_exp, "curr_expenses": curr_exp, "change_pct": change_pct}
                })

    # ── Trigger 3: Low Social Engagement ──
    if social["available"]:
        avg_eng = social["avg_engagement"]
        if social["tweets_analyzed"] > 0 and avg_eng < THRESHOLDS["low_engagement_avg"]:
            triggers.append({
                "type": "low_engagement",
                "severity": "medium",
                "title": f"Twitter engagement is low (avg {avg_eng:.1f}/tweet)",
                "description": (
                    f"Average engagement per tweet is {avg_eng:.1f}, below threshold "
                    f"of {THRESHOLDS['low_engagement_avg']}. Content strategy may need "
                    f"adjustment. Total views: {social['total_views']}."
                ),
                "suggested_action": (
                    "1. Review recent tweet content and timing\n"
                    "2. Use more engaging formats (questions, polls, threads)\n"
                    "3. Post during peak hours (9-11 AM, 1-3 PM)\n"
                    "4. Increase use of relevant hashtags\n"
                    "5. Cross-promote content across LinkedIn and Facebook"
                ),
                "data": {"avg_engagement": avg_eng, "total_views": social["total_views"]}
            })

    # ── Trigger 4: Revenue Milestone ──
    if current_odoo["available"]:
        curr_rev = current_odoo["revenue"]
        prev_milestone = prev_snapshot.get("last_revenue_milestone", 0)
        step = THRESHOLDS["revenue_milestone_step"]
        current_milestone = int(curr_rev / step) * step if step > 0 else 0

        if current_milestone > prev_milestone and current_milestone > 0:
            triggers.append({
                "type": "revenue_milestone",
                "severity": "low",
                "title": f"Revenue milestone: ${current_milestone:,.0f} reached!",
                "description": (
                    f"Weekly revenue has crossed the ${current_milestone:,.0f} mark. "
                    f"This is a good opportunity for a celebration post on social media."
                ),
                "suggested_action": (
                    "1. Create a LinkedIn post celebrating the milestone\n"
                    "2. Share a thank-you message to clients\n"
                    "3. Post a growth update on Twitter"
                ),
                "data": {"milestone": current_milestone, "actual_revenue": curr_rev}
            })

    # ── Trigger 5: No Recent Posts (Content Gap) ──
    for platform, last_date_str in last_posts.items():
        if last_date_str:
            try:
                last_date = datetime.strptime(last_date_str, "%Y-%m-%d")
                days_since = (now - last_date).days
                if days_since >= THRESHOLDS["days_without_post"]:
                    triggers.append({
                        "type": "content_gap",
                        "severity": "low",
                        "title": f"No {platform.capitalize()} posts in {days_since} days",
                        "description": (
                            f"The last {platform.capitalize()} post was {days_since} days ago "
                            f"on {last_date_str}. Consistent posting helps maintain audience engagement."
                        ),
                        "suggested_action": (
                            f"1. Draft a new {platform.capitalize()} post about recent work\n"
                            f"2. Share industry insights or tips\n"
                            f"3. Post about a recent project or achievement"
                        ),
                        "data": {"platform": platform, "last_post": last_date_str, "days_since": days_since}
                    })
            except (ValueError, TypeError):
                pass  # Skip if date parsing fails
        else:
            # Never posted on this platform
            triggers.append({
                "type": "content_gap",
                "severity": "low",
                "title": f"No {platform.capitalize()} posts found",
                "description": (
                    f"No posting activity detected for {platform.capitalize()}. "
                    f"Consider starting a presence on this platform."
                ),
                "suggested_action": f"1. Create an introductory post for {platform.capitalize()}",
                "data": {"platform": platform, "last_post": None, "days_since": None}
            })

    # ── Trigger 6: Negative Profit ──
    if current_odoo["available"]:
        net = current_odoo["net_profit"]
        if net < 0 and current_odoo["revenue"] > 0:
            triggers.append({
                "type": "negative_profit",
                "severity": "high",
                "title": f"Negative profit this week: ${net:,.2f}",
                "description": (
                    f"Expenses (${current_odoo['expenses']:,.2f}) exceed revenue "
                    f"(${current_odoo['revenue']:,.2f}) by ${abs(net):,.2f}. "
                    f"Immediate attention needed."
                ),
                "suggested_action": (
                    "1. Review and categorize all expenses\n"
                    "2. Follow up on unpaid invoices\n"
                    "3. Consider pausing discretionary spending\n"
                    "4. Flag prominently in weekly CEO briefing"
                ),
                "data": {"revenue": current_odoo["revenue"], "expenses": current_odoo["expenses"], "net": net}
            })

    return triggers


# ─────────────────────────────────────────────────────────────
# Task File Creation
# ─────────────────────────────────────────────────────────────

def _create_task_file(trigger: Dict) -> Optional[Path]:
    """
    Create a task file in /Needs_Action for a cross-domain trigger.
    Uses a dedup key to avoid creating duplicate tasks.
    """
    NEEDS_ACTION.mkdir(parents=True, exist_ok=True)

    # Dedup: check if a similar task already exists
    dedup_key = f"crossdomain_{trigger['type']}_{datetime.now().strftime('%Y%m%d')}"
    existing = list(NEEDS_ACTION.glob(f"*{trigger['type']}*.md"))
    if existing:
        logger.info(f"[CROSS_DOMAIN] Skipping duplicate trigger: {trigger['type']}")
        return None

    severity_emoji = {"high": "HIGH", "medium": "MEDIUM", "low": "LOW"}
    severity = severity_emoji.get(trigger["severity"], "INFO")

    task_content = f'''---
type: cross_domain_trigger
trigger: {trigger["type"]}
severity: {trigger["severity"]}
created: {datetime.now().isoformat()}
dedup_key: {dedup_key}
---

# Cross-Domain Alert: {trigger["title"]}

## Severity: {severity}

## Description
{trigger["description"]}

## Suggested Actions
{trigger["suggested_action"]}

## Data
```json
{json.dumps(trigger.get("data", {}), indent=2, default=str)}
```

## Source
This alert was generated by the Cross-Domain Intelligence Engine.
It connects business data (Odoo accounting) with social media metrics
to detect patterns that require attention.
'''

    filename = f"crossdomain_{trigger['type']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    task_file = NEEDS_ACTION / filename
    task_file.write_text(task_content, encoding='utf-8')
    logger.info(f"[CROSS_DOMAIN] Created task: {filename} ({trigger['type']})")
    _audit_log("TRIGGER_FIRED", f"type={trigger['type']} severity={trigger['severity']} file={filename}")

    return task_file


# ─────────────────────────────────────────────────────────────
# Dashboard Update
# ─────────────────────────────────────────────────────────────

def _update_dashboard_insights(triggers: List[Dict], odoo: Dict, social: Dict):
    """Update Dashboard.md with cross-domain insights section."""
    dashboard = VAULT_PATH / "Dashboard.md"
    if not dashboard.exists():
        return

    try:
        content = dashboard.read_text(encoding='utf-8')
        now = datetime.now().strftime('%Y-%m-%d %H:%M')

        insights_section = f"\n## Cross-Domain Insights (Updated: {now})\n"

        # Business snapshot
        if odoo["available"]:
            insights_section += f"- Weekly Revenue: ${odoo['revenue']:,.2f} ({odoo['invoice_count']} invoices)\n"
            insights_section += f"- Weekly Expenses: ${odoo['expenses']:,.2f} ({odoo['bill_count']} bills)\n"
            insights_section += f"- Net Profit: ${odoo['net_profit']:,.2f}\n"

        # Social snapshot
        if social["available"]:
            insights_section += f"- Twitter Engagement: avg {social['avg_engagement']}/tweet ({social['tweets_analyzed']} tweets)\n"
            insights_section += f"- Twitter Views: {social['total_views']} total\n"

        # Active triggers
        if triggers:
            insights_section += f"- Active Alerts: {len(triggers)}\n"
            for t in triggers:
                insights_section += f"  - [{t['severity'].upper()}] {t['title']}\n"
        else:
            insights_section += f"- Active Alerts: None - all clear\n"

        # Replace existing section or append
        if "## Cross-Domain Insights" in content:
            # Remove old section
            lines = content.split('\n')
            new_lines = []
            skip = False
            for line in lines:
                if line.startswith("## Cross-Domain Insights"):
                    skip = True
                    continue
                if skip and line.startswith("## "):
                    skip = False
                if not skip:
                    new_lines.append(line)
            content = '\n'.join(new_lines)

        content += insights_section
        dashboard.write_text(content, encoding='utf-8')

    except Exception as e:
        logger.warning(f"Could not update dashboard insights: {e}")


# ─────────────────────────────────────────────────────────────
# Main Entry Point
# ─────────────────────────────────────────────────────────────

def run_cross_domain_analysis() -> Dict:
    """
    Main function called by orchestrator on each cycle.
    Returns a summary dict of what was detected and created.
    """
    logger.info("[CROSS_DOMAIN] Starting cross-domain analysis...")
    _audit_log("ANALYSIS_START", "Running cross-domain checks")

    summary = {
        "timestamp": datetime.now().isoformat(),
        "odoo_available": False,
        "social_available": False,
        "triggers_detected": 0,
        "tasks_created": 0,
        "triggers": [],
    }

    # 1. Collect data
    prev_snapshot = _load_snapshot()
    current_odoo = _fetch_odoo_data("week")
    previous_odoo = _fetch_odoo_previous_period()
    social = _fetch_social_engagement()
    last_posts = _get_last_post_dates()

    summary["odoo_available"] = current_odoo["available"]
    summary["social_available"] = social["available"]

    if current_odoo["error"]:
        logger.info(f"[CROSS_DOMAIN] Odoo: {current_odoo['error']}")
    if not social["available"]:
        logger.info("[CROSS_DOMAIN] No social engagement data available")

    # 2. Detect triggers
    triggers = _detect_triggers(current_odoo, previous_odoo, social, last_posts, prev_snapshot)
    summary["triggers_detected"] = len(triggers)
    summary["triggers"] = [{"type": t["type"], "severity": t["severity"], "title": t["title"]} for t in triggers]

    if triggers:
        logger.info(f"[CROSS_DOMAIN] {len(triggers)} trigger(s) detected:")
        for t in triggers:
            logger.info(f"  [{t['severity'].upper()}] {t['title']}")
    else:
        logger.info("[CROSS_DOMAIN] No triggers detected - all clear")

    # 3. Create task files for triggers
    tasks_created = 0
    for trigger in triggers:
        task_file = _create_task_file(trigger)
        if task_file:
            tasks_created += 1
    summary["tasks_created"] = tasks_created

    # 4. Update dashboard
    _update_dashboard_insights(triggers, current_odoo, social)

    # 5. Save snapshot for next comparison
    new_snapshot = {
        "revenue": current_odoo["revenue"],
        "expenses": current_odoo["expenses"],
        "net_profit": current_odoo["net_profit"],
        "avg_engagement": social["avg_engagement"],
        "last_revenue_milestone": (
            int(current_odoo["revenue"] / THRESHOLDS["revenue_milestone_step"]) * THRESHOLDS["revenue_milestone_step"]
            if current_odoo["available"] and THRESHOLDS["revenue_milestone_step"] > 0
            else prev_snapshot.get("last_revenue_milestone", 0)
        ),
    }
    _save_snapshot(new_snapshot)

    _audit_log("ANALYSIS_COMPLETE",
               f"triggers={len(triggers)} tasks_created={tasks_created} "
               f"odoo={'yes' if current_odoo['available'] else 'no'} "
               f"social={'yes' if social['available'] else 'no'}")

    logger.info(f"[CROSS_DOMAIN] Analysis complete. Triggers: {len(triggers)}, Tasks created: {tasks_created}")
    return summary


# ─────────────────────────────────────────────────────────────
# Standalone Mode (for testing)
# ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s | %(levelname)s | %(message)s',
        handlers=[logging.StreamHandler(sys.stdout)]
    )

    print("\n" + "=" * 60)
    print("Cross-Domain Intelligence Engine - Manual Run")
    print("=" * 60 + "\n")

    result = run_cross_domain_analysis()

    print(f"\nResults:")
    print(f"  Odoo available: {result['odoo_available']}")
    print(f"  Social data available: {result['social_available']}")
    print(f"  Triggers detected: {result['triggers_detected']}")
    print(f"  Tasks created: {result['tasks_created']}")

    if result["triggers"]:
        print(f"\n  Triggers:")
        for t in result["triggers"]:
            print(f"    [{t['severity'].upper()}] {t['title']}")

    print()
