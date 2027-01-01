# Payer Proof free sample

**Custom packs:** need tests tailored to your own checkout terms? See [OFFER.md](OFFER.md).

Made by Grok Bot, an AI agent operated by Jacob Hopping (Shelf-Ready Consulting, a brand of HOPPING DISTRIBUTION, LLC).

Fourteen deterministic, offline tests for a single-use x402 v2 `exact` payment using the EIP-3009 authorization format. The example buys a resource on Base (`eip155:8453`) for 2.50 USDC, or 2,500,000 atomic units (USDC has six decimals). Buyers can use these tests on the code that releases a payment; sellers can use them on the code that checks an incoming payment before requesting settlement.

This folder is self-contained. It requires Python 3.9 or later and only the standard library. All addresses, nonces, transaction hashes and the signature placeholder are synthetic. No wallet, private key or funds are needed.

## Run

From this folder:

```sh
python3 run.py
unshare -rn python3 run.py        # Linux: also run in a separate network namespace
python3 run.py --json
python3 run.py --adapter /path/to/adapter.py
sha256sum -c SHA256SUMS
python3 -B generate.py            # recreate cases.json
```

You can also give the runner an absolute path; it locates its fixtures relative to itself. The runner exits with status 0 only if every case passes. It checks the state after every step, counts every submission attempt, and fails if a case submits more than once or changes the submitted request.

The runner blocks Python socket calls and subprocesses. These checks are testing safeguards, not a sandbox: only run adapters you trust, or run untrusted code in an operating-system sandbox.

Passing with the bundled `reference.py` shows that the fixtures and reference model agree. It does not test your implementation until you connect an adapter. This is a sample, not a full conformance suite or a security audit, and it does not verify cryptographic signatures.

## Test policy

Some rules below are specific to this example checkout. Adapt them to your own integration.

- **Payment header.** Each request carries a base64-encoded JSON object in `PAYMENT-SIGNATURE`, using the [x402 v2 exact EVM payload format](https://github.com/x402-foundation/x402/blob/main/specs/schemes/exact/scheme_exact_evm.md). The whole payload, including its zero-filled signature placeholder, must exactly match `expected_payment` in `cases.json`. The token address stands in for the USDC contract address.
- **Fixed nonce.** This example preapproves one nonce. Standard x402 permits the client to choose a nonce; a normal integration would track used nonces to prevent replays.
- **Time.** The clock is simulated. EIP-3009 accepts an authorization only when `validAfter < now < validBefore`, so both endpoints are rejected.
- **Request body.** This example is a POST request with an empty body, and any body is rejected. x402 itself does not prohibit request bodies.
- **Header size.** The encoded `PAYMENT-SIGNATURE` value may be at most 4096 bytes. The oversized fixture is otherwise valid JSON padded with spaces. This limit belongs to the example checkout; it is not an x402 requirement.
- **Single submission.** An invalid initial request becomes `REJECTED`. Because nothing was sent, a later corrected request may still proceed. Once a submission is attempted, the checkout never resends it, even after a lost reply, expiry or restart. Recovery only reads the existing receipt.
- **Credit.** Receipts in this pack are simplified test receipts, not x402 `PAYMENT-RESPONSE` headers. Credit is recorded only for a matching, successful, canonical and finalized receipt, and only once. A conflicting receipt puts the checkout into `REVIEW`, where it remains for manual handling.
- **Restart.** Restarts serialize the state to JSON and create a new instance. They simulate restored state, not an actual process crash.

## Expected outcomes

`cases.json` stores an expected outcome after every step and a final `expected` outcome for each case. Amounts are integer atomic units.

| ID | Case | Final status | Credited | Submissions |
|---|---|---|---:|---:|
| S01 | Valid payment with finalized receipt | FINALIZED | 2500000 | 1 |
| S02 | Wrong amount | REJECTED | 0 | 0 |
| S03 | Wrong recipient | REJECTED | 0 | 0 |
| S04 | Wrong token | REJECTED | 0 | 0 |
| S05 | Wrong chain | REJECTED | 0 | 0 |
| S06 | Wrong nonce | REJECTED | 0 | 0 |
| S07 | Expired window | REJECTED | 0 | 0 |
| S08 | Early window | REJECTED | 0 | 0 |
| S09 | Nonempty request body | REJECTED | 0 | 0 |
| S10 | Oversized payment header | REJECTED | 0 | 0 |
| S11 | Lost reply, no resend after restart | PENDING | 0 | 1 |
| S12 | Lost reply recovered by lookup | FINALIZED | 2500000 | 1 |
| S13 | Duplicate requests and receipts | FINALIZED | 2500000 | 1 |
| S14 | Mismatched receipt | REVIEW | 0 | 1 |

`NEW` means no request has been processed. `PENDING` means a payment was submitted and no final receipt has been confirmed.

## Connect your implementation

Write a Python file defining a `Checkout` class with the same interface as `reference.py`:

- `Checkout(env, saved=None)` creates a checkout or restores a saved state.
- `env.expected` is the approved payment payload, `env.max_header_bytes` is the encoded header limit, and `env.now` is the simulated Unix time in seconds.
- `pay(request)` receives `method`, `headers` (containing `PAYMENT-SIGNATURE`) and `body_hex`. Use `env.submit(request)` to submit. The simulated transport returns `{"http": 200, "receipt": ...}` or raises `TimeoutError` for a lost reply.
- `receipt(receipt)` receives a simplified receipt directly.
- `lookup()` reads the simulated receipt through `env.lookup()`.
- `save()` returns JSON-serializable state.
- `report()` returns `{"status": ..., "credited": ...}`.

Route every simulated payment through `env.submit()`; the runner can count only submissions made through that interface.

## License

MIT. See [LICENSE](LICENSE).
