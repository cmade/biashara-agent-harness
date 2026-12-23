# Biashara AI: an agent harness that handles money safely

A shop assistant for small businesses in Kenya. It checks stock, quotes prices and requests payments. The model can only *ask* to use a tool. The harness decides whether it runs.

**Live demo:** https://cmade.github.io/biashara-agent-harness/ (you play the fooled AI)

**Status:** early build. It runs in the terminal with a real Claude model. Payments use Safaricom's M-Pesa sandbox when you add keys, and fake payments when you don't. No real money moves. WhatsApp is not connected yet.

## How it works

```
customer message -> model -> asks for a tool -> harness checks it -> tool runs
                      ^                                                 |
                      +------------------- result ----------------------+
```

The loop repeats until the model answers in plain text or reaches the step limit.

## Design decisions

| Risk | What the code does |
|---|---|
| Someone talks the model into a lower price | The price comes from the catalogue. The payment tool has no price input. |
| The model requests a payment nobody approved | `request_payment` is blocked until a person approves it. |
| The model repeats the same request | An identical pending order is not charged again. |
| "Request sent" gets mistaken for "paid" | `check_payment` asks M-Pesa. The agent is told to say "paid" only when it answers PAID. |
| The connection drops mid-request | The order is marked unknown and never requested again. A person checks it. |
| A tool fails or doesn't exist | The error goes back to the model, and the agent keeps running. |
| The model loops forever | The run stops after `max_steps` and hands off to a person. |

## Run it

Create a file called `.env` in this folder. It is already in `.gitignore`, so git won't upload it.

```
ANTHROPIC_API_KEY=

# From a sandbox app at developer.safaricom.co.ke. Leave these empty to use fake payments.
MPESA_CONSUMER_KEY=
MPESA_CONSUMER_SECRET=
MPESA_PASSKEY=
MPESA_SHORTCODE=174379
MPESA_TEST_PHONE=254708374149
```

Then:

```
pip install anthropic
python mpesa.py       # checks your M-Pesa sandbox keys with a KES 1 test request
python biashara.py    # chat with the shop
```

## Test it

```
python -m unittest -v
```

The 19 tests need no keys. They use a scripted stand-in for the model and a local stand-in for M-Pesa, so they check this code, not Claude's replies or Safaricom's service.

## Attack it

```
python attack_demo.py
```

This swaps in a scripted model that has already been fooled and lets it misbehave four ways. It needs no API key. It shows what the harness stops, not how often a real model gets fooled.

## Known limits

- Orders and conversations are kept in memory and are lost on restart.
- A customer can't repeat an identical order until the first one is paid or fails.
- It asks M-Pesa for the payment result instead of receiving a callback. A production version should do both.
- Approval happens in the terminal. A real shop owner would need it on their phone.

## Files

- `harness.py`: the agent loop, tool checks and approvals
- `biashara.py`: the shop, its tools and the terminal chat
- `mpesa.py`: M-Pesa Express on Safaricom's sandbox
- `test_agent.py`, `test_mpesa.py`: the tests
- `attack_demo.py`: four attacks by a fooled model
- `index.html`: the demo site, which runs the Python files in the browser
