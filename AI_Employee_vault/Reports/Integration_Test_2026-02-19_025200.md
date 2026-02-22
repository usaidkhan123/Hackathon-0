---
type: integration_test
generated: 2026-02-19T02:52:00.788759
passed: 138
failed: 0
warnings: 0
---

# Integration Test Report — 2026-02-19 02:52

**Pass rate: 100.0%** (138/138 passed, 0 failed, 0 warnings)

## Results

| Status | Test | Detail |
|--------|------|--------|
| PASS | Core folder: Needs_Action/ |  |
| PASS | Core folder: Plans/ |  |
| PASS | Core folder: Pending_Approval/ |  |
| PASS | Core folder: Approved/ |  |
| PASS | Core folder: Done/ |  |
| PASS | Core folder: Failed/ |  |
| PASS | Core folder: Logs/ |  |
| PASS | Core folder: Reports/ |  |
| PASS | LinkedIn/Approved/ |  |
| PASS | LinkedIn/Posted/ |  |
| PASS | Twitter/Approved/ |  |
| PASS | Twitter/Posted/ |  |
| PASS | Facebook/Approved/ |  |
| PASS | Facebook/Posted/ |  |
| PASS | Instagram/Approved/ |  |
| PASS | Instagram/Posted/ |  |
| PASS | Gmail/Inbox/ |  |
| PASS | Gmail/Plans/ |  |
| PASS | Gmail/Pending_Approval/ |  |
| PASS | Gmail/Approved/ |  |
| PASS | Gmail/Sent/ |  |
| PASS | Gmail/Failed/ |  |
| PASS | State directory .state/ |  |
| PASS | Dashboard.md exists |  |
| PASS | Company_Handbook.md exists |  |
| PASS | odoo_config.json exists |  |
| PASS | Config has url |  |
| PASS | Config has db |  |
| PASS | Config has username |  |
| PASS | Odoo XML-RPC connection | uid=2 |
| PASS | Read revenue (posted invoices) | $148,747.00 from 5 invoices |
| PASS | Read expenses (posted bills) | $17,940.00 from 5 bills |
| PASS | List customers | 5 found |
| PASS | Odoo MCP server imports |  |
| PASS | MCP tool: odoo_setup |  |
| PASS | MCP tool: list_customers |  |
| PASS | MCP tool: create_customer |  |
| PASS | MCP tool: create_invoice |  |
| PASS | MCP tool: confirm_invoice |  |
| PASS | MCP tool: list_invoices |  |
| PASS | MCP tool: read_revenue |  |
| PASS | MCP tool: read_expenses |  |
| PASS | MCP tool: generate_financial_report |  |
| PASS | audit.log exists |  |
| PASS | Audit log has entries | 37 entries |
| PASS | Audit entries from ORCHESTRATOR | found |
| PASS | Audit entries from CROSS_DOMAIN | found |
| PASS | Audit entries from ODOO | found |
| PASS | Audit entries from SOCIAL | found |
| PASS | Write + read audit entry |  |
| PASS | process_needs_action (empty) |  |
| PASS | process_approved (empty) |  |
| PASS | process_multistep_pending (empty) |  |
| PASS | process_linkedin_approved (empty) |  |
| PASS | process_twitter_approved (empty) |  |
| PASS | process_facebook_approved (empty) |  |
| PASS | process_instagram_approved (empty) |  |
| PASS | Cross-domain Odoo fetch (graceful) | available=True |
| PASS | LinkedIn retry tracking |  |
| PASS | Twitter retry tracking |  |
| PASS | Facebook retry tracking |  |
| PASS | Instagram retry tracking |  |
| PASS | Twitter analytics report exists | Twitter_Analytics_2026-02-15.md |
| PASS | Report has title |  |
| PASS | Report has metrics table |  |
| PASS | Report has engagement data |  |
| PASS | Init 3-step task |  |
| PASS | Current step = 1 |  |
| PASS | Complete step 1 |  |
| PASS | Step 2 approval auto-generated |  |
| PASS | Approval has multistep metadata |  |
| PASS | Approval shows step progress |  |
| PASS | All steps complete |  |
| PASS | Safety limit detection |  |
| PASS | Odoo data fetch | available=True |
| PASS | Social engagement fetch | available=True |
| PASS | Last post dates | 3 platforms with posts |
| PASS | Snapshot save/load |  |
| PASS | Cross-domain analysis runs | triggers=6 tasks=3 |
| PASS | Returns odoo status |  |
| PASS | Returns social status |  |
| PASS | Returns trigger list |  |
| PASS | Cleanup test trigger files | removed 3 |
| PASS | CEO briefing generated |  |
| PASS | Report file exists |  |
| PASS | Has YAML frontmatter |  |
| PASS | Has Executive Summary |  |
| PASS | Has Financial section |  |
| PASS | Has Social Media section |  |
| PASS | Has Task Completion section |  |
| PASS | Has System Health section |  |
| PASS | Has Recommendations |  |
| PASS | Has Cross-Domain section |  |
| PASS | Briefing snapshot saved |  |
| PASS | Gmail/inbox/ exists |  |
| PASS | Gmail/plans/ exists |  |
| PASS | Gmail/pending_approval/ exists |  |
| PASS | Gmail/approved/ exists |  |
| PASS | Gmail/sent/ exists |  |
| PASS | Gmail/failed/ exists |  |
| PASS | Gmail/Inbox has email files | 1 files |
| PASS | Gmail/Sent has completed replies | 3 files |
| PASS | Gmail/Plans has plan files | 1 files |
| PASS | _copy_to_gmail_folder works |  |
| PASS | LinkedIn Posted/ | 9 posts |
| PASS | LinkedIn Approved/ (queue) | 0 pending |
| PASS | Twitter Posted/ | 15 posts |
| PASS | Twitter Approved/ (queue) | 0 pending |
| PASS | Facebook Posted/ | 0 posts |
| PASS | Facebook Approved/ (queue) | 1 pending |
| PASS | Instagram Posted/ | 1 posts |
| PASS | Instagram Approved/ (queue) | 0 pending |
| PASS | Social MCP tools importable |  |
| PASS | Skills defined | 3 skills |
| PASS | Dashboard.md exists |  |
| PASS | Has LinkedIn Activity |  |
| PASS | Has Twitter Activity |  |
| PASS | Has Facebook Activity |  |
| PASS | Has Email Activity |  |
| PASS | Has Cross-Domain Insights |  |
| PASS | Has Recent Actions table |  |
| PASS | Cross-domain has revenue |  |
| PASS | Cross-domain has alerts |  |
| PASS | Has step_tracker |  |
| PASS | Has _crossdomain_interval |  |
| PASS | Has _ceo_briefing_day |  |
| PASS | Method: process_needs_action |  |
| PASS | Method: process_approved |  |
| PASS | Method: process_multistep_pending |  |
| PASS | Method: process_linkedin_approved |  |
| PASS | Method: process_twitter_approved |  |
| PASS | Method: process_facebook_approved |  |
| PASS | Method: process_instagram_approved |  |
| PASS | Method: process_cross_domain |  |
| PASS | Method: process_ceo_briefing |  |
| PASS | Method: _copy_to_gmail_folder |  |
| PASS | Method: generate_ceo_briefing_now |  |
| PASS | Full scheduled pass completes |  |

---
*Generated by test_integration.py (Step 10: Final Integration Test)*