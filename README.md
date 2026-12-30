# Solana Token Diff

**See exactly which tokens moved.**

Turn saved Solana transaction JSON into precise, account-level SPL token balance changes. Works offline with Python 3.11 and the standard library.

Built for **Superteam UK Internships with Startups**.

## Why this exists

A payment backend needs to check whether a recipient's token balance increased. A swap developer needs to inspect the amounts spent and received. A wallet engineer needs a reproducible transaction fixture for a regression test.

Solana transaction metadata provides separate pre-transaction and post-transaction token balance arrays. Their entries can appear in different orders, and an account may appear on only one side. Comparing array positions or rounded UI amounts can produce misleading results.

Solana Token Diff matches entries by account index and mint, then calculates exact changes using raw integer amounts.

## Quick start

Save `solana_token_diff.py` locally. No installation, API key, wallet, or network connection is required.

```bash
python solana_token_diff.py transaction.json
python solana_token_diff.py transaction.json --json
python solana_token_diff.py transaction.json --owner YOUR_WALLET_ADDRESS
python solana_token_diff.py transaction.json --mint YOUR_MINT_ADDRESS
```

Read from standard input on Unix-like systems.

```bash
cat transaction.json | python solana_token_diff.py --json
```

Or use PowerShell.

```powershell
Get-Content -Raw transaction.json | python solana_token_diff.py --json
```

## Try a payment example

Save this compact transaction metadata fixture as `payment.json`. The addresses are illustrative labels.

```json
{
  "err": null,
  "preTokenBalances": [
    {"accountIndex": 2, "mint": "MintA", "owner": "Bob", "uiTokenAmount": {"amount": "0", "decimals": 6}},
    {"accountIndex": 1, "mint": "MintA", "owner": "Alice", "uiTokenAmount": {"amount": "5000000", "decimals": 6}}
  ],
  "postTokenBalances": [
    {"accountIndex": 1, "mint": "MintA", "owner": "Alice", "uiTokenAmount": {"amount": "3750000", "decimals": 6}},
    {"accountIndex": 2, "mint": "MintA", "owner": "Bob", "uiTokenAmount": {"amount": "1250000", "decimals": 6}}
  ]
}
```

```bash
python solana_token_diff.py payment.json
```

```text
INDEX  MINT   DELTA  OWNER  PRESENCE
1      MintA  -1.25  Alice  both
2      MintA  +1.25  Bob    both
```

The snapshots deliberately use different row orders. Alice's balance decreased by 1.25 tokens and Bob's increased by 1.25 tokens.

## CLI reference

```text
python solana_token_diff.py [file] [--json] [--mint ADDRESS]
                            [--owner ADDRESS] [--include-zero]
```

| Argument | Behaviour |
| --- | --- |
| `file` | UTF-8 JSON file. Omit or use `-` for stdin. |
| `--json` | Emit a machine-readable JSON array. |
| `--mint` | Match an exact, case-sensitive mint identifier. |
| `--owner` | Match the recorded token owner on either side. |
| `--include-zero` | Include entries with unchanged amounts. |
| `--version` | Print the tool version. |
| `--help` | Show usage information. |

Filters can be combined. Results are sorted by account index, then mint.

Exit code `0` indicates successful analysis, including an empty result. Exit code `2` indicates invalid arguments, unreadable input, malformed metadata, or a failed transaction. Diagnostics go to stderr.

## JSON output

```bash
python solana_token_diff.py payment.json --owner Bob --json
```

```json
[
  {
    "account_index": 2,
    "mint": "MintA",
    "decimals": 6,
    "owner_before": "Bob",
    "owner_after": "Bob",
    "presence": "both",
    "before_raw": "0",
    "after_raw": "1250000",
    "delta_raw": "1250000",
    "delta_ui": "1.25"
  }
]
```

Raw amounts are decimal strings so downstream JavaScript consumers can preserve precision with `BigInt`. The display amount is also a string. No floating-point conversion occurs during balance calculations.

## Library usage

```python
import json
from pathlib import Path
from solana_token_diff import diff_transaction, format_amount

transaction = json.loads(Path('payment.json').read_text(encoding='utf-8'))
changes = diff_transaction(transaction, mint='MintA', owner='Bob')

for change in changes:
    print(change.account_index, change.delta)
    print(format_amount(change.delta, change.decimals))

assert sum(change.delta for change in changes) == 1_250_000
```

`diff_transaction()` returns immutable `Change` objects. Each exposes integer `before`, `after`, and `delta` values, snapshot owners, mint, precision, account index, presence, and an `as_dict()` serializer.

Catch `TransactionError` to handle unsupported or inconsistent transaction data.

## Input contract

The parser accepts three JSON shapes.

- A JSON-RPC response containing `result.meta`.
- A transaction result containing `meta`.
- A metadata object containing `preTokenBalances` and `postTokenBalances`.

Both balance arrays must be present. Empty arrays are valid. Each balance requires `accountIndex`, `mint`, `uiTokenAmount.amount`, and `uiTokenAmount.decimals`. The `owner` field is optional.

The tool rejects duplicate account-and-mint entries within a snapshot, conflicting mint decimals, malformed unsigned amounts, explicit transaction failures, and unavailable balance arrays.

## Reading the results

| Presence | Interpretation |
| --- | --- |
| `both` | The account and mint appear in both snapshots. |
| `pre_only` | Only the earlier snapshot contains the entry. The later amount is treated as zero. |
| `post_only` | Only the later snapshot contains the entry. The earlier amount is treated as zero. |

A one-sided entry can occur during token account creation or closure. Presence describes the supplied data and cannot establish why an entry is absent.

## Scope and limitations

- Reports net token balance changes per account and mint. Intermediate transfers can cancel out.
- Native SOL balances, transaction fees, instruction decoding, and fiat prices are outside scope.
- Owner filtering uses recorded metadata. Missing owners remain unknown, and an ownership change can match either owner.
- Account indices refer to the transaction's account list. The tool does not resolve them to token account addresses.
- Input is treated as supplied. The tool does not verify signatures, address validity, transaction finality, or the completeness of individual snapshot entries.
- For payment settlement, independently establish transaction authenticity, finality, expected mint, recipient, and any relevant ownership changes.

## Development

Keep the module and test file in the same directory.

```text
solana-token-diff/
├── README.md
├── solana_token_diff.py
└── test_solana_token_diff.py
```

Run the 17 standard-library tests with Python 3.11.

```bash
python -m unittest -v
```

The suite covers reordered snapshots, large integers, missing accounts, owner changes, filtering, malformed input, exact formatting, file input, stdin, and CLI error handling.

Contributions are welcome. Include a minimal synthetic transaction fixture and a regression test for any new parsing behaviour. Keep the runtime dependency-free.

## License

MIT License

Copyright (c) 2026 Solana Token Diff contributors

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions.

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
