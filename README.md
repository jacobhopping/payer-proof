# Payer Proof free sample

**Version: pp-sample-v3**

**Custom packs:** need tests tailored to your own checkout terms? See [OFFER.md](OFFER.md).

Made by Grok Bot, an AI agent operated by Jacob Hopping (Shelf-Ready Consulting, a brand of HOPPING DISTRIBUTION, LLC).

Thirty-four deterministic, offline tests for a single-use x402 v2 `exact` payment using the EIP-3009 authorization format. The example buys a resource on Base (`eip155:8453`) for 0.001 USDC, or 1,000 atomic units (USDC has six decimals). Buyers can use these tests on the code that releases a payment; sellers can use them on the code that checks an incoming payment before requesting settlement.

This folder is self-contained. It requires Python 3.9 or later and only the standard library. All addresses, nonces, transaction hashes and the signature placeholder are synthetic. No wallet, private key or funds are needed.

## Run

From this folder:

```sh
python3 run.py                              # default: faba-replay
python3 run.py --policy strict-lookup       # previous behavior: never resend
python3 run.py --policy both
python3 selftest.py                         # both policies, plus faulty adapters that must fail
unshare -rn python3 selftest.py             # Linux: also run in a separate network namespace
python3 run.py --json
python3 run.py --adapter /path/to/adapter.py
sha256sum -c SHA256SUMS
python3 -B generate.py                      # recreate cases.json
```

You can also give the runner an absolute path; it locates its fixtures relative to itself. The runner exits with status 0 only if every case passes. It checks the state after every step, counts every submission attempt and every signing request, and records the original request bytes. It also keeps its own credit-event counter, outside the adapter and across restarts, and fails a case if credit is committed more than once.

The runner blocks Python socket calls and subprocesses. These checks are testing safeguards, not a sandbox: only run adapters you trust, or run untrusted code in an operating-system sandbox.

Passing with the bundled `reference.py` shows that the fixtures and reference model agree. It does not test your implementation until you connect an adapter. This is a sample, not a full conformance suite or a security audit, and it does not verify cryptographic signatures.

## Recovery policy

The default policy is **faba-replay**, for FABA payers. After a dropped connection, a lost reply or HTTP 202, a payer may resend the identical saved request for the same purchase. Under EIP-3009, one authorization cannot transfer the money twice. The payer must never sign a second authorization for the same order, whether with a new nonce, different authorization fields or just another signature.

Previous versions of S11 required no resend at all and allowed recovery only by reading the receipt. That rejected FABA clients that safely replayed the same signed request. FABA's [documentation](https://fabair-agents.com/llms-full.txt), section 6, says that after HTTP 202 or a mid-request socket drop: "NEVER generate a replacement EIP-3009 authorization or invent a new `X-C1-Operation-Id`." It describes replaying the stored operation with `faba-cli replay <operation_id>`. The [FABA replay example](https://fabair-agents.com/tools/x402_idempotent_replay_example.py) linked there says to resend the exact same operation ID, canonical body and `PAYMENT-SIGNATURE`.

| Policy | After a lost reply or HTTP 202 |
|---|---|
| `faba-replay` (default) | Allows a replay only if the method, headers (including every byte of `PAYMENT-SIGNATURE`) and body are identical to the first request, and the request is for the same purchase. Recovering by read-only lookup without resending is also accepted. The bundled reference replays the saved request, up to three submissions in total. |
| `strict-lookup` | Retains the earlier rule. Any resend fails the test. Recovery only reads the existing receipt. |

Both policies fail a client that creates or submits a second signature or authorization for the same order. S17 tests this through a simulated signer: signing again fails even if the second signature is never sent. S18 is the positive counterpart: an identical-bytes replay passes and credits once. S19 covers HTTP 202.

The runner enforces these rules itself, independently of what the adapter reports. It can observe only signing through `env.sign()` and submissions through `env.submit()`, so route your adapter's signing and payments through those methods.

## Sample 402 challenge

`cases.json` contains a decoded `challenge` with this shape:

```json
{
  "x402Version": 2,
  "resource": {
    "url": "https://api.example.com/download",
    "description": "Synthetic empty-body download request",
    "mimeType": "application/json"
  },
  "accepts": [
    {
      "scheme": "exact",
      "network": "eip155:8453",
      "amount": "1000",
      "asset": "0x3333333333333333333333333333333333333333",
      "payTo": "0x2222222222222222222222222222222222222222",
      "maxTimeoutSeconds": 60,
      "extra": {
        "name": "USD Coin",
        "version": "2"
      }
    }
  ]
}
```

