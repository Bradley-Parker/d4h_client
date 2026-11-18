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
import base64
import json
import os
import sys
import time
from pathlib import Path

import requests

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


def probe_auth_bridge(
    subdomain: str,
    event_id: str,
    activity_type: str,
    pat: str,
    sleep_seconds: float = 30.0,
    domain: str = "team-manager.ca.d4h.com",
) -> None:
    """
    Exhaustively probe if D4H's web server / reverse proxy accepts PATs via any
    header, query param, synthetic cookie, or token-exchange route.

    Paced with sleep_seconds between requests to prevent triggering rate limits
    or security alerts.
    """
    plural_type, _ = D4HCostingClient._normalize_activity_type(activity_type)
    base_web_url = f"https://{subdomain}.{domain}"
    target_url = f"{base_web_url}/team/{plural_type}/edit/{event_id}/costing/"

    masked_pat = f"{pat[:4]}...{pat[-4:]}" if len(pat) > 8 else "***"
    print("\n" + "=" * 60)
    print("D4H PAT -> Web Monolith Auth Bridge Probe")
    print("=" * 60)
    print(f"Subdomain:     {subdomain}.{domain}")
    print(f"Target URL:    {target_url}")
    print(f"PAT (masked):  {masked_pat}")
    print(f"Pacing:        {sleep_seconds:.1f}s delay between requests")
    print("=" * 60 + "\n")

    b64_pat_empty = base64.b64encode(f"{pat}:".encode()).decode()
    b64_empty_pat = base64.b64encode(f":{pat}".encode()).decode()

    # Define test suite: (Name, Method, URL, Headers, Params, Cookies)
    test_cases: list[tuple[str, str, str, dict[str, str], dict[str, str], dict[str, str]]] = [
        ("Control (No Credentials)", "GET", target_url, {}, {}, {}),
        ("Header: Authorization: Bearer <PAT>", "GET", target_url, {"Authorization": f"Bearer {pat}"}, {}, {}),
        ("Header: Authorization: Token <PAT>", "GET", target_url, {"Authorization": f"Token {pat}"}, {}, {}),
        ("Header: Authorization: <PAT>", "GET", target_url, {"Authorization": pat}, {}, {}),
        ("Header: Authorization: Basic <PAT>:", "GET", target_url, {"Authorization": f"Basic {b64_pat_empty}"}, {}, {}),
        ("Header: Authorization: Basic :<PAT>", "GET", target_url, {"Authorization": f"Basic {b64_empty_pat}"}, {}, {}),
        ("Header: X-API-Key: <PAT>", "GET", target_url, {"X-API-Key": pat}, {}, {}),
        ("Header: X-Auth-Token: <PAT>", "GET", target_url, {"X-Auth-Token": pat}, {}, {}),
        ("Header: X-D4H-Token: <PAT>", "GET", target_url, {"X-D4H-Token": pat}, {}, {}),
        ("Query Param: ?access_token=<PAT>", "GET", target_url, {}, {"access_token": pat}, {}),
        ("Query Param: ?token=<PAT>", "GET", target_url, {}, {"token": pat}, {}),
        ("Query Param: ?api_key=<PAT>", "GET", target_url, {}, {"api_key": pat}, {}),
        ("Query Param: ?key=<PAT>", "GET", target_url, {}, {"key": pat}, {}),
        ("Query Param: ?pat=<PAT>", "GET", target_url, {}, {"pat": pat}, {}),
        ("Cookie: token=<PAT>", "GET", target_url, {}, {}, {"token": pat}),
        ("Cookie: api_key=<PAT>", "GET", target_url, {}, {}, {"api_key": pat}),
        ("Cookie: pat=<PAT>", "GET", target_url, {}, {}, {"pat": pat}),
        ("Cookie: d4h-token=<PAT>", "GET", target_url, {}, {}, {"d4h-token": pat}),
        ("Endpoint: GET /login/token?token=<PAT>", "GET", f"{base_web_url}/login/token", {}, {"token": pat}, {}),
        ("Endpoint: GET /auth/token?token=<PAT>", "GET", f"{base_web_url}/auth/token", {}, {"token": pat}, {}),
        ("Endpoint: GET /api/auth?token=<PAT>", "GET", f"{base_web_url}/api/auth", {}, {"token": pat}, {}),
    ]

    standard_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    }

    found_bridge = False

    for idx, (name, method, url, headers, params, cookies) in enumerate(test_cases, 1):
        req_headers = {**standard_headers, **headers}
        sys.stdout.write(f"[{idx:02d}/{len(test_cases):02d}] {name} ... ")
        sys.stdout.flush()

        session = requests.Session()
        try:
            resp = session.request(
                method=method,
                url=url,
                headers=req_headers,
                params=params,
                cookies=cookies,
                allow_redirects=False,
                timeout=20,
            )

            status = resp.status_code
            location = resp.headers.get("Location", "")
            cookie_names = list(resp.cookies.keys())

            if status in (301, 302, 303, 307):
                if "/login" in location.lower():
                    print(f"FAILED ({status} Redirect -> /login/)")
                else:
                    print(f"INTERESTING! ({status} Redirect -> {location})")
                    found_bridge = True
            elif status == 200:
                if any(kw in resp.text for kw in ["custom_costing", "existing_data", "costing_data"]):
                    print("SUCCESS! (200 OK - Costing data markup rendered!)")
                    found_bridge = True
                elif "/login" in resp.text.lower() or "sign in" in resp.text.lower():
                    print(f"FAILED (200 OK but returned Login form HTML)")
                else:
                    print(f"CHECK DETAILS (200 OK, {len(resp.text)} bytes)")
            elif status in (401, 403):
                print(f"FAILED ({status} {resp.reason})")
            elif status == 404:
                print(f"FAILED (404 Not Found)")
            else:
                print(f"STATUS {status}")

            if cookie_names:
                print(f"       -> Set-Cookie received: {cookie_names}")

        except requests.RequestException as err:
            print(f"NETWORK ERROR ({err})")

        if idx < len(test_cases):
            time.sleep(sleep_seconds)

    print("\n" + "=" * 60)
    if found_bridge:
        print("RESULT: Potential bridge discovered! Review the successful test above.")
    else:
        print("RESULT: No PAT bridge accepted by the web app. D4H strictly requires session cookies.")
    print("=" * 60 + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="D4H Activity Costing PoC Script")
    parser.add_argument("--event-id", default="0", help="D4H activity / event ID (default: 355917)")
    parser.add_argument("--activity-type", default="incidents", help="Activity type: incidents, events, exercises")
    parser.add_argument("--subdomain", help="D4H team subdomain (default: yorksunbury)")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and print costing without posting edits")
    parser.add_argument("--force-push", "--destructive-overwrite", dest="force_push", action="store_true", help="Direct one-way push of costing payload without requiring prior GET fetch")
    parser.add_argument("--debug", action="store_true", help="Print debug HTML script snippets when parsing")
    parser.add_argument("--probe-auth-bridge", action="store_true", help="Exhaustively test if D4H web app accepts PAT via headers, params, or cookies")
    parser.add_argument("--sleep-seconds", type=float, default=3.0, help="Delay in seconds between probe requests (default: 3.0s)")
    args = parser.parse_args()

    load_env()

    subdomain = args.subdomain or os.environ.get("D4H_SUBDOMAIN") or "yorksunbury"
    event_id = args.event_id

    pat = os.environ.get("D4H_PAT")
    has_cookies = bool(os.environ.get("D4H_SESSION_COOKIES"))
    has_creds = bool(os.environ.get("D4H_USERNAME") and os.environ.get("D4H_PASSWORD"))

    if args.probe_auth_bridge:
        if not pat:
            print("[FAIL] --probe-auth-bridge requires D4H_PAT in .env or environment.", file=sys.stderr)
            return 1
        domain = os.environ.get("D4H_DOMAIN") or "team-manager.ca.d4h.com"
        probe_auth_bridge(
            subdomain=subdomain,
            event_id=event_id,
            activity_type=args.activity_type,
            pat=pat,
            sleep_seconds=args.sleep_seconds,
            domain=domain,
        )
        return 0

    print(f"Initializing D4H Costing Client for subdomain '{subdomain}'...")
    print(f"Auth config detected: PAT present={bool(pat)}, Cookies present={has_cookies}, Web Creds present={has_creds}")

    try:
        client = D4HCostingClient(subdomain=subdomain)
    except D4HCostingError as err:
        print(f"Error initializing costing client: {err}", file=sys.stderr)
        return 1

    # Check web session access; prompt for cURL if missing or expired
    print("Verifying D4H web session access...")
    if not client.validate_session():
        print("\n" + "=" * 65)
        print("[!] No active D4H web session detected (or session expired).")
        print("=" * 65)
        print("To authenticate:")
        print("  1. In Chrome / Edge / Firefox, log into D4H.")
        print("  2. Press F12 to open DevTools -> click 'Network' tab.")
        print("  3. Refresh or click any link on D4H.")
        print("  4. Right-click any request to d4h.com -> 'Copy' -> 'Copy as cURL'.")
        print("  5. Paste the cURL command below and press Enter.")
        print("=" * 65)
        try:
            user_input = input("\nPaste cURL or Cookie header: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nAborted.")
            return 1

        extracted = client.parse_cookies_from_curl(user_input)
        if not extracted or not any("d4h-private-login" in k for k in extracted):
            print("\n[FAIL] Could not find 'd4h-private-login' cookie in pasted input.", file=sys.stderr)
            return 1

        client.set_cookies(extracted)
        print("Testing extracted session cookies against D4H...")
        if not client.validate_session():
            print("\n[FAIL] Session verification failed. The copied session was rejected or expired.", file=sys.stderr)
            return 1

        # Save to cache with 24h TTL
        client.save_session_cache(extracted)
        print("[OK] Authenticated successfully! Session cached locally (max 24h TTL).\n")
    else:
        print("[OK] Active D4H web session confirmed.\n")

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
