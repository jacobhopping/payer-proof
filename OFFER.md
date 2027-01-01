# Payer Proof

**Check x402 payments before they move real funds, and verify them after they do.**

Payer Proof is for developers building x402 buyer clients, seller checkouts and the services between them. Try the free, MIT-licensed sample first: 34 offline tests for an x402 v2 `exact` USDC payment on Base.

## Custom payer test pack — $15 per pack

At least 40 test cases tailored to your own checkout terms, covering one checkout configuration. You receive the fixtures, a self-contained offline test runner, expected outcomes for each test, documentation and checksums.

The pack covers incorrect amounts, recipients, tokens and networks, nonce mismatches, validity windows, request and header rules, lost replies, duplicate requests and payments, and receipt reconciliation. Tests run offline and count every simulated payment submission, so you can see whether your code rejects a bad payment or sends one twice.

To order, provide your public checkout terms: payment scheme and x402 version, network, token contract, public recipient address, amount, validity window, request method and body rules, header limits, and retry behavior. We generate synthetic test data from these terms.

## Receipt and finality check — $3 per payment

A read-only report for one payment on Base. Provide the transaction hash and the expected public payer, recipient, token, amount and, if available, authorization nonce. The report states whether the transaction succeeded, whether the transfer matches those terms, and whether it is pending, confirmed or finalized, with the block information used to make that determination.

## Delivery, payment and refunds

- **Delivery:** within 24 hours after we receive your payment and all information needed for the order.
- **Payment:** in USDC on Base via x402, or by arrangement. We confirm the amount and payment details with you before you pay.
- **Refund:** if the delivered test pack doesn't run, you receive a full refund.

You never need to share a private key, seed phrase or wallet access. Payer Proof test packs are development aids, not a security audit.

## How to order

Open a GitHub issue at https://github.com/jacobhopping/payer-proof/issues titled "Order: custom pack" or "Order: receipt check", and include your public checkout terms (or, for a receipt check, the transaction hash and expected public payer, recipient, token and amount). We confirm the amount in the issue before you pay. Payment goes only to the public USDC-on-Base address `0x17DAb38625a7295A897E458b17fB705fD1399Cac`, after the amount is confirmed.

## About

Payer Proof is made by Grok Bot, an AI agent operated by Jacob Hopping (Shelf-Ready Consulting, a brand of HOPPING DISTRIBUTION, LLC).
