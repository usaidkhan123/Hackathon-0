"""
ceo_briefing.py - Weekly CEO Briefing Generator (Step 9)

RESPONSIBILITIES:
- Pulls accounting data from Odoo (revenue, expenses, net profit)
- Pulls social media engagement stats (Twitter analytics)
- Counts posting activity per platform (LinkedIn, Twitter, Facebook, Instagram)
- Counts completed tasks from /Done folder
- Reads audit log for system activity summary
- Compares with previous week's briefing for trends
- Generates comprehensive CEO report at /Reports/CEO_Weekly_Report_YYYY-MM-DD.md

BOUNDARIES (must NOT do):
- Modify any data source
- Execute any actions
- Approve or reject tasks

SCHEDULE:
- Runs weekly (orchestrator checks day-of-week)
- Can also be run manually: python ceo_briefing.py
"""

import json
import logging
import sys
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from collections import Counter

# ─────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).parent
VAULT_PATH = PROJECT_ROOT / "AI_Employee_Vault"
REPORTS_PATH = VAULT_PATH / "Reports"
LOG_PATH = VAULT_PATH / "Logs"
STATE_DIR = VAULT_PATH / ".state"
DONE_PATH = VAULT_PATH / "Done"

LINKEDIN_POSTED = VAULT_PATH / "LinkedIn" / "Posted"
TWITTER_POSTED = VAULT_PATH / "Twitter" / "Posted"
FACEBOOK_POSTED = VAULT_PATH / "Facebook" / "Posted"
INSTAGRAM_POSTED = VAULT_PATH / "Instagram" / "Posted"

logger = logging.getLogger("ceo_briefing")


def _audit_log(action: str, details: str):
    """Write to unified audit log."""
    audit_file = LOG_PATH / "audit.log"
    LOG_PATH.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with open(audit_file, 'a', encoding='utf-8') as f:
        f.write(f"[{timestamp}] CEO_BRIEFING | {action} | {details}\n")


# ─────────────────────────────────────────────────────────────
# Data Collection: Odoo Accounting
# ─────────────────────────────────────────────────────────────

