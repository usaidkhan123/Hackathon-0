"""
odoo_mcp_server.py - MCP Server for Odoo Accounting Integration

RESPONSIBILITIES:
- Exposes accounting tools to Claude via MCP
- Connects to Odoo Community via XML-RPC API
- Create/read invoices, revenue, expenses
- Generate financial reports

BOUNDARIES (must NOT do):
- Delete accounting records
- Modify posted/confirmed invoices
- Execute payments without approval

DESIGN:
- Runs as stdio MCP server, managed by Claude Code
- Connects to Odoo at localhost:8069 (default)
- Config stored in odoo_config.json
- All actions logged to /Logs/odoo_mcp_*.log
"""

import os
import sys
import json
import logging
import xmlrpc.client
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, Dict, List

from mcp.server.fastmcp import FastMCP

# ─────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).parent
VAULT_PATH = PROJECT_ROOT / "AI_Employee_vault"
LOG_PATH = VAULT_PATH / "Logs"
REPORTS_PATH = VAULT_PATH / "Reports"
CONFIG_PATH = PROJECT_ROOT / "odoo_config.json"

# ─────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────

LOG_PATH.mkdir(parents=True, exist_ok=True)
REPORTS_PATH.mkdir(parents=True, exist_ok=True)
log_file = LOG_PATH / f"odoo_mcp_{datetime.now().strftime('%Y%m%d')}.log"

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | ODOO_MCP | %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler(sys.stderr)
    ]
)
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────
# MCP Server
# ─────────────────────────────────────────────────────────────

mcp = FastMCP("odoo-accounting")

# ─────────────────────────────────────────────────────────────
# Odoo Connection Helper
# ─────────────────────────────────────────────────────────────

def _load_config() -> dict:
    """Load Odoo connection config from odoo_config.json."""
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(CONFIG_PATH.read_text(encoding='utf-8'))


def _save_config(config: dict):
    """Save Odoo connection config."""
    CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding='utf-8')


def _connect() -> tuple:
    """
    Connect to Odoo via XML-RPC.
    Returns (uid, models_proxy, db, password) or raises error.
    """
    config = _load_config()
    url = config.get('url', 'http://localhost:8069')
    db = config.get('db', '')
    username = config.get('username', '')
    password = config.get('password', '')

    if not db or not username or not password:
        raise ConnectionError(
            "ODOO_NOT_CONFIGURED - Missing db, username, or password. "
            "Run: python odoo_setup.py to configure."
        )

    # Authenticate
    common = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common', allow_none=True)
    uid = common.authenticate(db, username, password, {})

    if not uid:
        raise ConnectionError(
            f"ODOO_AUTH_FAILED - Could not authenticate as '{username}' on database '{db}'. "
            "Check credentials in odoo_config.json."
        )

    # Get models proxy for CRUD operations
    models = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)

    return uid, models, db, password


def _execute(model: str, method: str, args: list, kwargs: dict = None) -> any:
    """Execute an Odoo XML-RPC call."""
    uid, models, db, password = _connect()
    if kwargs is None:
        kwargs = {}
    return models.execute_kw(db, uid, password, model, method, args, kwargs)


def _audit_log(action: str, details: str):
    """Write to unified audit log."""
    audit_file = LOG_PATH / "audit.log"
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with open(audit_file, 'a', encoding='utf-8') as f:
        f.write(f"[{timestamp}] ODOO | {action} | {details}\n")


# ─────────────────────────────────────────────────────────────
# MCP Tools
# ─────────────────────────────────────────────────────────────

@mcp.tool()
async def odoo_setup(url: str, db: str, username: str, password: str) -> str:
    """Configure Odoo connection credentials.

    Args:
        url: Odoo server URL (e.g., http://localhost:8069)
        db: Database name
        username: Odoo username (usually email)
        password: Odoo password or API key
    """
    config = {
        'url': url.rstrip('/'),
        'db': db,
        'username': username,
        'password': password,
        'configured_at': datetime.now().isoformat()
    }

    # Test connection before saving
    try:
        common = xmlrpc.client.ServerProxy(f'{config["url"]}/xmlrpc/2/common', allow_none=True)
        uid = common.authenticate(db, username, password, {})
        if not uid:
            return "ERROR: Authentication failed. Check username/password."
        version = common.version()
        server_version = version.get('server_version', 'unknown')
    except Exception as e:
        return f"ERROR: Could not connect to Odoo at {url}. Error: {e}"

    _save_config(config)
    logger.info(f"Odoo configured: {url} | db={db} | user={username} | version={server_version}")
    _audit_log("SETUP", f"Odoo configured: {url} db={db} user={username}")

    return f"SUCCESS: Connected to Odoo {server_version} at {url} (database: {db}). Config saved."


