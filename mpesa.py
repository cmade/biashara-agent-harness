"""M-Pesa Express (STK push) on Safaricom's SANDBOX. No real money moves.

Uses only the standard library. Check your setup with: python mpesa.py
"""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

SANDBOX = "https://sandbox.safaricom.co.ke"     # deliberately not configurable by .env
NAIROBI = timezone(timedelta(hours=3))
REASONS = {"1": "not enough money", "1032": "customer cancelled",
           "1037": "customer didn't respond", "2001": "wrong PIN"}


class PaymentRejected(Exception):
    """M-Pesa clearly said no. Nothing was sent, so trying again is safe."""


class PaymentUnknown(Exception):
    """We can't tell whether the request went through. Trying again is NOT safe."""


def load_env(path=".env"):
    """Read KEY=value lines from .env without overwriting real environment variables."""
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep and value.strip() and not key.startswith("#"):
                    os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def clean_phone(phone):
    """0712345678, +254712345678 and 254712345678 all become 254712345678."""
    digits = re.sub(r"[\s+-]", "", str(phone))
    if digits.startswith("0"):
        digits = "254" + digits[1:]
    if not re.fullmatch(r"254[17]\d{8}", digits):
        raise PaymentRejected(f"'{phone}' is not a Kenyan mobile number.")
    return digits


class Mpesa:
    label = "(M-PESA SANDBOX)"

    def __init__(self, key, secret, passkey, shortcode="174379",
                 callback="https://example.com/mpesa", base=SANDBOX, timeout=30):
        self.key, self.secret, self.passkey = key, secret, passkey
        self.shortcode, self.callback = shortcode, callback
        self.base, self.timeout = base, timeout
        self._token, self._expires = None, 0

    @classmethod
    def from_env(cls):
        env = os.environ
        missing = [k for k in ("MPESA_CONSUMER_KEY", "MPESA_CONSUMER_SECRET", "MPESA_PASSKEY")
                   if not env.get(k)]
        if missing:
            raise SystemExit(f"Add these to .env first: {', '.join(missing)}")
        return cls(env["MPESA_CONSUMER_KEY"], env["MPESA_CONSUMER_SECRET"], env["MPESA_PASSKEY"],
                   env.get("MPESA_SHORTCODE", "174379"),
                   env.get("MPESA_CALLBACK_URL", "https://example.com/mpesa"))

    def _call(self, path, auth, body=None):
        """Return (HTTP status, JSON). Raises OSError or ValueError if there's no clear answer."""
        request = urllib.request.Request(
            self.base + path, data=json.dumps(body).encode() if body else None,
            headers={"Authorization": auth, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def token(self):
        if time.time() >= self._expires:
            basic = base64.b64encode(f"{self.key}:{self.secret}".encode()).decode()
            try:
                _, data = self._call("/oauth/v1/generate?grant_type=client_credentials",
                                     f"Basic {basic}")
                self._token = data["access_token"]
                self._expires = time.time() + int(data["expires_in"]) - 60
            except (OSError, ValueError, KeyError) as e:   # no payment was attempted yet
                raise PaymentRejected("Could not sign in to M-Pesa. Check the key and secret, "
                                      "and your internet connection.") from e
        return self._token

    def _signed(self):
        stamp = datetime.now(NAIROBI).strftime("%Y%m%d%H%M%S")
        password = base64.b64encode(f"{self.shortcode}{self.passkey}{stamp}".encode()).decode()
        return {"BusinessShortCode": self.shortcode, "Password": password, "Timestamp": stamp}

    def request(self, phone, amount):
        """Ask the customer's phone for payment. Returns an id to check later."""
        phone, auth = clean_phone(phone), f"Bearer {self.token()}"
        try:
            status, data = self._call("/mpesa/stkpush/v1/processrequest", auth, {
                **self._signed(), "TransactionType": "CustomerPayBillOnline", "Amount": amount,
                "PartyA": phone, "PartyB": self.shortcode, "PhoneNumber": phone,
                "CallBackURL": self.callback, "AccountReference": "Biashara",
                "TransactionDesc": "Shop order"})
        except (OSError, ValueError) as e:
            raise PaymentUnknown("No clear answer from M-Pesa.") from e
        if str(data.get("ResponseCode")) == "0" and data.get("CheckoutRequestID"):
            return data["CheckoutRequestID"]
        if status >= 500:
            raise PaymentUnknown(data.get("errorMessage", "M-Pesa had a server error."))
        raise PaymentRejected(data.get("errorMessage") or data.get("ResponseDescription")
                              or "M-Pesa refused the request.")

    def status(self, checkout_id):
        """Returns ("paid" | "pending" | "failed", reason). Unclear answers stay pending."""
        try:
            _, data = self._call("/mpesa/stkpushquery/v1/query", f"Bearer {self.token()}",
                                 {**self._signed(), "CheckoutRequestID": checkout_id})
        except (OSError, ValueError, PaymentRejected):
            return "pending", "couldn't reach M-Pesa"
        code = data.get("ResultCode")
        if code is None or str(code) == "4999":     # still being processed
            return "pending", data.get("errorMessage") or data.get("ResultDesc") or "waiting"
        if str(code) == "0":
            return "paid", ""
        return "failed", REASONS.get(str(code), data.get("ResultDesc", f"code {code}"))


if __name__ == "__main__":
    load_env()
    mpesa = Mpesa.from_env()
    phone = os.environ.get("MPESA_TEST_PHONE", "254708374149")
    try:
        mpesa.token()
        print("1. Signed in to the M-Pesa sandbox.")
        checkout = mpesa.request(phone, 1)
        print(f"2. Sandbox accepted a KES 1 request for {phone}: {checkout}")
    except (PaymentRejected, PaymentUnknown) as e:
        raise SystemExit(f"Stopped: {e}")
    for _ in range(12):
        time.sleep(5)
        state, reason = mpesa.status(checkout)
        print(f"3. {state} {reason}".rstrip())
        if state != "pending":
            break