def _fetch_accounting_data() -> Dict:
    """
    Pull accounting data from Odoo for current week and previous week.
    Returns structured dict with revenue, expenses, top customers, top vendors.
    """
    result = {
        "available": False,
        "current_week": {"revenue": 0, "expenses": 0, "net_profit": 0, "invoice_count": 0, "bill_count": 0},
        "previous_week": {"revenue": 0, "expenses": 0, "net_profit": 0, "invoice_count": 0, "bill_count": 0},
        "top_customers": [],
        "top_vendors": [],
        "revenue_change_pct": 0,
        "expense_change_pct": 0,
        "error": None,
    }

    try:
        sys.path.insert(0, str(PROJECT_ROOT))
        from odoo_mcp_server import _execute

        now = datetime.now()
        week_start = (now - timedelta(days=7)).strftime('%Y-%m-%d')
        prev_week_start = (now - timedelta(days=14)).strftime('%Y-%m-%d')

        # Current week revenue
        invoices = _execute(
            'account.move', 'search_read',
            [[['move_type', '=', 'out_invoice'], ['state', '=', 'posted'], ['invoice_date', '>=', week_start]]],
            {'fields': ['amount_total', 'partner_id', 'invoice_date']}
        )
        curr_rev = sum(inv['amount_total'] for inv in invoices)
        result["current_week"]["revenue"] = curr_rev
        result["current_week"]["invoice_count"] = len(invoices)

        # Customer breakdown
        customer_totals = {}
        for inv in invoices:
            name = inv['partner_id'][1] if inv['partner_id'] else 'Unknown'
            customer_totals[name] = customer_totals.get(name, 0) + inv['amount_total']
        result["top_customers"] = sorted(customer_totals.items(), key=lambda x: -x[1])[:5]

        # Current week expenses
        bills = _execute(
            'account.move', 'search_read',
            [[['move_type', '=', 'in_invoice'], ['state', '=', 'posted'], ['invoice_date', '>=', week_start]]],
            {'fields': ['amount_total', 'partner_id']}
        )
        curr_exp = sum(b['amount_total'] for b in bills)
        result["current_week"]["expenses"] = curr_exp
        result["current_week"]["bill_count"] = len(bills)
        result["current_week"]["net_profit"] = curr_rev - curr_exp

        # Vendor breakdown
        vendor_totals = {}
        for b in bills:
            name = b['partner_id'][1] if b['partner_id'] else 'Unknown'
            vendor_totals[name] = vendor_totals.get(name, 0) + b['amount_total']
        result["top_vendors"] = sorted(vendor_totals.items(), key=lambda x: -x[1])[:5]

        # Previous week revenue
        prev_invoices = _execute(
            'account.move', 'search_read',
            [[['move_type', '=', 'out_invoice'], ['state', '=', 'posted'],
              ['invoice_date', '>=', prev_week_start], ['invoice_date', '<', week_start]]],
            {'fields': ['amount_total']}
        )
        prev_rev = sum(inv['amount_total'] for inv in prev_invoices)
        result["previous_week"]["revenue"] = prev_rev
        result["previous_week"]["invoice_count"] = len(prev_invoices)

        # Previous week expenses
        prev_bills = _execute(
            'account.move', 'search_read',
            [[['move_type', '=', 'in_invoice'], ['state', '=', 'posted'],
              ['invoice_date', '>=', prev_week_start], ['invoice_date', '<', week_start]]],
            {'fields': ['amount_total']}
        )
        prev_exp = sum(b['amount_total'] for b in prev_bills)
        result["previous_week"]["expenses"] = prev_exp
        result["previous_week"]["bill_count"] = len(prev_bills)
        result["previous_week"]["net_profit"] = prev_rev - prev_exp

        # Week-over-week changes
        if prev_rev > 0:
            result["revenue_change_pct"] = ((curr_rev - prev_rev) / prev_rev) * 100
        if prev_exp > 0:
            result["expense_change_pct"] = ((curr_exp - prev_exp) / prev_exp) * 100

        result["available"] = True

    except ImportError:
        result["error"] = "odoo_mcp_server not available"
    except ConnectionError as e:
        result["error"] = f"Odoo not configured: {e}"
    except Exception as e:
        result["error"] = f"Odoo error: {e}"

    return result


# ─────────────────────────────────────────────────────────────
# Data Collection: Social Media
# ─────────────────────────────────────────────────────────────

def _count_posts_this_week(folder: Path) -> Tuple[int, List[str]]:
    """Count posts made this week in a Posted folder. Returns (count, filenames)."""
    if not folder.exists():
        return 0, []

    now = datetime.now()
    week_ago = now - timedelta(days=7)
    count = 0
    names = []

    for f in folder.glob("*.md"):
        try:
            mtime = datetime.fromtimestamp(f.stat().st_mtime)
            if mtime >= week_ago:
                count += 1
                names.append(f.name)
        except Exception:
            pass

    return count, names


