"""Exact SPL token balance differences from saved Solana transactions."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__version__ = '1.0.0'
MAX_AMOUNT = (1 << 64) - 1


class TransactionError(ValueError):
    """The transaction cannot be interpreted reliably."""


@dataclass(frozen=True, slots=True)
class Balance:
    amount: int
    decimals: int
    owner: str | None


@dataclass(frozen=True, slots=True)
class Change:
    account_index: int
    mint: str
    decimals: int
    before: int
    after: int
    owner_before: str | None
    owner_after: str | None
    presence: str

    @property
    def delta(self) -> int:
        return self.after - self.before

    def as_dict(self) -> dict[str, Any]:
        return {
            'account_index': self.account_index,
            'mint': self.mint,
            'decimals': self.decimals,
            'owner_before': self.owner_before,
            'owner_after': self.owner_after,
            'presence': self.presence,
            'before_raw': str(self.before),
            'after_raw': str(self.after),
            'delta_raw': str(self.delta),
            'delta_ui': format_amount(self.delta, self.decimals),
        }


def format_amount(amount: int, decimals: int) -> str:
    """Render signed base units exactly, without scientific notation."""
    if type(amount) is not int:
        raise TypeError('amount must be an integer')
    if type(decimals) is not int or not 0 <= decimals <= 255:
        raise ValueError('decimals must be an integer between 0 and 255')
    digits = str(abs(amount)).zfill(decimals + 1)
    if decimals:
        digits = (digits[:-decimals] + '.' + digits[-decimals:]).rstrip('0').rstrip('.')
    return ('-' if amount < 0 else '') + digits


def extract_meta(document: Any) -> dict[str, Any]:
    """Accept a JSON-RPC response, transaction result, or metadata object."""
    if not isinstance(document, dict):
        raise TransactionError('expected a JSON object')
    if document.get('error') is not None:
        raise TransactionError(f"RPC error: {document['error']}")
    result = document.get('result', document)
    if not isinstance(result, dict):
        raise TransactionError('transaction result is missing or null')
    meta = result.get('meta', result)
    if not isinstance(meta, dict):
        raise TransactionError('transaction metadata is unavailable')
    if meta.get('err') is not None:
        raise TransactionError(f"transaction failed: {meta['err']}")
    return meta


def _read_balances(meta: dict[str, Any], field: str) -> dict[tuple[int, str], Balance]:
    rows = meta.get(field)
    if not isinstance(rows, list):
        raise TransactionError(f'{field} must be an available array')
    balances = {}
    for position, row in enumerate(rows):
        label = f'{field}[{position}]'
        if not isinstance(row, dict):
            raise TransactionError(f'{label}: expected an object')
        index, mint = row.get('accountIndex'), row.get('mint')
        if type(index) is not int or not 0 <= index <= 255:
            raise TransactionError(f'{label}: invalid accountIndex')
        if not isinstance(mint, str) or not mint.strip():
            raise TransactionError(f'{label}: missing mint')
        owner = row.get('owner')
        if owner is not None and (not isinstance(owner, str) or not owner.strip()):
            raise TransactionError(f'{label}: invalid owner')
        token = row.get('uiTokenAmount')
        if not isinstance(token, dict):
            raise TransactionError(f'{label}: missing uiTokenAmount')
        raw, decimals = token.get('amount'), token.get('decimals')
        if not isinstance(raw, str) or not 1 <= len(raw) <= 20 or not raw.isascii() or not raw.isdigit():
            raise TransactionError(f'{label}: expected an unsigned raw amount string')
        if int(raw) > MAX_AMOUNT:
            raise TransactionError(f'{label}: amount exceeds u64')
        if type(decimals) is not int or not 0 <= decimals <= 255:
            raise TransactionError(f'{label}: invalid decimals')
        key = (index, mint)
        if key in balances:
            raise TransactionError(f'{label}: duplicate account and mint')
        balances[key] = Balance(int(raw), decimals, owner)
    return balances


def diff_transaction(document: Any, *, include_zero: bool = False,
                     mint: str | None = None, owner: str | None = None) -> list[Change]:
    """Match snapshots by account index and mint, then calculate post minus pre."""
    meta = extract_meta(document)
    pre = _read_balances(meta, 'preTokenBalances')
    post = _read_balances(meta, 'postTokenBalances')
    precision: dict[str, int] = {}
    for (_, token_mint), balance in list(pre.items()) + list(post.items()):
        if precision.setdefault(token_mint, balance.decimals) != balance.decimals:
            raise TransactionError(f'inconsistent decimals for mint {token_mint}')
    changes = []
    for key in sorted(pre.keys() | post.keys()):
        index, token_mint = key
        before, after = pre.get(key), post.get(key)
        presence = 'both' if before and after else ('pre_only' if before else 'post_only')
        change = Change(
            index, token_mint, precision[token_mint],
            before.amount if before else 0, after.amount if after else 0,
            before.owner if before else None, after.owner if after else None,
            presence,
        )
        if mint is not None and token_mint != mint:
            continue
        if owner is not None and owner not in (change.owner_before, change.owner_after):
            continue
        if include_zero or change.delta:
            changes.append(change)
    return changes


def render_table(changes: list[Change]) -> str:
    """Return a plain-text table with full mint and owner identifiers."""
    if not changes:
        return 'No matching token balance changes.'
    rows = [('INDEX', 'MINT', 'DELTA', 'OWNER', 'PRESENCE')]
    for change in changes:
        value = format_amount(change.delta, change.decimals)
        if change.delta > 0:
            value = '+' + value
        old, new = change.owner_before, change.owner_after
        owner = new or old or '-'
        if old and new and old != new:
            owner = f'{old} -> {new}'
        rows.append((str(change.account_index), change.mint, value, owner, change.presence))
    widths = [max(map(len, column)) for column in zip(*rows)]
    return '\n'.join('  '.join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip()
                     for row in rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', nargs='?', default='-', help='JSON file or - for stdin')
    parser.add_argument('--json', action='store_true', help='emit a JSON array')
    parser.add_argument('--mint', help='match an exact mint address')
    parser.add_argument('--owner', help='match an owner on either side')
    parser.add_argument('--include-zero', action='store_true', help='include unchanged amounts')
    parser.add_argument('--version', action='version', version=__version__)
    args = parser.parse_args(argv)
    try:
        source = sys.stdin.read() if args.file == '-' else Path(args.file).read_text(encoding='utf-8')
        changes = diff_transaction(json.loads(source), include_zero=args.include_zero,
                                   mint=args.mint, owner=args.owner)
        output = json.dumps([c.as_dict() for c in changes], indent=2) if args.json else render_table(changes)
        print(output)
    except BrokenPipeError:
        return 0
    except (OSError, ValueError, RecursionError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
