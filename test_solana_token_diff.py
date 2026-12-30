"""Run with python -m unittest -v."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import solana_token_diff as tool


def balance(index, amount, mint='MintA', decimals=6, owner='Alice'):
    row = {
        'accountIndex': index,
        'mint': mint,
        'uiTokenAmount': {
            'amount': str(amount),
            'decimals': decimals,
            'uiAmount': 999.99,
        },
    }
    if owner is not None:
        row['owner'] = owner
    return row


def transaction(pre, post):
    return {'err': None, 'preTokenBalances': pre, 'postTokenBalances': post}


class AmountTests(unittest.TestCase):
    def test_exact_formatting(self):
        cases = [
            (0, 6, '0'), (1, 9, '0.000000001'),
            (-1250000, 6, '-1.25'), (123, 0, '123'),
            (1000000, 6, '1'), (1001, 3, '1.001'),
            (18446744073709551615, 9, '18446744073.709551615'),
        ]
        for amount, decimals, expected in cases:
            with self.subTest(amount=amount, decimals=decimals):
                self.assertEqual(tool.format_amount(amount, decimals), expected)

    def test_invalid_precision(self):
        for invalid in (-1, 256, True, 1.5):
            with self.assertRaises(ValueError):
                tool.format_amount(1, invalid)
        with self.assertRaises(TypeError):
            tool.format_amount(0.1, 6)


class DiffTests(unittest.TestCase):
    def test_reordered_transfer_and_rpc_envelope(self):
        meta = transaction(
            [balance(2, 0, owner='Bob'), balance(1, 5000000)],
            [balance(1, 3750000), balance(2, 1250000, owner='Bob')],
        )
        document = {'jsonrpc': '2.0', 'result': {'meta': meta}, 'id': 1}
        result = tool.diff_transaction(document)
        self.assertEqual([c.account_index for c in result], [1, 2])
        self.assertEqual([c.delta for c in result], [-1250000, 1250000])
        self.assertEqual(result[1].as_dict()['delta_ui'], '1.25')

    def test_large_amount_ignores_rounded_ui_field(self):
        maximum = (1 << 64) - 1
        meta = transaction([balance(1, maximum - 1)], [balance(1, maximum)])
        change = tool.diff_transaction(meta)[0]
        self.assertEqual(change.delta, 1)
        self.assertEqual(change.as_dict()['after_raw'], str(maximum))
        self.assertEqual(change.as_dict()['delta_ui'], '0.000001')

    def test_pre_only_and_post_only(self):
        meta = transaction([balance(5, 10)], [balance(8, 20)])
        changes = tool.diff_transaction({'meta': meta})
        self.assertEqual([(c.presence, c.delta) for c in changes],
                         [('pre_only', -10), ('post_only', 20)])
        self.assertIsNone(changes[0].owner_after)
        self.assertIsNone(changes[1].owner_before)

    def test_same_index_different_mints(self):
        meta = transaction([balance(3, 10, 'MintA')], [balance(3, 7, 'MintB', 0)])
        changes = tool.diff_transaction(meta)
        self.assertEqual([(c.mint, c.delta) for c in changes],
                         [('MintA', -10), ('MintB', 7)])
        self.assertEqual(tool.diff_transaction(meta, mint='MintB')[0].delta, 7)

    def test_owner_filter_matches_either_snapshot(self):
        meta = transaction([balance(1, 2)], [balance(1, 3, owner='Bob')])
        for owner in ('Alice', 'Bob'):
            self.assertEqual(len(tool.diff_transaction(meta, owner=owner)), 1)
        self.assertEqual(tool.diff_transaction(meta, owner='Eve'), [])
        self.assertIn('Alice -> Bob', tool.render_table(tool.diff_transaction(meta)))

    def test_unknown_owner_is_preserved(self):
        meta = transaction([], [balance(1, 10, owner=None)])
        self.assertIsNone(tool.diff_transaction(meta)[0].owner_after)
        self.assertEqual(tool.diff_transaction(meta, owner='Alice'), [])

    def test_zero_and_empty_snapshots(self):
        meta = transaction([balance(1, 5)], [balance(1, 5)])
        self.assertEqual(tool.diff_transaction(meta), [])
        self.assertEqual(tool.diff_transaction(meta, include_zero=True)[0].delta, 0)
        self.assertEqual(tool.diff_transaction(transaction([], [])), [])

    def test_rejects_missing_metadata_and_failures(self):
        documents = [
            None, [], {'result': None}, {'meta': None},
            {'error': {'code': -1}}, {'err': 'failed'},
            {'preTokenBalances': []}, {'postTokenBalances': []},
            transaction(None, []), transaction([], None),
        ]
        for document in documents:
            with self.subTest(document=document), self.assertRaises(tool.TransactionError):
                tool.diff_transaction(document)

    def test_rejects_duplicate_snapshot_entries(self):
        row = balance(1, 10)
        with self.assertRaisesRegex(tool.TransactionError, 'duplicate'):
            tool.diff_transaction(transaction([row, row], []))

    def test_rejects_inconsistent_mint_decimals_across_accounts(self):
        meta = transaction([balance(1, 10)], [balance(2, 20, decimals=9)])
        with self.assertRaisesRegex(tool.TransactionError, 'inconsistent decimals'):
            tool.diff_transaction(meta)

    def test_rejects_invalid_raw_amounts(self):
        for raw in ('-1', '1.5', '1e3', '', '１２', 123, None, str(1 << 64)):
            row = balance(1, 0)
            row['uiTokenAmount']['amount'] = raw
            with self.subTest(raw=raw), self.assertRaises(tool.TransactionError):
                tool.diff_transaction(transaction([], [row]))

    def test_rejects_malformed_rows(self):
        for row in [None, {}, balance(True, 1), balance(256, 1),
                    balance(0, 1, mint=''), balance(0, 1, decimals=True),
                    balance(0, 1, owner='')]:
            with self.subTest(row=row), self.assertRaises(tool.TransactionError):
                tool.diff_transaction(transaction([row], []))


class CliTests(unittest.TestCase):
    def invoke(self, args, source=''):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch('sys.stdin', io.StringIO(source)), redirect_stdout(stdout), redirect_stderr(stderr):
            status = tool.main(args)
        return status, stdout.getvalue(), stderr.getvalue()

    def test_stdin_json_output(self):
        source = json.dumps(transaction([], [balance(1, 42)]))
        status, output, error = self.invoke(['--json'], source)
        self.assertEqual((status, error), (0, ''))
        self.assertEqual(json.loads(output)[0]['delta_raw'], '42')

    def test_file_table_and_filters(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tx.json'
            path.write_text(json.dumps(transaction([], [balance(1, 1250000)])), encoding='utf-8')
            status, output, error = self.invoke([str(path), '--owner', 'Alice'])
            self.assertEqual((status, error), (0, ''))
            self.assertIn('+1.25', output)
            self.assertIn('MintA', output)
            status, output, _ = self.invoke([str(path), '--json', '--mint', 'Other'])
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(output), [])

    def test_invalid_input_reports_to_stderr(self):
        for source in ('{broken', '{}', '{"result": null}'):
            status, output, error = self.invoke([], source)
            self.assertEqual(status, 2)
            self.assertEqual(output, '')
            self.assertIn('error:', error)


if __name__ == '__main__':
    unittest.main()