@mcp.tool()
async def list_customers(limit: int = 20) -> str:
    """List customers (partners) from Odoo.

    Args:
        limit: Maximum number of customers to return (default 20)
    """
    try:
        customers = _execute(
            'res.partner', 'search_read',
            [[['customer_rank', '>', 0]]],
            {'fields': ['id', 'name', 'email', 'phone', 'city', 'country_id'], 'limit': limit}
        )

        if not customers:
            return "No customers found in Odoo."

        lines = [f"Found {len(customers)} customer(s):\n"]
        for c in customers:
            country = c.get('country_id', [False, ''])[1] if c.get('country_id') else ''
            lines.append(
                f"  ID: {c['id']} | {c['name']} | "
                f"Email: {c.get('email', 'N/A')} | "
                f"City: {c.get('city', 'N/A')} | Country: {country}"
            )

        logger.info(f"Listed {len(customers)} customers")
        return '\n'.join(lines)

    except ConnectionError as e:
        return f"ERROR: {e}"
    except Exception as e:
        logger.error(f"list_customers failed: {e}")
        return f"ERROR: {e}"


@mcp.tool()
async def create_customer(name: str, email: str = "", phone: str = "", city: str = "") -> str:
    """Create a new customer in Odoo.

    Args:
        name: Customer name
        email: Customer email address
        phone: Customer phone number
        city: Customer city
    """
    try:
        partner_data = {
            'name': name,
            'customer_rank': 1,
        }
        if email:
            partner_data['email'] = email
        if phone:
            partner_data['phone'] = phone
        if city:
            partner_data['city'] = city

        partner_id = _execute('res.partner', 'create', [partner_data])

        logger.info(f"Created customer: {name} (ID: {partner_id})")
        _audit_log("CREATE_CUSTOMER", f"ID={partner_id} Name={name} Email={email}")

        return f"SUCCESS: Customer '{name}' created with ID: {partner_id}"

    except ConnectionError as e:
        return f"ERROR: {e}"
    except Exception as e:
        logger.error(f"create_customer failed: {e}")
        return f"ERROR: {e}"


@mcp.tool()
async def create_invoice(
    customer_name: str,
    product_name: str,
    quantity: float,
    unit_price: float,
    description: str = ""
) -> str:
    """Create a new draft invoice in Odoo.

    Args:
        customer_name: Name of the customer (must exist in Odoo)
        product_name: Name/description of the product or service
        quantity: Number of units
        unit_price: Price per unit
        description: Optional additional description for the invoice line
    """
    try:
        # Find customer by name
        partner_ids = _execute(
            'res.partner', 'search',
            [[['name', 'ilike', customer_name], ['customer_rank', '>', 0]]]
        )
        if not partner_ids:
            return f"ERROR: Customer '{customer_name}' not found. Create the customer first."

        partner_id = partner_ids[0]

        # Create invoice
        invoice_data = {
            'move_type': 'out_invoice',
            'partner_id': partner_id,
            'invoice_date': datetime.now().strftime('%Y-%m-%d'),
            'invoice_line_ids': [(0, 0, {
                'name': description or product_name,
                'quantity': quantity,
                'price_unit': unit_price,
            })]
        }

        invoice_id = _execute('account.move', 'create', [invoice_data])

        # Read back the invoice number
        invoice = _execute(
            'account.move', 'read',
            [invoice_id],
            {'fields': ['name', 'amount_total', 'state']}
        )

        total = invoice[0]['amount_total'] if invoice else quantity * unit_price
        inv_name = invoice[0]['name'] if invoice else f'ID-{invoice_id}'

        logger.info(f"Created invoice: {inv_name} | Customer: {customer_name} | Total: ${total}")
        _audit_log("CREATE_INVOICE", f"{inv_name} | Customer={customer_name} | Total=${total}")

        return (
            f"SUCCESS: Invoice created\n"
            f"  Invoice: {inv_name}\n"
            f"  Customer: {customer_name}\n"
            f"  Item: {product_name} x {quantity} @ ${unit_price}\n"
            f"  Total: ${total}\n"
            f"  Status: Draft (needs confirmation)"
        )

    except ConnectionError as e:
        return f"ERROR: {e}"
    except Exception as e:
        logger.error(f"create_invoice failed: {e}")
        return f"ERROR: {e}"


