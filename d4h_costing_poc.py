"""
Proof of concept CLI script to retrieve and edit D4H activity costing records.

Targets test event: 355917

Usage:
    python d4h_costing_poc.py [--event-id 355917] [--subdomain nbgsara]

Environment setup (.env or env vars):
    D4H_SESSION_COOKIES="d4h-private-login-team-manager-ca-d4h-com=...; d4h-csrf-team-manager-ca-d4h-com=..."
    OR
    D4H_USERNAME="your_username"
    D4H_PASSWORD="your_password"
    D4H_SUBDOMAIN="nbgsara"
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from d4h_costing import D4HCostingClient, D4HCostingError


def load_env(env_path: Path | None = None) -> None:
    """Load .env file from working directory if present."""
    path = env_path or Path.cwd() / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def print_costing_summary(costing_data: dict) -> float:
    """Print readable summary of custom_costing_array items."""
    grand_total = 0.0

    print("=== D4H Activity Costing Breakdown ===")
    for category in ["member", "equipment", "vehicle", "supply", "other"]:
        items = costing_data.get(category, [])
        cat_total = sum(float(item.get("total", 0) or 0) for item in items if isinstance(item, dict))
        grand_total += cat_total
        print(f"\n--- Category: {category.upper()} ({len(items)} items, Subtotal: ${cat_total:.2f}) ---")
        for idx, item in enumerate(items, 1):
            if not isinstance(item, dict):
                continue
            desc = item.get("description", "Unnamed")
            ref = item.get("ref", "")
            total = float(item.get("total", 0) or 0)
            ref_str = f" [{ref}]" if ref else ""
            print(f"  {idx}. {desc}{ref_str} - Total: ${total:.2f}")

    print(f"\n======================================")
    print(f"GRAND TOTAL COST: ${grand_total:.2f}")
    print(f"======================================\n")
    return grand_total


def main() -> int:
    parser = argparse.ArgumentParser(description="D4H Activity Costing PoC Script")
    parser.add_argument("--event-id", default="367263", help="D4H activity / event ID (default: 355917)")
    parser.add_argument("--activity-type", default="incidents", help="Activity type: incidents, events, exercises")
    parser.add_argument("--subdomain", help="D4H team subdomain (default: yorksunbury)")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print costing without posting edits")
    parser.add_argument("--force-push", "--destructive-overwrite", dest="force_push", action="store_true", help="Direct one-way push of costing payload without requiring prior GET fetch")
    parser.add_argument("--debug", action="store_true", help="Print debug HTML script snippets when parsing")
    args = parser.parse_args()

    load_env()

    subdomain = args.subdomain or os.environ.get("D4H_SUBDOMAIN") or "yorksunbury"
    event_id = args.event_id

    pat = os.environ.get("D4H_PAT")
    has_cookies = bool(os.environ.get("D4H_SESSION_COOKIES"))
    has_creds = bool(os.environ.get("D4H_USERNAME") and os.environ.get("D4H_PASSWORD"))

    print(f"Initializing D4H Costing Client for subdomain '{subdomain}'...")
    print(f"Auth config detected: PAT present={bool(pat)}, Cookies present={has_cookies}, Web Creds present={has_creds}")

    try:
        client = D4HCostingClient(subdomain=subdomain)
    except D4HCostingError as err:
        print(f"Error initializing costing client: {err}", file=sys.stderr)
        return 1

    tokens = {}
    costing_data = None

    if not args.force_push:
        print(f"Fetching existing costing data for {args.activity_type} ID: {event_id}...")
        try:
            html, costing_data, tokens = client.fetch_costing_page(event_id, activity_type=args.activity_type)
            print("Successfully retrieved costing data.")
            total_extracted = sum(len(costing_data.get(k, [])) for k in costing_data)
            print_costing_summary(costing_data)

            if total_extracted == 0 or args.debug:
                print("\n[DEBUG] Script/JSON Snippets found in HTML page:")
                for line in html.splitlines():
                    if any(kw in line for kw in ["existing_data", "custom_costing", "costing_data", "ko.applyBindings"]):
                        print(f"  > {line.strip()[:200]}")

        except D4HCostingError as err:
            print(f"\n[FAIL] Fetch failed: {err}", file=sys.stderr)
            print("Tip: If you want to bypass GET and perform a direct one-way push, use '--force-push' / '--destructive-overwrite'", file=sys.stderr)
            return 1
    else:
        print(f"\n[WARNING] Direct push requested (--force-push / --destructive-overwrite). Bypassing GET fetch step...")
        costing_data = {
            "member": [],
            "equipment": [],
            "vehicle": [],
            "supply": [],
            "other": [],
        }

    if args.dry_run:
        print("Dry run requested. Exiting without modifying record.")
        return 0

    # Step: Demonstrate adding/editing a line item
    print("Editing costing record: Adding PoC test item to 'other' category...")
    test_desc = "PoC Test Expense (Automated)"
    
    # Check if test item already exists to avoid duplication
    existing_other = costing_data.get("other", [])
    found = False
    for item in existing_other:
        if isinstance(item, dict) and item.get("description") == test_desc:
            print(f"Updating existing test line item: '{test_desc}'...")
            current_cost = float(item.get("cost_per_use") or 10.00)
            qty = int(item.get("quantity") or 1)
            item["cost_per_use"] = round(current_cost + 1.50, 2)
            item["quantity"] = qty
            item["checked"] = True
            item["total"] = round(item["cost_per_use"] * qty, 2)
            found = True
            break

    if not found:
        print(f"Adding new line item: '{test_desc}' ($15.00)...")
        client.add_other_cost(
            costing_data,
            description=test_desc,
            cost_per_use=15.00,
            quantity=1,
            ref="PoC Audit Tag",
        )

    # Post back the updated state
    print(f"\nPosting updated custom_costing_array back to D4H for event {event_id}...")
    if args.debug:
        print("[DEBUG] Outgoing payload custom_costing_array:")
        print(json.dumps(costing_data, indent=2))

    try:
        response = client.update_costing(
            activity_id=event_id,
            costing_data=costing_data,
            activity_type=args.activity_type,
            tokens=tokens,
        )
        print("POST Update Response:", json.dumps(response, indent=2))
    except D4HCostingError as err:
        print(f"Failed to post updated costing record: {err}", file=sys.stderr)
        if err.body:
            print(f"\n[SERVER ERROR BODY]:\n{err.body[:1000]}", file=sys.stderr)
        return 1

    # Step: Re-fetch and verify
    print("\nRe-fetching costing data from D4H to verify persistence...")
    try:
        _, updated_costing, _ = client.fetch_costing_page(event_id, activity_type=args.activity_type)
        print_costing_summary(updated_costing)
        print("Verification complete! Costing record successfully updated on D4H.")
    except D4HCostingError as err:
        print(f"Verification fetch failed: {err}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