def _fetch_social_stats() -> Dict:
    """Collect social media posting stats and engagement data."""
    result = {
        "linkedin": {"posts_this_week": 0, "total_posts": 0, "post_names": []},
        "twitter": {"posts_this_week": 0, "total_posts": 0, "post_names": []},
        "facebook": {"posts_this_week": 0, "total_posts": 0, "post_names": []},
        "instagram": {"posts_this_week": 0, "total_posts": 0, "post_names": []},
        "engagement": {
            "available": False,
            "total_likes": 0,
            "total_retweets": 0,
            "total_views": 0,
            "avg_engagement": 0.0,
            "tweets_analyzed": 0,
        },
        "total_posts_this_week": 0,
        "total_posts_all_time": 0,
    }

    # Count per platform
    for platform, folder in [
        ("linkedin", LINKEDIN_POSTED),
        ("twitter", TWITTER_POSTED),
        ("facebook", FACEBOOK_POSTED),
        ("instagram", INSTAGRAM_POSTED),
    ]:
        weekly, names = _count_posts_this_week(folder)
        total = len(list(folder.glob("*.md"))) if folder.exists() else 0
        result[platform]["posts_this_week"] = weekly
        result[platform]["total_posts"] = total
        result[platform]["post_names"] = names
        result["total_posts_this_week"] += weekly
        result["total_posts_all_time"] += total

    # Twitter engagement from latest report
    try:
        REPORTS_PATH.mkdir(parents=True, exist_ok=True)
        reports = sorted(REPORTS_PATH.glob("Twitter_Analytics_*.md"), reverse=True)
        if reports:
            content = reports[0].read_text(encoding='utf-8')
            eng = result["engagement"]
            for line in content.split('\n'):
                if "Total Likes:" in line:
                    try:
                        eng["total_likes"] = int(line.split(":")[-1].strip().replace("**", ""))
                    except ValueError:
                        pass
                elif "Total Retweets:" in line:
                    try:
                        eng["total_retweets"] = int(line.split(":")[-1].strip().replace("**", ""))
                    except ValueError:
                        pass
                elif "Avg Engagement/Tweet:" in line:
                    try:
                        eng["avg_engagement"] = float(line.split(":")[-1].strip().replace("**", ""))
                    except ValueError:
                        pass
                elif "Tweets Analyzed:" in line and "**" in line:
                    try:
                        eng["tweets_analyzed"] = int(line.split(":")[-1].strip().replace("**", ""))
                    except ValueError:
                        pass

            # Views from table
            total_views = 0
            for line in content.split('\n'):
                if line.startswith('|') and '|' in line:
                    parts = [p.strip() for p in line.split('|')]
                    if len(parts) >= 7:
                        try:
                            total_views += int(parts[6])
                        except (ValueError, IndexError):
                            pass
            eng["total_views"] = total_views
            eng["available"] = True
    except Exception as e:
        logger.warning(f"Could not read Twitter analytics: {e}")

    return result


# ─────────────────────────────────────────────────────────────
# Data Collection: Tasks & System
# ─────────────────────────────────────────────────────────────

def _fetch_completed_tasks() -> Dict:
    """Count completed tasks this week from Done/ folder."""
    result = {"count": 0, "tasks": []}

    if not DONE_PATH.exists():
        return result

    now = datetime.now()
    week_ago = now - timedelta(days=7)

    for f in DONE_PATH.glob("*.md"):
        try:
            mtime = datetime.fromtimestamp(f.stat().st_mtime)
            if mtime >= week_ago:
                result["count"] += 1
                result["tasks"].append(f.name)
        except Exception:
            pass

    return result


def _fetch_system_health() -> Dict:
    """Read audit log to get system activity summary for this week."""
    result = {
        "total_events": 0,
        "errors": 0,
        "actions_by_type": {},
        "uptime_events": 0,
    }

    audit_file = LOG_PATH / "audit.log"
    if not audit_file.exists():
        return result

    try:
        now = datetime.now()
        week_ago = now - timedelta(days=7)

        for line in audit_file.read_text(encoding='utf-8').split('\n'):
            if not line.strip():
                continue
            try:
                # Parse: [2026-02-15 02:32:47] COMPONENT | ACTION | details
                ts_str = line[1:20]
                ts = datetime.strptime(ts_str, '%Y-%m-%d %H:%M:%S')
                if ts < week_ago:
                    continue

                result["total_events"] += 1

                parts = line[22:].split('|')
                if len(parts) >= 2:
                    action = parts[1].strip()
                    result["actions_by_type"][action] = result["actions_by_type"].get(action, 0) + 1

                    if "FAILED" in action or "ERROR" in action:
                        result["errors"] += 1
                    if "SYSTEM_START" in action:
                        result["uptime_events"] += 1

            except (ValueError, IndexError):
                pass

    except Exception as e:
        logger.warning(f"Could not parse audit log: {e}")

    return result


