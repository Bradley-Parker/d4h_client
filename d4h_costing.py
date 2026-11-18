"""
D4H Team Manager Costing API helper module.

Interacts with D4H's undocumented Knockout.js costing web endpoints.
Since D4H API v3 does not expose costing endpoints, this client manages
browser session authentication, Knockout state parsing, and POST updates
for activity costing (incidents, events, exercises).
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any
import requests


class D4HCostingError(Exception):
    """Exception raised when D4H costing operations fail."""
    def __init__(self, status_code: int, message: str, body: str = ""):
        self.status_code = status_code
        self.message = message
        self.body = body
        super().__init__(f"D4H Costing Error [{status_code}]: {message}")


class D4HCostingClient:
    """
    Client for retrieving and updating D4H activity costing records.

    Requires session authentication via cookies or username/password web login.
    """

    DEFAULT_SUBDOMAIN = "yorksunbury"
    DEFAULT_DOMAIN = "team-manager.ca.d4h.com"
    DEFAULT_CACHE_FILE = ".d4h_session_cache.json"
    DEFAULT_SESSION_TTL = 86400  # 24 hours max

    def __init__(
        self,
        subdomain: str | None = None,
        pat: str | None = None,
        session_cookies: str | dict[str, str] | None = None,
        username: str | None = None,
        password: str | None = None,
        domain: str | None = None,
        use_cache: bool = True,
    ):
        self.subdomain = (
            subdomain
            or os.environ.get("D4H_SUBDOMAIN")
            or self.DEFAULT_SUBDOMAIN
        )
        self.domain = (
            domain
            or os.environ.get("D4H_DOMAIN")
            or self.DEFAULT_DOMAIN
        )
        self.base_web_url = f"https://{self.subdomain}.{self.domain}"

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        })

        # Store PAT if provided (for API v3 probes)
        self.pat = pat or os.environ.get("D4H_PAT")

        # Apply session cookies if provided (explicit -> env -> cache)
        cookies_input = session_cookies or os.environ.get("D4H_SESSION_COOKIES")
        if not cookies_input and use_cache:
            cached = self.load_session_cache()
            if cached:
                cookies_input = cached

        if cookies_input:
            self.set_cookies(cookies_input)

        # Web login if credentials provided and no cookies configured yet
        user = username or os.environ.get("D4H_USERNAME")
        pwd = password or os.environ.get("D4H_PASSWORD")
        if user and pwd and not self.session.cookies:
            self.login(user, pwd)

    @staticmethod
    def parse_cookies_from_curl(raw_text: str) -> dict[str, str]:
        """
        Extract cookie key-value pairs from a cURL command, raw HTTP headers,
        or a plain cookie string.
        """
        text = raw_text.strip()
        if not text:
            return {}

        cookie_str = ""
        # Match -H "cookie: ..." or -H 'cookie: ...' or -H ^"cookie: ...^"
        header_match = re.search(r'''-[hH]\s*[\^"']?[Cc]ookie:\s*([^"'\r\n]+)[\^"']?''', text)
        if header_match:
            cookie_str = header_match.group(1).rstrip("^\"'")
        elif re.search(r'''^[Cc]ookie:\s*''', text, re.IGNORECASE | re.MULTILINE):
            # Raw HTTP header: "Cookie: key=val; ..."
            line_match = re.search(r'''^[Cc]ookie:\s*([^\r\n]+)''', text, re.IGNORECASE | re.MULTILINE)
            if line_match:
                cookie_str = line_match.group(1)
        else:
            # Fallback: Treat as a raw cookie string ("key=val; key2=val2")
            cookie_str = text

        cookies: dict[str, str] = {}
        for item in cookie_str.split(";"):
            item = item.strip().strip("'\"^")
            if "=" in item:
                key, val = item.split("=", 1)
                key = key.strip().strip("'\"^")
                val = val.strip().strip("'\"^")
                if key.lower().startswith("cookie:"):
                    key = key[7:].strip().strip("'\"^")
                if key:
                    cookies[key] = val
        return cookies

    @classmethod
    def load_session_cache(
        cls,
        cache_path: str | Path | None = None,
        max_age_seconds: int = DEFAULT_SESSION_TTL,
    ) -> dict[str, str] | None:
        """
        Load cached session cookies if file exists and is younger than max_age_seconds (default 24h).
        Returns dict of cookies or None if missing or expired.
        """
        path = Path(cache_path or cls.DEFAULT_CACHE_FILE)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            saved_at = float(data.get("saved_at", 0))
            if (time.time() - saved_at) > max_age_seconds:
                return None  # Expired
            cookies = data.get("cookies", {})
            return cookies if isinstance(cookies, dict) and cookies else None
        except (json.JSONDecodeError, OSError, ValueError):
            return None

    @classmethod
    def save_session_cache(
        cls,
        cookies: dict[str, str],
        cache_path: str | Path | None = None,
    ) -> None:
        """Save session cookies to cache file with current timestamp."""
        path = Path(cache_path or cls.DEFAULT_CACHE_FILE)
        data = {
            "saved_at": time.time(),
            "cookies": cookies,
        }
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def validate_session(self) -> bool:
        """
        Test whether the current session cookies provide authenticated access to the web app.
        Sends a lightweight request to /team/ with allow_redirects=False.
        Returns True if session is authenticated, False if redirected to /login/ or unauthenticated.
        """
        if not self.session.cookies:
            return False
        try:
            resp = self.session.get(f"{self.base_web_url}/team/", allow_redirects=False, timeout=15)
            if resp.status_code in (301, 302, 303, 307):
                location = resp.headers.get("Location", "")
                return "/login" not in location.lower()
            return resp.status_code == 200
        except requests.RequestException:
            return False

    def set_cookies(self, cookies_input: str | dict[str, str]) -> None:
        """Set session cookies from a cookie header string or dict."""
        if isinstance(cookies_input, dict):
            self.session.cookies.update(cookies_input)
            return

        # Parse header string e.g. "key1=val1; key2=val2"
        for item in cookies_input.split(";"):
            item = item.strip()
            if "=" in item:
                key, val = item.split("=", 1)
                self.session.cookies.set(key.strip(), val.strip(), domain=f".{self.domain}")

    def login(self, username: str, password: str) -> None:
        """Perform web session login to acquire session cookies."""
        login_url = f"{self.base_web_url}/login/"
        resp = self.session.get(login_url, timeout=30)
        resp.raise_for_status()

        # Extract CSRF/crumb token from login page
        crumb_match = re.search(r'name=["\']crumb["\']\s+value=["\']([^"\']+)["\']', resp.text)
        crumb = crumb_match.group(1) if crumb_match else ""

        payload = {
            "username": username,
            "password": password,
            "crumb": crumb,
        }

        post_resp = self.session.post(
            login_url,
            data=payload,
            headers={"Referer": login_url},
            allow_redirects=True,
            timeout=30,
        )

        if post_resp.status_code != 200 or "login" in post_resp.url.lower():
            raise D4HCostingError(
                post_resp.status_code,
                "Web login failed. Please check D4H_USERNAME and D4H_PASSWORD.",
                body=post_resp.text,
            )

    @staticmethod
    def _normalize_activity_type(activity_type: str) -> tuple[str, str]:
        """Normalize activity type to (plural_path, singular_action)."""
        act = activity_type.lower().strip()
        if act.startswith("event"):
            return "events", "event"
        if act.startswith("incident"):
            return "incidents", "incident"
        if act.startswith("exercise"):
            return "exercises", "exercise"
        return f"{act}s", act

    def get_costing_url(self, activity_id: int | str, activity_type: str = "events") -> str:
        plural_type, _ = self._normalize_activity_type(activity_type)
        return f"{self.base_web_url}/team/{plural_type}/edit/{activity_id}/costing/"

    def fetch_costing_page(
        self, activity_id: int | str, activity_type: str = "events"
    ) -> tuple[str, dict[str, Any], dict[str, str]]:
        """
        Fetch costing page HTML and parse embedded Knockout model and tokens.
        Auto-probes alternate activity types (incidents, events, exercises) on 404.

        Returns:
            (page_html, custom_costing_array, tokens_dict)
        """
        primary_plural, _ = self._normalize_activity_type(activity_type)
        candidate_types = [primary_plural]
        for alt in ["incidents", "events", "exercises"]:
            if alt not in candidate_types:
                candidate_types.append(alt)

        attempted_urls = []

        for c_type in candidate_types:
            url = f"{self.base_web_url}/team/{c_type}/edit/{activity_id}/costing/"
            attempted_urls.append(url)

            resp = self.session.get(url, timeout=30, allow_redirects=False)

            if resp.status_code in (301, 302, 303, 307, 308):
                redirect_loc = resp.headers.get("Location", "")
                if "login" in redirect_loc.lower():
                    if self.pat and not self.session.cookies:
                        raise D4HCostingError(
                            resp.status_code,
                            f"API v3 PAT Bearer token was rejected by legacy web endpoint ({url}). "
                            f"Redirected to login: {redirect_loc}. "
                            "The legacy costing web interface requires web session cookies (D4H_SESSION_COOKIES) or web login (D4H_USERNAME & D4H_PASSWORD).",
                            body=resp.text,
                        )
                    raise D4HCostingError(
                        resp.status_code,
                        f"Session expired or unauthenticated. Redirected to login: {redirect_loc}",
                        body=resp.text,
                    )
                # Follow non-login redirect
                resp = self.session.get(redirect_loc, timeout=30)

            if resp.status_code == 200:
                html = resp.text
                tokens = self._extract_tokens(html)
                costing_array = self._extract_costing_json(html)
                return html, costing_array, tokens

        raise D4HCostingError(
            404,
            f"Failed to fetch costing page for activity ID {activity_id}. Attempted URLs:\n"
            + "\n".join(f"  - {u}" for u in attempted_urls),
        )

    def _extract_tokens(self, html: str) -> dict[str, str]:
        """Extract CSRF crumb and crinkle-tariff tokens from HTML."""
        tokens: dict[str, str] = {}

        # Crumb token
        crumb_match = re.search(r'name=["\']crumb["\']\s+value=["\']([^"\']+)["\']', html)
        if crumb_match:
            tokens["crumb"] = crumb_match.group(1)

        # Tariff header token
        tariff_match = re.search(r'x-d4h-crinkle-tariff["\']?\s*:\s*["\']([^"\']+)["\']', html, re.IGNORECASE)
        if not tariff_match:
            tariff_match = re.search(r'crinkle-tariff["\']?\s*:\s*["\']([^"\']+)["\']', html, re.IGNORECASE)
        if tariff_match:
            tokens["crinkle_tariff"] = tariff_match.group(1)

        return tokens

    @staticmethod
    def _parse_js_object(js_str: str) -> dict[str, Any] | None:
        """Attempt direct json.loads, falling back to JS object to JSON sanitization."""
        js_str = js_str.strip()
        try:
            res = json.loads(js_str)
            if isinstance(res, dict):
                return res
        except json.JSONDecodeError:
            pass

        # 1. Quote unquoted property keys e.g. member: -> "member":
        cleaned = re.sub(r'([{,]\s*)([a-zA-Z_][a-zA-Z0-9_]*)\s*:', r'\1"\2":', js_str)
        # 2. Convert single-quoted string literals to double-quoted
        cleaned = re.sub(r"'([^'\\]*(?:\\.[^'\\]*)*)'", r'"\1"', cleaned)
        # 3. Strip trailing commas before } or ]
        cleaned = re.sub(r',\s*([}\]])', r'\1', cleaned)

        try:
            res = json.loads(cleaned)
            if isinstance(res, dict):
                return res
        except json.JSONDecodeError:
            return None
        return None

    def _extract_costing_json(self, html: str) -> dict[str, Any]:
        """Extract Knockout custom_costing_array JSON from inline script tags, prioritizing populated candidates."""
        default_structure: dict[str, list[dict[str, Any]]] = {
            "member": [],
            "equipment": [],
            "vehicle": [],
            "supply": [],
            "other": [],
        }

        candidates: list[tuple[int, dict[str, list[dict[str, Any]]]]] = []

        var_patterns = [
            r'existing_data\s*=\s*\{',
            r'custom_costing_array\s*=\s*\{',
            r'costing_data\s*=\s*\{',
            r'custom_costing_array\s*:\s*\{',
            r'ko\.applyBindings\s*\(\s*new\s+\w+\s*\(\s*\{',
        ]

        for pattern in var_patterns:
            for match in re.finditer(pattern, html):
                start_pos = match.end() - 1  # position of opening '{'
                brace_count = 0
                in_string = False
                escape = False

                for i in range(start_pos, len(html)):
                    char = html[i]
                    if escape:
                        escape = False
                        continue
                    if char == '\\' and in_string:
                        escape = True
                        continue
                    if char == '"' and not escape:
                        in_string = not in_string
                        continue
                    if not in_string:
                        if char == '{':
                            brace_count += 1
                        elif char == '}':
                            brace_count -= 1
                            if brace_count == 0:
                                json_str = html[start_pos : i + 1]
                                data = self._parse_js_object(json_str)
                                if isinstance(data, dict) and any(k in data for k in default_structure):
                                    cleaned: dict[str, list[dict[str, Any]]] = {}
                                    for cat in default_structure:
                                        cleaned[cat] = data.get(cat, [])
                                    item_count = sum(len(v) for v in cleaned.values() if isinstance(v, list))
                                    candidates.append((item_count, cleaned))
                                break

        # Fallback: Check <input>, <textarea>, or data- attributes containing JSON
        for match in re.finditer(r'<(?:input|textarea|div)[^>]*(?:value|data-[a-z-]+)=["\'](\{.*?\})["\']', html, re.IGNORECASE | re.DOTALL):
            data = self._parse_js_object(match.group(1))
            if isinstance(data, dict) and any(k in data for k in default_structure):
                cleaned = {}
                for cat in default_structure:
                    cleaned[cat] = data.get(cat, [])
                item_count = sum(len(v) for v in cleaned.values() if isinstance(v, list))
                candidates.append((item_count, cleaned))

        if candidates:
            # Sort descending by item_count so populated candidate objects win over empty initializations
            candidates.sort(key=lambda c: c[0], reverse=True)
            return candidates[0][1]

        return default_structure

    @staticmethod
    def recalculate_totals(costing_data: dict[str, Any]) -> dict[str, Any]:
        """
        Recalculate line item total costs across all categories and ensure
        all items conform to Knockout.js serialized format (checked: True, _ko_id, etc.).
        """
        # Internal fields from D4H database / existing_data that Knockout strips before POST
        disallowed_keys = {"activity_id", "role_id", "role_cost_per_hour", "original_members"}

        for category, items in costing_data.items():
            if not isinstance(items, list):
                continue
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    continue

                # Strip internal backend DB fields that break PHP update handlers
                for k in list(item.keys()):
                    if k in disallowed_keys:
                        del item[k]

                # Ensure essential Knockout UI properties are present
                if "checked" not in item or item["checked"] is None:
                    item["checked"] = True
                if "_ko_id" not in item:
                    item["_ko_id"] = f"li_{idx}"
                if "invalid" not in item:
                    item["invalid"] = False
                if "showInput" not in item:
                    item["showInput"] = True

                cost_h = float(item.get("cost_per_hour", 0) or 0)
                dur = float(item.get("duration", 0) or 0)
                cost_d = float(item.get("cost_per_distance", 0) or 0)
                dist = float(item.get("distance", 0) or 0)
                meals = float(item.get("meals", 0) or 0)
                cost_u = float(item.get("cost_per_use", 0) or 0)
                qty = float(item.get("quantity", 1) or 1)
                existing_total = item.get("total")

                if category == "other":
                    calc = round((cost_u * qty) + meals, 2)
                else:
                    calc = round(((cost_h * dur) + (cost_d * dist) + cost_u) * qty + meals, 2)

                if calc > 0:
                    item["total"] = calc
                elif existing_total is not None and str(existing_total).strip() != "":
                    try:
                        item["total"] = float(existing_total)
                    except (ValueError, TypeError):
                        item["total"] = calc
                else:
                    item["total"] = calc

        return costing_data

    @staticmethod
    def add_other_cost(
        costing_data: dict[str, Any],
        description: str,
        cost_per_use: float,
        quantity: int = 1,
        ref: str = "",
        item_id: int | None = None,
    ) -> dict[str, Any]:
        """Add an ad-hoc expense item (e.g. meals/catering receipt) to 'other' category."""
        costing_data.setdefault("other", [])

        line_item = {
            "_ko_id": f"li_{len(costing_data['other'])}",
            "id": item_id,
            "checked": True,
            "entity_type": None,
            "entity_id": None,
            "description": description,
            "ref": ref,
            "cost_per_use": cost_per_use,
            "quantity": quantity,
            "total": round(cost_per_use * quantity, 2),
        }
        costing_data["other"].append(line_item)
        return costing_data

    @staticmethod
    def add_member_cost(
        costing_data: dict[str, Any],
        description: str,
        entity_id: int,
        duration: float = 0.0,
        distance: float = 0.0,
        cost_per_distance: float = 0.58,
        cost_per_hour: float = 0.0,
        meals: float = 0.0,
        ref: str = "",
        item_id: int | None = None,
    ) -> dict[str, Any]:
        """Add or update member attendance costing line item."""
        costing_data.setdefault("member", [])

        total = round((cost_per_hour * duration) + (cost_per_distance * distance) + meals, 2)

        line_item = {
            "_ko_id": f"li_{len(costing_data['member'])}",
            "id": item_id,
            "checked": True,
            "entity_type": "member2activity",
            "entity_id": entity_id,
            "description": description,
            "ref": ref,
            "cost_per_hour": cost_per_hour,
            "cost_per_distance": cost_per_distance,
            "cost_per_use": 0,
            "duration": duration,
            "quantity": 1,
            "meals": meals,
            "distance": distance,
            "showInput": True,
            "invalid": False,
            "total": total,
        }
        costing_data["member"].append(line_item)
        return costing_data

    @classmethod
    def update_member_section(
        cls,
        costing_data: dict[str, Any],
        member_claims: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], int, int]:
        """
        Updates the 'member' section of custom_costing_array using calculated claim data.
        Matches existing items by entity_id (attendance record ID) or member name.
        Preserves all other categories (equipment, vehicle, supply, other).

        Returns:
            (costing_data, updated_count, added_count)
        """
        costing_data.setdefault("member", [])
        existing_items = costing_data["member"]

        # Index existing member costing items by entity_id and normalized description
        by_entity: dict[str, dict[str, Any]] = {}
        by_name: dict[str, dict[str, Any]] = {}
        for item in existing_items:
            if isinstance(item, dict):
                ent_id = item.get("entity_id")
                if ent_id is not None:
                    by_entity[str(ent_id)] = item
                desc = (item.get("description") or "").strip().lower()
                if desc:
                    by_name[desc] = item

        updated_count = 0
        added_count = 0

        for m in member_claims:
            attnd_id = str(m.get("Attnd_Rcd") or "").strip()
            name = str(m.get("Name") or "").strip()

            def _to_float(v, default=0.0):
                try:
                    return float(v) if v not in (None, "") else default
                except (ValueError, TypeError):
                    return default

            claimed_km = _to_float(m.get("Claimed KM"), 0.0)
            km_rate = _to_float(m.get("KM Rate"), 0.58)
            meal_claim = _to_float(m.get("Meal Claim"), 0.0)
            hours = _to_float(m.get("Hours"), 0.0)

            # Match existing item
            target_item = None
            if attnd_id and attnd_id in by_entity:
                target_item = by_entity[attnd_id]
            elif name:
                name_lower = name.lower()
                if name_lower in by_name:
                    target_item = by_name[name_lower]
                else:
                    for existing_desc, it in by_name.items():
                        if name_lower in existing_desc or existing_desc in name_lower:
                            target_item = it
                            break

            dist_val = int(claimed_km) if claimed_km.is_integer() else round(claimed_km, 1)

            if target_item is not None:
                target_item["checked"] = True
                target_item["distance"] = dist_val
                target_item["cost_per_distance"] = km_rate
                target_item["meals"] = round(meal_claim, 2)
                if hours > 0:
                    target_item["duration"] = hours
                target_item["showInput"] = True
                target_item["invalid"] = False
                cost_h = float(target_item.get("cost_per_hour", 0) or 0)
                dur = float(target_item.get("duration", hours) or hours)
                target_item["total"] = round((cost_h * dur) + (km_rate * dist_val) + meal_claim, 2)
                updated_count += 1
            else:
                ref_str = ""
                if m.get("Start Time") and m.get("End Time"):
                    ref_str = f"{m.get('Start Time')} - {m.get('End Time')}"
                ent_id_int = int(attnd_id) if attnd_id.isdigit() else None
                cls.add_member_cost(
                    costing_data,
                    description=name,
                    entity_id=ent_id_int or 0,
                    duration=hours,
                    distance=dist_val,
                    cost_per_distance=km_rate,
                    cost_per_hour=0.0,
                    meals=round(meal_claim, 2),
                    ref=ref_str,
                )
                added_count += 1

        return costing_data, updated_count, added_count


    def update_costing(
        self,
        activity_id: int | str,
        costing_data: dict[str, Any],
        activity_type: str = "incidents",
        tokens: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        POST updated custom_costing_array back to D4H root AJAX handler.

        Warning: Full state replacement! Omitting items from custom_costing_array
        will remove them from D4H.
        """
        plural_type, singular_type = self._normalize_activity_type(activity_type)

        # Ensure totals are correct before posting
        costing_data = self.recalculate_totals(costing_data)

        # Knockout.js sends AJAX updates to the root URL of the team manager domain
        target_post_url = f"{self.base_web_url}/"
        referer_url = f"{self.base_web_url}/team/{plural_type}/edit/{activity_id}/costing/"

        payload = {
            "action": "update_activity_costing",
            "activity_id": str(activity_id),
            "activity": singular_type,
            "custom_costing_array": costing_data,
        }

        tokens = tokens or {}
        crumb = tokens.get("crumb") or self.session.cookies.get("crumb")
        if crumb:
            payload["crumb"] = crumb

        tariff = (
            tokens.get("crinkle_tariff")
            or os.environ.get("D4H_CRINKLE_TARIFF")
            or "globulin-pratfall"
        )

        headers = {
            "Accept": "*/*",
            "Content-Type": "application/json;charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": self.base_web_url,
            "Referer": referer_url,
            "x-d4h-crinkle-tariff": tariff,
        }

        resp = self.session.post(
            target_post_url,
            data=json.dumps(payload),
            headers=headers,
            timeout=30,
        )

        if resp.status_code not in (200, 201, 204):
            raise D4HCostingError(
                resp.status_code,
                f"Failed to post costing update to {target_post_url} for {singular_type} {activity_id}",
                body=resp.text,
            )

        try:
            return resp.json()
        except json.JSONDecodeError:
            return {
                "status": "success",
                "http_status": resp.status_code,
                "text": resp.text,
                "_posted_url": target_post_url,
                "_activity_type": singular_type,
            }