@mcp.tool()
async def confirm_invoice(invoice_id: int) -> str:
    """Confirm/post a draft invoice in Odoo.

    Args:
        invoice_id: The ID of the invoice to confirm
    """
    try:
        # Read current state
        invoice = _execute(
            'account.move', 'read',
            [invoice_id],
            {'fields': ['name', 'state', 'amount_total', 'partner_id']}
        )
        if not invoice:
            return f"ERROR: Invoice ID {invoice_id} not found."

        inv = invoice[0]
        if inv['state'] != 'draft':
            return f"ERROR: Invoice {inv['name']} is already '{inv['state']}'. Only draft invoices can be confirmed."

        # Confirm the invoice
        _execute('account.move', 'action_post', [invoice_id])

        customer = inv['partner_id'][1] if inv['partner_id'] else 'Unknown'
        logger.info(f"Confirmed invoice: {inv['name']} | Total: ${inv['amount_total']}")
        _audit_log("CONFIRM_INVOICE", f"{inv['name']} | Customer={customer} | Total=${inv['amount_total']}")

        return f"SUCCESS: Invoice {inv['name']} confirmed (Total: ${inv['amount_total']})"

    except ConnectionError as e:
        return f"ERROR: {e}"
    except Exception as e:
        logger.error(f"confirm_invoice failed: {e}")
        return f"ERROR: {e}"


@mcp.tool()
async def list_invoices(state: str = "all", limit: int = 20) -> str:
    """List invoices from Odoo.

    Args:
        state: Filter by state - 'draft', 'posted', 'cancel', or 'all' (default: all)
        limit: Maximum number of invoices to return (default 20)
    """
    try:
        domain = [['move_type', '=', 'out_invoice']]
        if state != 'all':
            domain.append(['state', '=', state])

        invoices = _execute(
            'account.move', 'search_read',
            [domain],
            {
                'fields': ['name', 'partner_id', 'invoice_date', 'amount_total', 'amount_residual', 'state'],
                'limit': limit,
                'order': 'invoice_date desc'
            }
        )

        if not invoices:
            return f"No invoices found (filter: {state})."

        lines = [f"Found {len(invoices)} invoice(s) (filter: {state}):\n"]
        total_amount = 0
        for inv in invoices:
            customer = inv['partner_id'][1] if inv['partner_id'] else 'Unknown'
            date = inv.get('invoice_date', 'N/A')
            lines.append(
                f"  {inv['name']} | {date} | {customer} | "
                f"Total: ${inv['amount_total']:.2f} | "
                f"Due: ${inv['amount_residual']:.2f} | "
                f"Status: {inv['state']}"
            )
            total_amount += inv['amount_total']

        lines.append(f"\nTotal value: ${total_amount:.2f}")
        logger.info(f"Listed {len(invoices)} invoices (state={state})")
        return '\n'.join(lines)

    except ConnectionError as e:
        return f"ERROR: {e}"
    except Exception as e:
        logger.error(f"list_invoices failed: {e}")
        return f"ERROR: {e}"


