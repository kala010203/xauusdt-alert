import unittest
from strategies import PAIRS, NAMES, signals, WARM
from engine31 import step, account, replay
from feed31 import validate


class Paper(unittest.TestCase):
    def run_bar(self,d=1,hi=104,lo=96):
        a = account()
        bars = {k:[0,100,hi,lo,100,1] for k in PAIRS}
        picks = {k:{NAMES[0]:(d,1)} for k in PAIRS}
        trade = step(a,NAMES[0],bars,picks)
        return a,trade

    def test_ambiguous(self):
        for d in (1,-1):
            a,row = self.run_bar(d)
            self.assertEqual(row[10],'停損')
            self.assertAlmostEqual(a['cash'],169.15)
            self.assertEqual(row[3],'BTC')

    def test_short(self):
        a,row = self.run_bar(-1,100,96)
        self.assertEqual(row[10],'目標')
        self.assertGreater(a['cash'],170)

    def test_mark(self):
        a,row = self.run_bar(1,100,100)
        self.assertIsNone(row)
        self.assertLess(a['equity'],a['cash'])

    def test_missing(self):
        with self.assertRaises(ValueError):
            validate([[0,1,1,1,1,1],[600,1,1,1,1,1]],0,600)

    def test_closed_only(self):
        rows = [[i*300,100,101,99,100,10] for i in range(WARM)]
        rows[-1][1:] = [100,104,99,104,50]
        pick = signals(rows,WARM)
        self.assertIn(NAMES[0],pick)
        self.assertEqual(pick,signals(rows+[[180000,999,999,999,999,999]],WARM))

    def test_replay_continuity(self):
        rows = [[i*300,100,101,99,100,10] for i in range(WARM+3)]
        rows[WARM-1][1:] = [100,104,99,104,50]
        rows[-1][3]=90
        data = {k:rows for k in PAIRS}
        a,b = [{n:account() for n in NAMES} for _ in range(2)]
        replay(data,WARM,WARM+3,a)
        replay(data,WARM,WARM+1,b)
        replay(data,WARM+1,WARM+3,b)
        self.assertEqual(a,b)
        self.assertEqual(a[NAMES[0]]['count'],1)

    def test_persistent(self):
        import forward31
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        def candles(pair,start,end):
            return [[t,100,101,99,100,10] for t in range(start,end,300)]
        with TemporaryDirectory() as folder, patch('forward31.fetch',side_effect=candles):
            path = Path(folder)/'state.json'
            a = forward31.advance(path,300000)
            b = forward31.advance(path,300100)
            self.assertEqual(a,b)
            c = forward31.advance(path,303600)
            self.assertEqual(c['end'],a['end']+3600)
            self.assertEqual(c['origin'],a['origin'])
            self.assertIn('170.00',forward31.digest(c))
            before = path.read_bytes()
            with patch('forward31.fetch',return_value=[]):
                with self.assertRaises(ValueError):
                    forward31.advance(path,307200)
            self.assertEqual(before,path.read_bytes())

    def test_daily(self):
        import monitor, forward31
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        import json
        # 12:00 Taipei on 1970-01-03
        now = 2*86400+14400
        s = {'sent':{},'paper':{},'stats':{'win':0,'loss':0,'expired':0,'r':0}}
        with TemporaryDirectory() as folder:
            path = Path(folder)/'snap.json'
            path.write_text(json.dumps(dict(origin=now-3600,end=now-300,accounts={n:account() for n in NAMES})))
            with patch.object(forward31,'STATE',path), patch.object(monitor,'SYMBOLS',()), patch.object(monitor,'TEST',False), patch.object(monitor,'load',return_value=s), patch.object(monitor,'save'), patch.object(monitor,'telegram') as send, patch.object(monitor.time,'time',return_value=now) as clock:
                monitor.main()
                self.assertIn('4U V3.1',send.call_args.args[0])
                clock.return_value += 3700
                monitor.main()
                self.assertNotIn('4U V3.1',send.call_args.args[0])
