import unittest
from unittest.mock import Mock, patch
from research32 import GRID, DAY, WARM, PAIRS, candidates, evaluate, reasons, select


class Research(unittest.TestCase):
    def test_gate(self):
        row = dict(strategy=GRID[0][0], hours=4, closed=100,
                   daily_t=3.01, net=10, stress_net=2)
        self.assertEqual(reasons(row), [])
        for change in [dict(closed=99), dict(daily_t=3), dict(daily_t=None),
                       dict(net=0), dict(stress_net=-1)]:
            self.assertTrue(reasons(row | change))
        self.assertEqual(select([row | dict(reject=['fail'])]), [])
        self.assertEqual(select([row | dict(reject=[]), row | dict(
            hours=1, stress_net=3, reject=[])]), [(row['strategy'], 12)])

    def test_no_lookahead(self):
        rows = [[300*i, 99, 101, 98, 100+i, 1] for i in range(WARM)]
        with patch('research32.signals', return_value={GRID[0][0]: (1, 1)}):
            self.assertEqual(set(candidates(rows, WARM)), set(GRID[:3]))
            rows[-1][4] = 1
            self.assertEqual(set(candidates(rows, WARM)), {GRID[0]})

    def test_ledger(self):
        rows = [[300*i, 100, 104, 99, 102, 1] for i in range(WARM+2*DAY)]
        log = Mock()
        with patch('research32.candidates', return_value={GRID[0]: (1, 1)}):
            r, = evaluate(dict.fromkeys(PAIRS, rows), WARM, 2, GRID[:1], log, 'test')
        events = [c.args[0] for c in log.writerow.call_args_list if c.args[0][3] == .0002]
        self.assertEqual(r['closed'], len(events))
        self.assertEqual(r['closed'], 2*DAY)
        self.assertAlmostEqual(r['net'], sum(e[-3] for e in events))
        self.assertGreater(r['net'], r['stress_net'])