@mcp.tool()
async def read_revenue(period: str = "month") -> str:
    """Read total revenue from confirmed invoices.

    Args:
        period: Time period - 'week', 'month', 'quarter', 'year', or 'all' (default: month)
    """
    try:
        domain = [['move_type', '=', 'out_invoice'], ['state', '=', 'posted']]

        now = datetime.now()
        if period == 'week':
            start = (now - timedelta(days=7)).strftime('%Y-%m-%d')
            domain.append(['invoice_date', '>=', start])
        elif period == 'month':
            start = now.replace(day=1).strftime('%Y-%m-%d')
            domain.append(['invoice_date', '>=', start])
        elif period == 'quarter':
            quarter_month = ((now.month - 1) // 3) * 3 + 1
            start = now.replace(month=quarter_month, day=1).strftime('%Y-%m-%d')
            domain.append(['invoice_date', '>=', start])
        elif period == 'year':
            start = now.replace(month=1, day=1).strftime('%Y-%m-%d')
            domain.append(['invoice_date', '>=', start])

        invoices = _execute(
            'account.move', 'search_read',
            [domain],
            {'fields': ['name', 'partner_id', 'invoice_date', 'amount_total']}
        )

        total_revenue = sum(inv['amount_total'] for inv in invoices)
        count = len(invoices)

        # Breakdown by customer
        customer_totals = {}
        for inv in invoices:
            customer = inv['partner_id'][1] if inv['partner_id'] else 'Unknown'
            customer_totals[customer] = customer_totals.get(customer, 0) + inv['amount_total']

        lines = [
            f"Revenue Report ({period})",
            f"{'=' * 40}",
            f"Total Revenue: ${total_revenue:.2f}",
            f"Invoice Count: {count}",
            f"",
            f"Breakdown by Customer:"
        ]
        for customer, amount in sorted(customer_totals.items(), key=lambda x: -x[1]):
            lines.append(f"  {customer}: ${amount:.2f}")

        logger.info(f"Revenue report: ${total_revenue:.2f} ({period}, {count} invoices)")
        _audit_log("READ_REVENUE", f"Period={period} Total=${total_revenue:.2f} Count={count}")

        return '\n'.join(lines)

    except ConnectionError as e:
        return f"ERROR: {e}"
    except Exception as e:
        logger.error(f"read_revenue failed: {e}")
        return f"ERROR: {e}"


@mcp.tool()
async def read_expenses(period: str = "month") -> str:
    """Read total expenses (vendor bills) from Odoo.

    Args:
        period: Time period - 'week', 'month', 'quarter', 'year', or 'all' (default: month)
    """
    try:
        domain = [['move_type', '=', 'in_invoice'], ['state', '=', 'posted']]

        now = datetime.now()
        if period == 'week':
            start = (now - timedelta(days=7)).strftime('%Y-%m-%d')
            domain.append(['invoice_date', '>=', start])
        elif period == 'month':
            start = now.replace(day=1).strftime('%Y-%m-%d')
            domain.append(['invoice_date', '>=', start])
        elif period == 'quarter':
            quarter_month = ((now.month - 1) // 3) * 3 + 1
            start = now.replace(month=quarter_month, day=1).strftime('%Y-%m-%d')
            domain.append(['invoice_date', '>=', start])
        elif period == 'year':
            start = now.replace(month=1, day=1).strftime('%Y-%m-%d')
            domain.append(['invoice_date', '>=', start])

        bills = _execute(
            'account.move', 'search_read',
            [domain],
            {'fields': ['name', 'partner_id', 'invoice_date', 'amount_total']}
        )

        total_expenses = sum(bill['amount_total'] for bill in bills)
        count = len(bills)

        # Breakdown by vendor
        vendor_totals = {}
        for bill in bills:
            vendor = bill['partner_id'][1] if bill['partner_id'] else 'Unknown'
            vendor_totals[vendor] = vendor_totals.get(vendor, 0) + bill['amount_total']

        lines = [
            f"Expense Report ({period})",
            f"{'=' * 40}",
            f"Total Expenses: ${total_expenses:.2f}",
            f"Bill Count: {count}",
            f"",
            f"Breakdown by Vendor:"
        ]
        for vendor, amount in sorted(vendor_totals.items(), key=lambda x: -x[1]):
            lines.append(f"  {vendor}: ${amount:.2f}")

        logger.info(f"Expense report: ${total_expenses:.2f} ({period}, {count} bills)")
        _audit_log("READ_EXPENSES", f"Period={period} Total=${total_expenses:.2f} Count={count}")

        return '\n'.join(lines)

    except ConnectionError as e:
        return f"ERROR: {e}"
    except Exception as e:
        logger.error(f"read_expenses failed: {e}")
        return f"ERROR: {e}"


@mcp.tool()
async def generate_financial_report(period: str = "month") -> str:
    """Generate a financial summary report with revenue, expenses, and net profit.
    Saves report to /Reports/ folder.

    Args:
        period: Time period - 'week', 'month', 'quarter', 'year' (default: month)
    """
    try:
        # Get revenue
        revenue_domain = [['move_type', '=', 'out_invoice'], ['state', '=', 'posted']]
        expense_domain = [['move_type', '=', 'in_invoice'], ['state', '=', 'posted']]

        now = datetime.now()
        if period == 'week':
            start = (now - timedelta(days=7)).strftime('%Y-%m-%d')
        elif period == 'month':
            start = now.replace(day=1).strftime('%Y-%m-%d')
        elif period == 'quarter':
            quarter_month = ((now.month - 1) // 3) * 3 + 1
            start = now.replace(month=quarter_month, day=1).strftime('%Y-%m-%d')
        elif period == 'year':
            start = now.replace(month=1, day=1).strftime('%Y-%m-%d')
        else:
            start = now.replace(day=1).strftime('%Y-%m-%d')

        revenue_domain.append(['invoice_date', '>=', start])
        expense_domain.append(['invoice_date', '>=', start])

        invoices = _execute(
            'account.move', 'search_read',
            [revenue_domain],
            {'fields': ['name', 'partner_id', 'invoice_date', 'amount_total']}
        )

        bills = _execute(
            'account.move', 'search_read',
            [expense_domain],
            {'fields': ['name', 'partner_id', 'invoice_date', 'amount_total']}
        )

        total_revenue = sum(inv['amount_total'] for inv in invoices)
        total_expenses = sum(bill['amount_total'] for bill in bills)
        net_profit = total_revenue - total_expenses
        margin = (net_profit / total_revenue * 100) if total_revenue > 0 else 0

        # Top customers by revenue
        customer_totals = {}
        for inv in invoices:
            customer = inv['partner_id'][1] if inv['partner_id'] else 'Unknown'
            customer_totals[customer] = customer_totals.get(customer, 0) + inv['amount_total']

        # Top vendors by expense
        vendor_totals = {}
        for bill in bills:
            vendor = bill['partner_id'][1] if bill['partner_id'] else 'Unknown'
            vendor_totals[vendor] = vendor_totals.get(vendor, 0) + bill['amount_total']

        date_str = now.strftime('%Y-%m-%d')
        report_content = f"""---
type: financial_report
period: {period}
generated: {now.isoformat()}
---

# Financial Report — {period.capitalize()} ({date_str})

## Summary
| Metric | Amount |
|--------|--------|
| Revenue | ${total_revenue:,.2f} |
| Expenses | ${total_expenses:,.2f} |
| Net Profit | ${net_profit:,.2f} |
| Profit Margin | {margin:.1f}% |
| Invoices | {len(invoices)} |
| Bills | {len(bills)} |

## Revenue by Customer
"""
        if customer_totals:
            report_content += "| Customer | Revenue |\n|----------|--------|\n"
            for customer, amount in sorted(customer_totals.items(), key=lambda x: -x[1]):
                report_content += f"| {customer} | ${amount:,.2f} |\n"
        else:
            report_content += "No revenue recorded this period.\n"

        report_content += "\n## Expenses by Vendor\n"
        if vendor_totals:
            report_content += "| Vendor | Amount |\n|--------|--------|\n"
            for vendor, amount in sorted(vendor_totals.items(), key=lambda x: -x[1]):
                report_content += f"| {vendor} | ${amount:,.2f} |\n"
        else:
            report_content += "No expenses recorded this period.\n"

        report_content += f"""
## Analysis
- {'Profitable' if net_profit > 0 else 'Loss'} period with {'strong' if margin > 30 else 'moderate' if margin > 10 else 'thin'} margins
- {len(invoices)} invoices generated, {len(bills)} vendor bills recorded
- Top customer: {max(customer_totals, key=customer_totals.get) if customer_totals else 'N/A'}
- Largest expense: {max(vendor_totals, key=vendor_totals.get) if vendor_totals else 'N/A'}
"""

        # Save report
        report_file = REPORTS_PATH / f"Financial_Report_{period}_{date_str}.md"
        report_file.write_text(report_content, encoding='utf-8')

        logger.info(f"Financial report generated: {report_file.name} | Revenue=${total_revenue:.2f} Expenses=${total_expenses:.2f} Net=${net_profit:.2f}")
        _audit_log("FINANCIAL_REPORT", f"Period={period} Revenue=${total_revenue:.2f} Expenses=${total_expenses:.2f} Net=${net_profit:.2f}")

        return (
            f"SUCCESS: Financial report generated\n"
            f"  File: {report_file.name}\n"
            f"  Revenue: ${total_revenue:,.2f}\n"
            f"  Expenses: ${total_expenses:,.2f}\n"
            f"  Net Profit: ${net_profit:,.2f}\n"
            f"  Margin: {margin:.1f}%"
        )

    except ConnectionError as e:
        return f"ERROR: {e}"
    except Exception as e:
        logger.error(f"generate_financial_report failed: {e}")
        return f"ERROR: {e}"


# ─────────────────────────────────────────────────────────────
# Entry Point
# ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logger.info("Odoo MCP Server starting...")
    mcp.run(transport="stdio")