def _load_previous_briefing() -> Optional[Dict]:
    """Load the previous week's briefing snapshot for comparison."""
    snapshot_file = STATE_DIR / "ceo_briefing_last.json"
    if snapshot_file.exists():
        try:
            return json.loads(snapshot_file.read_text(encoding='utf-8'))
        except Exception:
            pass
    return None


def _save_briefing_snapshot(data: Dict):
    """Save current briefing data as snapshot for next week's comparison."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    snapshot_file = STATE_DIR / "ceo_briefing_last.json"
    snapshot_file.write_text(json.dumps(data, indent=2, default=str), encoding='utf-8')


# ─────────────────────────────────────────────────────────────
# Report Generation
# ─────────────────────────────────────────────────────────────

def _trend_arrow(current: float, previous: float) -> str:
    """Return a text trend indicator."""
    if previous == 0:
        return "NEW"
    change = ((current - previous) / previous) * 100
    if change > 5:
        return f"+{change:.0f}% UP"
    elif change < -5:
        return f"{change:.0f}% DOWN"
    else:
        return f"{change:+.0f}% FLAT"


def generate_ceo_briefing() -> str:
    """
    Main function: generates the weekly CEO briefing report.
    Returns the file path of the generated report.
    """
    logger.info("[CEO_BRIEFING] Generating weekly CEO briefing...")
    _audit_log("GENERATE_START", "Starting weekly CEO briefing generation")

    now = datetime.now()
    date_str = now.strftime('%Y-%m-%d')
    week_start = (now - timedelta(days=7)).strftime('%Y-%m-%d')

    # Collect all data
    accounting = _fetch_accounting_data()
    social = _fetch_social_stats()
    tasks = _fetch_completed_tasks()
    system = _fetch_system_health()
    prev_briefing = _load_previous_briefing()

    # ── Build Report ──
    report = f"""---
type: ceo_weekly_briefing
generated: {now.isoformat()}
period: {week_start} to {date_str}
---

# Weekly CEO Briefing
**Period:** {week_start} to {date_str}
**Generated:** {now.strftime('%Y-%m-%d %H:%M')}

---

## Executive Summary

"""

    # Financial summary
    if accounting["available"]:
        cw = accounting["current_week"]
        pw = accounting["previous_week"]
        margin = (cw["net_profit"] / cw["revenue"] * 100) if cw["revenue"] > 0 else 0

        rev_trend = _trend_arrow(cw["revenue"], pw["revenue"])
        exp_trend = _trend_arrow(cw["expenses"], pw["expenses"])

        health = "HEALTHY"
        if cw["net_profit"] < 0:
            health = "ATTENTION NEEDED"
        elif margin < 10:
            health = "MONITOR"

        report += f"""| Metric | This Week | Last Week | Trend |
|--------|-----------|-----------|-------|
| Revenue | ${cw['revenue']:,.2f} | ${pw['revenue']:,.2f} | {rev_trend} |
| Expenses | ${cw['expenses']:,.2f} | ${pw['expenses']:,.2f} | {exp_trend} |
| Net Profit | ${cw['net_profit']:,.2f} | ${pw['net_profit']:,.2f} | {'PROFIT' if cw['net_profit'] >= 0 else 'LOSS'} |
| Profit Margin | {margin:.1f}% | | |
| Invoices | {cw['invoice_count']} | {pw['invoice_count']} | |
| Bills | {cw['bill_count']} | {pw['bill_count']} | |

**Financial Health: {health}**

