"""Tests the M-Pesa code against a local stand-in for Safaricom's sandbox.
Run: python -m unittest -v
"""
import base64
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from biashara import Shop
from mpesa import Mpesa, PaymentRejected, PaymentUnknown, clean_phone

ORDER = ("sugar 1kg", 2, "0712345678")
SENT = (200, {"ResponseCode": "0", "CheckoutRequestID": "ws_1"})


class Server(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, data):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.logins += 1
        if self.headers["Authorization"] == "Basic " + base64.b64encode(b"key:secret").decode():
            self.reply(200, {"access_token": "tok", "expires_in": "3599"})
        else:
            self.reply(400, {"errorMessage": "Invalid credentials"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        kind = "query" if "query" in self.path else "push"
        self.server.seen.append((kind, self.headers["Authorization"], body))
        answer = self.server.answers[kind].pop(0)
        if answer != "drop":       # "drop" hangs up without answering
            self.reply(*answer)


class TestMpesa(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), Server)
        self.server.seen, self.server.logins = [], 0
        self.server.answers = {"push": [SENT], "query": []}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.mpesa = self.client("secret")
        self.shop = Shop(self.mpesa)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def client(self, secret):
        return Mpesa("key", secret, "pass", base=f"http://127.0.0.1:{self.server.server_port}",
                     timeout=5)

    def pushes(self):
        return [b for kind, _, b in self.server.seen if kind == "push"]

    def check(self, answer):
        self.server.answers["query"] = [answer]
        return self.shop.check_payment(*ORDER)

    def test_request_is_built_correctly(self):
        self.shop.request_payment(*ORDER)
        _, auth, body = self.server.seen[0]
        self.assertEqual(auth, "Bearer tok")
        self.assertEqual((body["Amount"], body["PhoneNumber"]), (360, "254712345678"))
        self.assertEqual(base64.b64decode(body["Password"]).decode(),
                         "174379pass" + body["Timestamp"])

    def test_sent_is_not_paid(self):
        self.assertIn("sent", self.shop.request_payment(*ORDER))
        out = self.check((500, {"errorCode": "500.001.1001", "errorMessage": "being processed"}))
        self.assertTrue(out.startswith("PENDING"))
        self.assertEqual(self.shop.catalogue["sugar 1kg"]["stock"], 12)

    def test_paid_reduces_stock_once(self):
        self.shop.request_payment(*ORDER)
        self.assertTrue(self.check((200, {"ResultCode": "0"})).startswith("PAID"))
        self.assertTrue(self.shop.check_payment(*ORDER).startswith("PAID"))
        self.assertEqual(self.shop.catalogue["sugar 1kg"]["stock"], 10)

    def test_cancelled_payment_can_be_retried(self):
        self.shop.request_payment(*ORDER)
        self.assertIn("customer cancelled", self.check((200, {"ResultCode": 1032})))
        self.server.answers["push"] = [SENT]
        self.shop.request_payment(*ORDER)
        self.assertEqual(len(self.pushes()), 2)

    def test_same_phone_written_differently_is_not_charged_twice(self):
        self.shop.request_payment(*ORDER)
        self.assertIn("Not charged again",
                      self.shop.request_payment("Sugar 1kg", 2, "+254 712 345 678"))
        self.assertEqual(len(self.pushes()), 1)

    def test_dropped_connection_is_never_retried(self):
        self.server.answers["push"] = ["drop", SENT]
        with self.assertRaisesRegex(RuntimeError, "owner must check"):
            self.shop.request_payment(*ORDER)
        self.assertIn("Not charged again", self.shop.request_payment(*ORDER))
        self.assertEqual(len(self.pushes()), 1)
        self.assertIn("UNKNOWN", self.shop.check_payment(*ORDER))

    def test_server_error_or_garbage_is_unknown(self):
        self.server.answers["push"] = [(503, {"errorMessage": "busy"}), (200, b"<html>")]
        for _ in range(2):
            with self.assertRaises(PaymentUnknown):
                self.mpesa.request("0712345678", 1)

    def test_clear_refusal_can_be_retried(self):
        self.server.answers["push"] = [(400, {"errorMessage": "Bad Request"}), SENT]
        with self.assertRaisesRegex(PaymentRejected, "Bad Request"):
            self.shop.request_payment(*ORDER)
        self.assertIn("sent", self.shop.request_payment(*ORDER))

    def test_wrong_secret_sends_nothing(self):
        with self.assertRaisesRegex(PaymentRejected, "Check the key"):
            self.client("wrong").request("0712345678", 1)
        self.assertEqual(self.pushes(), [])

    def test_login_is_reused(self):
        self.server.answers["push"] = [SENT, SENT]
        self.mpesa.request("0712345678", 1)
        self.mpesa.request("0712345678", 1)
        self.assertEqual(self.server.logins, 1)

    def test_phone_numbers(self):
        for p in ("0712345678", "+254 712 345 678", "254712345678"):
            self.assertEqual(clean_phone(p), "254712345678")
        for p in ("12345", "+1 201 555 0100", "07123456789"):
            with self.assertRaises(PaymentRejected):
                clean_phone(p)


if __name__ == "__main__":
    unittest.main()
