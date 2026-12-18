import unittest, json
import numpy as np
import pandas as pd
from pathlib import Path
from ml.session import analyze, prepare, SessionError
from ml.phase_quality import evaluate, summary

class Phases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = pd.read_csv(next((Path(__file__).resolve().parents[1]/'scripts/sim').glob('*.csv')))
    def test_baseline(self):
        for (sid,g),expected in zip(self.data.groupby('session_id'),(.99851589,.99650036,.99667628)):
            f,i=analyze(g)
            self.assertAlmostEqual(f['SQI'],expected,places=5)
            json.dumps(i,allow_nan=False)
            self.assertEqual([q['samples'] for q in i['phases'].values()],[3000,600,600])
            for q in i['phases'].values():
                self.assertTrue(0<=q['match']<=1)
                self.assertTrue(0<=q['usable_pct']<=100)
                self.assertGreater(q['sqi'],.90)
            self.assertIn('Thở sâu',summary(i))
    def test_gain(self):
        g=self.data.iloc[:4200].copy()
        x=g.amplitude_AU.to_numpy(dtype=float)
        for a,b,scale in [(3000,3600,.35),(3600,4200,2.2)]:
            x[a:b]=50000+(x[a:b]-50000)*scale
        g['amplitude_AU']=x
        f,i=analyze(g)
        print('SQI đổi biên độ',f['SQI'],summary(i))
        self.assertLess(f['SQI'],.9)
        self.assertTrue(all(q['sqi']>.9 for q in i['phases'].values()))
    def test_missing(self):
        s=prepare(self.data.iloc[:4200])
        s['missing'][3000:3600]=True
        s['x'][3600:]=123.
        q=evaluate(s)
        self.assertEqual(q['deep']['missing_pct'],100)
        self.assertEqual(q['stand']['sqi'],0)
        self.assertGreater(q['rest']['sqi'],.9)
    def test_partial(self):
        with self.assertRaises(SessionError):
            analyze(self.data.iloc[:2000])
