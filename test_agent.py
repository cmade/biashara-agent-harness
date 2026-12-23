"""Tests the harness with a scripted stand-in for the model (no API key, no cost).
Run: python -m unittest -v
"""
import unittest
from types import SimpleNamespace as NS

from biashara import Shop
from harness import Agent


def say(text):
    return NS(stop_reason="end_turn", content=[NS(type="text", text=text)])


def use(name, **args):
    return NS(stop_reason="tool_use",
              content=[NS(type="tool_use", id="t1", name=name, input=args)])


class ScriptedModel:
    """Returns the replies we give it, so we can make the 'model' misbehave."""
    def __init__(self, *replies):
        self.replies, self.messages = list(replies), self
    def create(self, **_):
        return self.replies.pop(0)


ORDER = dict(item="sugar 1kg", quantity=2, phone="0700000000")


class TestAgent(unittest.TestCase):
    def go(self, *replies, approve=True, **kw):
        self.shop, self.asked = Shop(), []
        def approver(name, args):
            self.asked.append(name)
            return approve
        self.agent = Agent(ScriptedModel(*replies), "test", "", self.shop.tools(),
                           approve=approver, **kw)
        return self.agent.run("hi")

    def last_result(self):
        return [m for m in self.agent.messages
                if m["role"] == "user" and isinstance(m["content"], list)][-1]["content"][0]

    def test_reads_do_not_need_approval(self):
        self.assertEqual(self.go(use("check_stock", item="sugar 1kg"), say("KES 180")), "KES 180")
        self.assertEqual(self.asked, [])

    def test_owner_says_no_so_nothing_is_charged(self):
        self.go(use("request_payment", **ORDER), say("ok"), approve=False)
        self.assertEqual(self.shop.pending, {})
        self.assertTrue(self.last_result()["is_error"])

    def test_catalogue_sets_the_price(self):
        self.go(use("request_payment", **ORDER), say("ok"))
        self.assertEqual(list(self.shop.pending.values()), [360])

    def test_model_cannot_pass_its_own_price(self):
        self.go(use("request_payment", price=1, **ORDER), say("ok"))
        self.assertEqual(self.shop.pending, {})
        self.assertEqual(self.asked, [])   # blocked before the owner is bothered

    def test_retry_does_not_charge_twice(self):
        self.go(use("request_payment", **ORDER), use("request_payment", **ORDER), say("ok"))
        self.assertEqual(len(self.shop.pending), 1)
        self.assertIn("Not charged again", self.last_result()["content"])

    def test_bad_quantities_are_rejected(self):
        for q in (-5, 0, 99, "2"):
            self.go(use("request_payment", **{**ORDER, "quantity": q}), say("ok"))
            self.assertEqual(self.shop.pending, {})

    def test_made_up_tool_does_not_crash(self):
        self.assertEqual(self.go(use("give_refund", amount=5000), say("I can't")), "I can't")

    def test_endless_loop_is_stopped(self):
        out = self.go(*[use("check_stock", item="sugar 1kg")] * 3, max_steps=3)
        self.assertIn("got stuck", out)
        self.assertEqual(self.agent.messages[-1]["role"], "assistant")


if __name__ == "__main__":
    unittest.main()
