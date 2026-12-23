import hashlib
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qsl
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


def verify_telegram_init_data(init_data, bot_token):
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = pairs.pop("hash", None)

        if not received_hash:
            return None

        check_string = "\n".join(
            f"{key}={value}" for key, value in sorted(pairs.items())
        )

        secret = hmac.new(
            b"WebAppData", bot_token.encode(), hashlib.sha256
        ).digest()

        expected = hmac.new(
            secret, check_string.encode(), hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(expected, received_hash):
            return None

        auth_date = int(pairs.get("auth_date", "0"))

        if auth_date <= 0 or int(time.time()) - auth_date > 86400:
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
            body = json.loads(self.rfile.read(length) or b"{}")

            bot_token = os.environ.get("BOT_TOKEN", "")
            supabase_url = os.environ.get("SUPABASE_URL", "").rstrip("/")
            service_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")

            if not all((bot_token, supabase_url, service_key)):
                return self.send_json(500, {"error": "Server configuration missing"})

            user = verify_telegram_init_data(
                body.get("initData", ""), bot_token
            )

            if not user:
                return self.send_json(401, {"error": "Telegram verification failed"})

            score = int(body.get("score", -1))
            correct = int(body.get("correct", -1))
            total = int(body.get("total", -1))
            market = body.get("market")
            level = body.get("level")

            if total != 10 or not 0 <= correct <= 10 or score != correct * 10:
                return self.send_json(400, {"error": "Invalid score"})

            if market not in ("forex", "stocks", "crypto", "mixed"):
                return self.send_json(400, {"error": "Invalid market"})

            if level not in ("Beginner", "Intermediate", "Advanced"):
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

            request = Request(
                f"{supabase_url}/rest/v1/test_results",
                data=json.dumps(row).encode(),
                headers={
                    "apikey": service_key,
                    "Authorization": f"Bearer {service_key}",
                    "Content-Type": "application/json",
                    "Prefer": "return=minimal",
                },
                method="POST",
            )

            with urlopen(request, timeout=12) as response:
                if response.status not in (200, 201, 204):
                    return self.send_json(502, {"error": "Database rejected result"})

            self.send_json(200, {"ok": True, "saved": True})

                       except HTTPError as error:
            details = error.read().decode("utf-8", "replace")
            print("SUPABASE HTTP ERROR:", error.code, details, flush=True)
            self.send_json(502, {
                "error": f"Database HTTP error: {error.code}",
                "details": details[:1000]
            })
        except (URLError, TimeoutError) as error:
            print("SUPABASE CONNECTION ERROR:", repr(error), flush=True)
            self.send_json(502, {"error": "Database connection failed"})
        except Exception as error:
            print("UNEXPECTED ERROR:", repr(error), flush=True)
            self.send_json(500, {"error": "Unexpected server error"})
            try:
                details = error.read().decode("utf-8", "replace")
            except Exception:
                details = str(error)
            self.send_json(502, {
                "error": f"Database HTTP error: {error.code}",
                "details": details[:1000]
            })

        except (URLError, TimeoutError):
            self.send_json(502, {"error": "Database connection failed"})

        except Exception:
            self.send_json(500, {"error": "Unexpected server error"})

    def log_message(self, format, *args):
        return