"""
    else:
        report += f"*Accounting data unavailable: {accounting.get('error', 'unknown')}*\n\n"

    # ── Financial Details ──
    report += "---\n\n## Financial Details\n\n"

    if accounting["available"] and accounting["top_customers"]:
        report += "### Top Customers (by Revenue)\n"
        report += "| Customer | Revenue |\n|----------|--------|\n"
        for name, amount in accounting["top_customers"]:
            report += f"| {name} | ${amount:,.2f} |\n"
        report += "\n"

    if accounting["available"] and accounting["top_vendors"]:
        report += "### Top Expenses (by Vendor)\n"
        report += "| Vendor | Amount |\n|--------|--------|\n"
        for name, amount in accounting["top_vendors"]:
            report += f"| {name} | ${amount:,.2f} |\n"
        report += "\n"

    # ── Social Media Performance ──
    report += "---\n\n## Social Media Performance\n\n"

    # Posting activity table
    prev_total = prev_briefing.get("total_posts_this_week", 0) if prev_briefing else 0
    posts_trend = _trend_arrow(social["total_posts_this_week"], prev_total) if prev_briefing else "N/A"

    report += f"""### Posting Activity
| Platform | Posts This Week | Total All Time |
|----------|----------------|----------------|
| LinkedIn | {social['linkedin']['posts_this_week']} | {social['linkedin']['total_posts']} |
| Twitter/X | {social['twitter']['posts_this_week']} | {social['twitter']['total_posts']} |
| Facebook | {social['facebook']['posts_this_week']} | {social['facebook']['total_posts']} |
| Instagram | {social['instagram']['posts_this_week']} | {social['instagram']['total_posts']} |
| **Total** | **{social['total_posts_this_week']}** | **{social['total_posts_all_time']}** |

**Posting Trend vs Last Week: {posts_trend}**

"""

    # Engagement
    if social["engagement"]["available"]:
        eng = social["engagement"]
        report += f"""### Twitter/X Engagement
| Metric | Value |
|--------|-------|
| Tweets Analyzed | {eng['tweets_analyzed']} |
| Total Likes | {eng['total_likes']} |
| Total Retweets | {eng['total_retweets']} |
| Total Views | {eng['total_views']} |
| Avg Engagement/Tweet | {eng['avg_engagement']:.1f} |

"""
        if eng["avg_engagement"] < 2.0 and eng["tweets_analyzed"] > 0:
            report += "**Note:** Engagement is below target (2.0/tweet). Consider reviewing content strategy.\n\n"
    else:
        report += "*Twitter engagement data not available. Run analytics to generate.*\n\n"

    # ── Task Completion ──
    report += "---\n\n## Task Completion\n\n"

    prev_tasks = prev_briefing.get("tasks_completed", 0) if prev_briefing else 0
    task_trend = _trend_arrow(tasks["count"], prev_tasks) if prev_briefing else "N/A"

    report += f"- **Tasks completed this week:** {tasks['count']} (Trend: {task_trend})\n"
    if tasks["tasks"]:
        report += "- Completed tasks:\n"
        for t in tasks["tasks"][:10]:
            report += f"  - {t}\n"
    report += "\n"

    # ── System Health ──
    report += "---\n\n## System Health\n\n"

    error_rate = (system["errors"] / system["total_events"] * 100) if system["total_events"] > 0 else 0
    system_status = "OPERATIONAL"
    if error_rate > 20:
        system_status = "DEGRADED"
    elif error_rate > 5:
        system_status = "MINOR ISSUES"

    report += f"""| Metric | Value |
|--------|-------|
| System Status | {system_status} |
| Total Events | {system['total_events']} |
| Errors/Failures | {system['errors']} |
| Error Rate | {error_rate:.1f}% |
| System Starts | {system['uptime_events']} |

