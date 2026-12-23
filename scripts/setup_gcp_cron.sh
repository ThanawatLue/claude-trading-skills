#!/bin/bash
# Install cron jobs on a GCP VM for automated market scans and signal maintenance.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" &> /dev/null && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

echo "=== TRADING INTELLIGENCE AUTOMATION SETUP ==="
echo "This script configures crontab jobs on this GCP VM."
echo "It runs hourly dashboard scans and paper mark updates. The scan endpoint also runs the signal ledger / auto-paper follow-up."
echo "Cron schedule is encoded in UTC for Bangkok market hours because this VM runs UTC."
echo "================================================"

# Dashboard scan jobs. GCP exposes the managed dashboard on localhost:80 by default.
DASHBOARD_LOCAL_URL="${DASHBOARD_LOCAL_URL:-http://127.0.0.1:80}"
LOCK_DIR="$PROJECT_ROOT/state/locks"
mkdir -p "$LOCK_DIR"
SCAN_TH_CMD="cd \"$PROJECT_ROOT\" && mkdir -p logs \"$LOCK_DIR\" && flock -n \"$LOCK_DIR/tong_trading_scan_TH.lock\" timeout 45m bash -c 'curl -fsS --max-time 2640 \"$DASHBOARD_LOCAL_URL/api/run?market=TH\" && bash scripts/run_gcp_auto_decision.sh TH' >> \"$PROJECT_ROOT/logs/gcp_scan_TH.log\" 2>&1"
SCAN_US_CMD="cd \"$PROJECT_ROOT\" && mkdir -p logs \"$LOCK_DIR\" && flock -n \"$LOCK_DIR/tong_trading_scan_US.lock\" timeout 45m bash -c 'curl -fsS --max-time 2640 \"$DASHBOARD_LOCAL_URL/api/run?market=US\" && bash scripts/run_gcp_auto_decision.sh US' >> \"$PROJECT_ROOT/logs/gcp_scan_US.log\" 2>&1"
# The VM runs Etc/UTC and the installed cron implementation has not applied
# CRON_TZ consistently. Encode the intended Bangkok times explicitly:
# TH 10:00-17:00 ICT -> 03:00-10:00 UTC
# US 20:30/21:00/21:30 ICT -> 13:30/14:00/14:30 UTC
CRON_TH_HOURLY="0 3-10 * * 1-5 $SCAN_TH_CMD"
CRON_US_SCAN="30 13 * * 1-5 $SCAN_US_CMD"

# The TH scan endpoint already invokes the signal pipeline after each scan.
CRON_US_PIPE="0 14 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_daily_pipeline.sh US"

# Mark updates refresh open paper positions after each hourly scan.
MARKS_CMD="cd \"$PROJECT_ROOT\" && mkdir -p logs && curl -fsS -X POST --max-time 600 \"$DASHBOARD_LOCAL_URL/api/paper/update_marks\" >> \"$PROJECT_ROOT/logs/gcp_paper_marks.log\" 2>&1"
CRON_TH_MARKS="30 3-10 * * 1-5 $MARKS_CMD"
CRON_US_MARKS="30 14 * * 1-5 $MARKS_CMD"

# Jules AI Autonomous Fund TH schedules (UTC times for ICT Bangkok hours):
# 08:30 ICT -> 01:30 UTC: Morning Scout & Daily Mission Publisher
CRON_JULES_SCOUT="30 1 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_morning_scout.sh TH"
# 09:40 ICT -> 02:40 UTC: Autonomous Decision Maker & Order Staging (Pre-Market)
CRON_JULES_DECIDE="40 2 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_auto_decision.sh TH"
# 10:10 ICT & 14:40 ICT -> 03:10 & 07:40 UTC: Intraday Auto Decision Maker (fresh post-open market posture)
CRON_JULES_DECIDE_INTRADAY="10 3 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_auto_decision.sh TH"
CRON_JULES_DECIDE_AFTERNOON="40 7 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_auto_decision.sh TH"
# 10:15-16:45 ICT -> 03:15-09:45 UTC: Check and execute pending orders (skip 10:00 ATO auction)
CRON_JULES_ORDERS="15,30,45 3-9 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_order_processor.sh TH"
# 10:45 ICT -> 03:45 UTC: Intraday ORB Breakout & Volume Surge Scanner
CRON_JULES_TH_INTRADAY="45 3 * * 1-5 cd \"$PROJECT_ROOT\" && uv run python scripts/intraday_breakout_scanner.py scan --market TH >> \"$PROJECT_ROOT/logs/gcp_intraday_scan_TH.log\" 2>&1"
# 17:05 ICT -> 10:05 UTC: Post-Market Evolutionary Review & Trader DNA sync
CRON_JULES_EVOLVE="5 10 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_post_market.sh TH"

# Jules AI Autonomous Fund US schedules (UTC times for US Regular Hours):
# 12:30 UTC (19:30 ICT / 08:30 ET): US Pre-Market Scout
CRON_JULES_US_SCOUT="30 12 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_morning_scout.sh US"
# 13:10 UTC (20:10 ICT / 09:10 ET): US Decision Maker & Order Staging
CRON_JULES_US_DECIDE="10 13 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_auto_decision.sh US"
# 14:15 UTC (21:15 ICT / 10:15 ET): US Intraday ORB Breakout & Volume Surge Scanner
CRON_JULES_US_INTRADAY="15 14 * * 1-5 cd \"$PROJECT_ROOT\" && uv run python scripts/intraday_breakout_scanner.py scan --market US >> \"$PROJECT_ROOT/logs/gcp_intraday_scan_US.log\" 2>&1"
# 14:15-19:45 UTC (21:15-02:45 ICT): US Order execution (skip 09:30 ET opening cross)
CRON_JULES_US_ORDERS="15,45 14-19 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_order_processor.sh US"
# 20:15 UTC (03:15 ICT / 16:15 ET): US Post-Market Evolution & DNA sync
CRON_JULES_US_EVOLVE="15 20 * * 1-5 cd \"$PROJECT_ROOT\" && bash scripts/run_gcp_post_market.sh US"