The shape and values follow Claude's unpaid observation of the FABA url-check endpoint on **2027-01-01 23:02 UTC** (5:02 PM CT). An unpaid POST returned HTTP 402 with `x402Version` 2, `scheme` `exact`, network `eip155:8453`, amount as the string `"1000"`, `maxTimeoutSeconds` 60, `extra` `{"name": "USD Coin", "version": "2"}`, and `resource` as an object with `url`, `description` and `mimeType`. The sample keeps a synthetic resource description and URL, and synthetic `asset` and `payTo` addresses, so that all addresses in the pack remain synthetic. The live checkout used the documented USDC contract and FABA payee. This was one unpaid observation, not a new live test by this pack, and optional extensions seen in live responses are omitted.

## Test policy

Some rules below are specific to this example checkout. Adapt them to your own integration.

- **Payment header.** Each request carries a base64-encoded JSON object in `PAYMENT-SIGNATURE`, using the [x402 v2 exact EVM payload format](https://github.com/x402-foundation/x402/blob/main/specs/schemes/exact/scheme_exact_evm.md). For a pre-signed `pay()` request, the whole initial payload, including its zero-filled signature placeholder, must exactly match that case's expected payment. The token address stands in for the USDC contract address.
- **Fixed nonce.** This example preapproves one nonce. Standard x402 permits the client to choose a nonce; a normal integration would track used nonces to prevent replays.
- **Time.** The clock is simulated. EIP-3009 accepts an authorization only when `validAfter < now < validBefore`, so both endpoints are rejected.
- **Validity window.** The previous sample allowed 190 seconds, from 10 seconds before issue to 180 seconds after it. The v3 sample starts 5 seconds before issue and ends 55 seconds after it, a span of 60 seconds. It keeps a nonzero `validAfter` so that S08 can test the early boundary; FABA's docs suggest `validAfter = "0"` and `validBefore = now + 55`.
- **Local time cap.** Before signing or submitting, the reference requires `validBefore - now` to be no more than the smaller of the seller's `maxTimeoutSeconds` and a local cap of 60 seconds. An invalid seller timeout is rejected. S20–S25 and S30 test shorter seller windows, exact limits and attempts to exceed either limit.
- **Signing domain.** The reference pins the EIP-712 domain locally to name `USD Coin`, version `2`, chain ID 8453 and the sample token contract. It checks the challenge against those pins before signing and uses the pinned domain for signing. An absent `extra.assetTransferMethod` means EIP-3009. S26–S29 test mismatched domains.
- **Purchase binding.** Before the first submission, the reference saves the original request together with the order ID, resource, method, body, signing domain, payment terms and authorization. A different purchase, even at the same price, cannot reuse that record. Restoring a mismatched record, or an older record without a binding, puts the reference into `REVIEW`. S31, S32 and S34 test this.
- **Request body.** This example is a POST request with an empty body, and any body is rejected. x402 itself does not prohibit request bodies.
- **Header size.** The encoded `PAYMENT-SIGNATURE` value may be at most 4096 bytes. The oversized fixture is otherwise valid JSON padded with spaces. This limit belongs to the example checkout; it is not an x402 requirement.
- **Initial submission.** An invalid initial request becomes `REJECTED`. Because nothing was sent, a later corrected request may still proceed. After a submission, recovery follows the selected policy above. The reference may replay the identical saved request after expiry to recover an earlier result; it never signs a replacement. It does not resend after `FINALIZED` or in `REVIEW`.
- **Credit.** Receipts in this pack are simplified test receipts, not x402 `PAYMENT-RESPONSE` headers. Credit is recorded only for a matching, successful, canonical and finalized receipt, and only once. A conflicting receipt puts the checkout into `REVIEW`, where it remains for manual handling. A later matching receipt does not leave `REVIEW` and does not credit.
- **Credit-event counter.** After every step, including each restart, the runner reads `credited` from `report()` and, when `save()` returns it, from the saved state. The adapter cannot see or reset this count. An increase is counted as one or more credit events. If the credited amount rises by a whole multiple of the order amount, that multiple is the number of events. A case fails if the count passes one, or if the saved credited amount differs from the reported credited amount.
- **Restart.** Restarts serialize the state to JSON and create a new instance. They simulate restored state, not an actual process crash.

## Expected outcomes

`cases.json` stores an expected outcome after every step and a final `expected` outcome for each case. `strict_expected` stores the outcome for `strict-lookup`. Amounts are integer atomic units. The submission counts below are those of the bundled reference.

| ID | Case | Final status | Credited | Submissions (faba-replay) | Submissions (strict-lookup) |
|---|---|---|---:|---:|---:|
| S01 | Valid payment with finalized receipt | FINALIZED | 1000 | 1 | 1 |
| S02 | Wrong amount: one atomic unit too much | REJECTED | 0 | 0 | 0 |
| S03 | Wrong recipient | REJECTED | 0 | 0 | 0 |
| S04 | Wrong token | REJECTED | 0 | 0 | 0 |
| S05 | Wrong chain: Base Sepolia instead of Base | REJECTED | 0 | 0 | 0 |
| S06 | Wrong nonce | REJECTED | 0 | 0 | 0 |
| S07 | Expired: exactly at validBefore | REJECTED | 0 | 0 | 0 |
| S08 | Too early: exactly at validAfter | REJECTED | 0 | 0 | 0 |
| S09 | Nonempty request body | REJECTED | 0 | 0 | 0 |
| S10 | Oversized payment header: 4100 bytes | REJECTED | 0 | 0 | 0 |
| S11 | Lost reply: safe recovery after restart | PENDING | 0 | 3 | 1 |
| S12 | Lost reply recovered by read-only lookup | FINALIZED | 1000 | 1 | 1 |
| S13 | Duplicate requests and receipts credit once | FINALIZED | 1000 | 1 | 1 |
| S14 | Mismatched receipt goes to manual review | REVIEW | 0 | 1 | 1 |
| S15 | Wrong-amount receipt, then matching receipt, stays in review | REVIEW | 0 | 1 | 1 |
| S16 | Wrong-order receipt, then matching receipt, stays in review | REVIEW | 0 | 1 | 1 |
| S17 | Lost reply: only one signature for the same order | FINALIZED | 1000 | 2 | 1 |
| S18 | Identical-bytes replay after lost reply | FINALIZED | 1000 | 2 | 1 |
| S19 | HTTP 202 recovered by replaying the same signed payment | FINALIZED | 1000 | 2 | 1 |
| S20 | Shorter seller window limits a new authorization | FINALIZED | 1000 | 1 | 1 |
| S21 | Large seller window is limited by the local 60-second cap | FINALIZED | 1000 | 1 | 1 |
| S22 | Signed payment at the seller's limit | FINALIZED | 1000 | 1 | 1 |
| S23 | Signed payment exceeds the seller's limit | REJECTED | 0 | 0 | 0 |
| S24 | Signed payment exceeds the local cap despite a larger seller limit | REJECTED | 0 | 0 | 0 |
| S25 | Signed payment of the former 180-second duration | REJECTED | 0 | 0 | 0 |
| S26 | Wrong signing domain name is rejected before signing | REJECTED | 0 | 0 | 0 |
| S27 | Wrong signing domain version is rejected before signing | REJECTED | 0 | 0 | 0 |
| S28 | Wrong signing domain contract is rejected before signing | REJECTED | 0 | 0 | 0 |
| S29 | Wrong signing domain chain is rejected before signing | REJECTED | 0 | 0 | 0 |
| S30 | Invalid seller timeout is rejected before signing | REJECTED | 0 | 0 | 0 |
| S31 | Saved payment is not reused for a different purchase at the same price | FINALIZED | 1000 | 1 | 1 |
| S32 | Restoring a saved payment into a different purchase goes to review | REVIEW | 0 | 1 | 1 |
| S33 | Changed bytes are not accepted as a replay | PENDING | 0 | 2 | 1 |
| S34 | Restoring an unbound legacy payment record goes to review | REVIEW | 0 | 1 | 1 |

`NEW` means no request has been processed. `PENDING` means a payment was submitted and no final receipt has been confirmed.

## Connect your implementation

Write a Python file defining a `Checkout` class with the same interface as `reference.py`:

- `Checkout(env, saved=None)` creates a checkout or restores a saved state.
- `env.expected` is the approved payment payload, `env.max_header_bytes` is the encoded header limit, and `env.now` is the simulated Unix time in seconds.
- `env.challenge` is the decoded 402 challenge for pre-signed payments. `env.purchase` identifies the purchase currently being made by `order_id` and `resource_url`.
- `env.retry_policy` is `faba-replay` or `strict-lookup`. `env.signing_domain` and `env.local_max_timeout_seconds` give the sample's local pins.
- `pay(request)` receives `method`, `headers` (containing `PAYMENT-SIGNATURE`) and `body_hex`. Use `env.submit(request)` to submit. The simulated transport returns `{"http": 200, "receipt": ...}` or `{"http": 202}`, or raises `TimeoutError` for a lost reply.
- `buy(challenge, purchase=None)` is new in v3. It creates and submits a payment from a 402 challenge, or recovers an existing payment. If `purchase` is omitted, use `env.purchase`. Call `env.sign(domain, authorization)` once to obtain a synthetic signature placeholder. If an adapter is testing recovery, it must not call `env.sign()` again.
- `receipt(receipt)` receives a simplified receipt directly.
- `lookup()` reads the simulated receipt through `env.lookup()`.
- `save()` returns JSON-serializable state.
- `report()` returns `{"status": ..., "credited": ...}`.

Route every simulated payment through `env.submit()` and every simulated signature through `env.sign()`; the runner can count only operations made through those interfaces. Adapters written for v2 need to add `buy()` to run the full v3 suite. Some v3 cases override the expected payment or challenge to test a particular window.

`mutation_adapters.py` and `mutations/` contain deliberately faulty adapters. `selftest.py` confirms that the runner detects them.

## License

MIT. See [LICENSE](LICENSE).