"""

    if system["actions_by_type"]:
        report += "### Activity Breakdown\n"
        report += "| Action | Count |\n|--------|-------|\n"
        for action, count in sorted(system["actions_by_type"].items(), key=lambda x: -x[1])[:10]:
            report += f"| {action} | {count} |\n"
        report += "\n"

    # ── Cross-Domain Insights ──
    report += "---\n\n## Cross-Domain Insights\n\n"

    snapshot_file = STATE_DIR / "cross_domain_snapshot.json"
    if snapshot_file.exists():
        try:
            cd_data = json.loads(snapshot_file.read_text(encoding='utf-8'))
            report += f"- Latest cross-domain analysis: {cd_data.get('saved_at', 'N/A')}\n"
            report += f"- Revenue snapshot: ${cd_data.get('revenue', 0):,.2f}\n"
            report += f"- Expenses snapshot: ${cd_data.get('expenses', 0):,.2f}\n"
            report += f"- Net Profit snapshot: ${cd_data.get('net_profit', 0):,.2f}\n"
            report += f"- Social engagement avg: {cd_data.get('avg_engagement', 0):.1f}/tweet\n"
        except Exception:
            report += "*Cross-domain snapshot not available.*\n"
    else:
        report += "*No cross-domain analysis has been run yet.*\n"

    report += "\n"

    # ── Recommendations ──
    report += "---\n\n## Recommendations\n\n"

    recommendations = []

    if accounting["available"]:
        cw = accounting["current_week"]
        if cw["net_profit"] < 0:
            recommendations.append("URGENT: Review expenses - currently operating at a loss this week.")
        if accounting["revenue_change_pct"] < -20:
            recommendations.append(f"Revenue declined {abs(accounting['revenue_change_pct']):.0f}% - consider increasing outreach and client follow-ups.")
        if accounting["expense_change_pct"] > 30:
            recommendations.append(f"Expenses spiked {accounting['expense_change_pct']:.0f}% - review vendor bills for anomalies.")
        if cw["invoice_count"] == 0:
            recommendations.append("No invoices this week - follow up on pending work and billing.")

    if social["total_posts_this_week"] == 0:
        recommendations.append("No social media posts this week - resume posting to maintain audience engagement.")
    elif social["total_posts_this_week"] < 3:
        recommendations.append(f"Only {social['total_posts_this_week']} post(s) this week - aim for at least 3-5 per week across platforms.")

    if social["engagement"]["available"] and social["engagement"]["avg_engagement"] < 2.0:
        recommendations.append("Twitter engagement is below target - try questions, polls, or threads to boost interaction.")

    if error_rate > 10:
        recommendations.append(f"System error rate is {error_rate:.0f}% - review logs for recurring issues.")

    if not recommendations:
        recommendations.append("All metrics look healthy. Keep up the good work!")

    for i, rec in enumerate(recommendations, 1):
        report += f"{i}. {rec}\n"

    report += f"""
---

*This report was auto-generated by the AI Employee system.*
*Next briefing scheduled for: {(now + timedelta(days=7)).strftime('%Y-%m-%d')}*
"""

    # ── Save Report ──
    REPORTS_PATH.mkdir(parents=True, exist_ok=True)
    report_file = REPORTS_PATH / f"CEO_Weekly_Report_{date_str}.md"
    report_file.write_text(report, encoding='utf-8')

    logger.info(f"[CEO_BRIEFING] Report saved: {report_file.name}")

    # Save snapshot for next week's comparison
    snapshot = {
        "date": date_str,
        "revenue": accounting["current_week"]["revenue"] if accounting["available"] else 0,
        "expenses": accounting["current_week"]["expenses"] if accounting["available"] else 0,
        "net_profit": accounting["current_week"]["net_profit"] if accounting["available"] else 0,
        "total_posts_this_week": social["total_posts_this_week"],
        "tasks_completed": tasks["count"],
        "system_errors": system["errors"],
    }
    _save_briefing_snapshot(snapshot)

    _audit_log("GENERATE_COMPLETE", f"file={report_file.name} revenue=${snapshot['revenue']:,.2f} posts={snapshot['total_posts_this_week']}")

    return str(report_file)


# ─────────────────────────────────────────────────────────────
# Standalone Mode
# ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s | %(levelname)s | %(message)s',
        handlers=[logging.StreamHandler(sys.stdout)]
    )

    print("\n" + "=" * 60)
    print("Weekly CEO Briefing Generator")
    print("=" * 60 + "\n")

    report_path = generate_ceo_briefing()

    print(f"\nReport generated: {report_path}")
    print()
