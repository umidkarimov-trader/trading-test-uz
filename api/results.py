import hashlib
import hmac
import json
import os
import time
import logging

logging.basicConfig(level=logging.INFO)
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qsl
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


def verify_init_data(init_data: str, bot_token: str):
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = pairs.pop("hash", None)
        if not received_hash:
            return None
        check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, received_hash):
            return None
        auth_date = int(pairs.get("auth_date", "0"))
        if auth_date <= 0 or abs(int(time.time()) - auth_date) > 86400:
            return None
        user = json.loads(pairs.get("user", "{}"))
        return user if isinstance(user.get("id"), int) else None
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


class handler(BaseHTTPRequestHandler):
    def send_json(self, status, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_json(200, {"ok": True})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 20000:
                return self.send_json(400, {"error": "Invalid request size"})
            body = json.loads(self.rfile.read(length))
            bot_token = os.environ.get("BOT_TOKEN", "")
            supabase_url = os.environ.get("SUPABASE_URL", "").rstrip("/")
            service_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
            if not all((bot_token, supabase_url, service_key)):
                return self.send_json(500, {"error": "Server environment is not configured"})

            user = verify_init_data(body.get("initData", ""), bot_token)
            if not user:
                return self.send_json(401, {"error": "Telegram verification failed"})

            score = int(body.get("score", -1))
            correct = int(body.get("correct", -1))
            total = int(body.get("total", -1))
            market = body.get("market")
            level = body.get("level")
            if total != 10 or not 0 <= correct <= 10 or score != correct * 10:
                return self.send_json(400, {"error": "Invalid score"})
            if market not in ("forex", "stocks", "crypto"):
                return self.send_json(400, {"error": "Invalid market"})
            if level not in ("Beginner", "Intermediate", "Mixed"):
                return self.send_json(400, {"error": "Invalid level"})

            row = {
                "telegram_user_id": user["id"],
                "username": user.get("username"),
                "first_name": user.get("first_name"),
                "score": score,
                "correct": correct,
                "total": total,
                "market": market,
                "level": level,
            }
            req = Request(
                f"{supabase_url}/rest/v1/test_results",
                data=json.dumps(row).encode("utf-8"),
                headers={
                    "apikey": service_key,
                    "Authorization": f"Bearer {service_key}",
                    "Content-Type": "application/json",
                    "Prefer": "return=minimal",
                },
                method="POST",
            )
            
            with urlopen(req, timeout=12) as response:
                if response.status not in (200, 201, 204):
                    return self.send_json(502, {"error": "Database rejected result"})

            self.send_json(200, {"ok": True, "saved": True})

        except HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            logging.exception("Supabase HTTP error: %s | %s", exc.code, error_body)
            self.send_json(502, {"error": "Database HTTP error"})

        except (URLError, TimeoutError) as exc:
            logging.exception("Database connection error: %s", exc)
            self.send_json(502, {"error": "Database connection failed"})

        except Exception as exc:
            logging.exception("Unexpected server error: %s", exc)
            self.send_json(500, {"error": "Unexpected server error"})


    def log_message(self, fmt, *args):
        return