CURRENT_CRON=$(mktemp)
CLEAN_CRON=$(mktemp)

cleanup() {
    rm -f "$CURRENT_CRON" "$CLEAN_CRON"
}
trap cleanup EXIT

ensure_cron_service() {
    # Installing a crontab does not start the cron daemon.  Keep the
    # scheduler self-healing after VM reboots or service interruptions.
    if ! command -v systemctl >/dev/null 2>&1 || ! sudo -n true 2>/dev/null; then
        echo "WARNING: systemd/passwordless sudo unavailable; cannot verify cron daemon."
        return 0
    fi

    for service in cron.service crond.service; do
        if sudo systemctl cat "$service" >/dev/null 2>&1; then
            sudo systemctl enable --now "$service"
            if sudo systemctl is-active --quiet "$service"; then
                echo "Cron service is active: $service"
                return 0
            fi
        fi
    done

    echo "ERROR: no active cron service found after installing crontab." >&2
    return 1
}

crontab -l > "$CURRENT_CRON" 2>/dev/null || true

# Replace the managed block and remove older unmanaged versions of these jobs.
awk '
    $0 == "# BEGIN TONG_TRADING_AUTOMATION" { skip = 1; next }
    $0 == "# END TONG_TRADING_AUTOMATION" { skip = 0; next }
    skip { next }
    /Automated Trading Intelligence Scans/ { next }
    /Automated Signal Ledger \/ Auto-paper Dry-run Pipeline/ { next }
    /Automated Signal Ledger \/ Auto-paper Pipeline/ { next }
    /Automated Paper Mark Updates/ { next }
    /api\/run\?market=(TH|US)/ { next }
    /run_gcp_daily_pipeline\.sh (TH|US)/ { next }
    /api\/paper\/update_marks/ { next }
    /Jules AI Autonomous Fund/ { next }
    /run_gcp_morning_scout\.sh/ { next }
    /run_gcp_auto_decision\.sh/ { next }
    /run_gcp_order_processor\.sh/ { next }
    /intraday_breakout_scanner\.py/ { next }
    /run_gcp_post_market\.sh/ { next }
    { print }
' "$CURRENT_CRON" > "$CLEAN_CRON"

{
    echo ""
    echo "# BEGIN TONG_TRADING_AUTOMATION"
    echo "CRON_TZ=UTC"
    echo "# Automated Trading Intelligence Scans (TH Market)"
    echo "$CRON_TH_HOURLY"
    echo "# Automated Paper Mark Updates (TH Market)"
    echo "$CRON_TH_MARKS"
    echo "# Automated Trading Intelligence Scans (US Market)"
    echo "$CRON_US_SCAN"
    echo "# Automated Signal Ledger / Auto-paper Pipeline (US Market)"
    echo "$CRON_US_PIPE"
    echo "# Automated Paper Mark Updates (US Market)"
    echo "$CRON_US_MARKS"
    echo "# Jules AI Autonomous Fund TH: Morning Scout (08:30 ICT)"
    echo "$CRON_JULES_SCOUT"
    echo "# Jules AI Autonomous Fund TH: Decision Maker (09:40 ICT)"
    echo "$CRON_JULES_DECIDE"
    echo "# Jules AI Autonomous Fund TH: Intraday Decision Cycle (10:10 ICT)"
    echo "$CRON_JULES_DECIDE_INTRADAY"
    echo "# Jules AI Autonomous Fund TH: Afternoon Decision Cycle (14:40 ICT)"
    echo "$CRON_JULES_DECIDE_AFTERNOON"
    echo "# Jules AI Autonomous Fund TH: Order Processor (10:15-16:45 ICT)"
    echo "$CRON_JULES_ORDERS"
    echo "# Jules AI Autonomous Fund TH: Intraday ORB Breakout Scanner (10:45 ICT)"
    echo "$CRON_JULES_TH_INTRADAY"
    echo "# Jules AI Autonomous Fund TH: Post-Market Evolution (17:05 ICT)"
    echo "$CRON_JULES_EVOLVE"
    echo "# Jules AI Autonomous Fund US: Pre-Market Scout (12:30 UTC / 19:30 ICT)"
    echo "$CRON_JULES_US_SCOUT"
    echo "# Jules AI Autonomous Fund US: Decision Maker (13:10 UTC / 20:10 ICT)"
    echo "$CRON_JULES_US_DECIDE"
    echo "# Jules AI Autonomous Fund US: Intraday ORB Breakout Scanner (14:15 UTC / 10:15 ET)"
    echo "$CRON_JULES_US_INTRADAY"
    echo "# Jules AI Autonomous Fund US: Order Processor (14:15-19:45 UTC)"
    echo "$CRON_JULES_US_ORDERS"
    echo "# Jules AI Autonomous Fund US: Post-Market Evolution (20:15 UTC)"
    echo "$CRON_JULES_US_EVOLVE"
    echo "# END TONG_TRADING_AUTOMATION"
} >> "$CLEAN_CRON"

crontab "$CLEAN_CRON"
ensure_cron_service
echo "Cron jobs successfully installed or updated."
echo "Current crontab configuration:"
crontab -l
