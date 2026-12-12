import json
import unittest
from decimal import Decimal
from unittest.mock import patch
from telemetry import collect, gpu_rows, numeric
from recovery import Incident, plan


class GenesisTests(unittest.TestCase):
    def test_missing_gpu(self):
        self.assertIsNone(gpu_rows(None))
        self.assertIsNone(gpu_rows('bad,row'))

    def test_gpu_partial(self):
        data = gpu_rows('RTX, 42, 800, 16000, 55, [N/A]')
        self.assertEqual(data[0]['util_pct'],42)
        self.assertIsNone(data[0]['board_w'])

    def test_nonfinite(self):
        for value in ('NaN','inf','-1',None):
            self.assertIsNone(numeric(value))

    @patch('telemetry.command', return_value=None)
    @patch('telemetry.read', return_value=None)
    @patch('telemetry.time.sleep')
    def test_missing_sources(self,*_):
        snap=collect('GN-01','/nonexistent',None)
        self.assertTrue(all(v=='unavailable' for v in snap['sources'].values()))
        self.assertIsNone(snap['workloads'])
        self.assertIsNone(snap['wall_power_w'])
        json.dumps(snap,allow_nan=False)

    def test_node_id(self):
        with self.assertRaises(ValueError):
            collect('bad','/nonexistent',None)

    def test_failover_gates(self):
        def p(**kw):
            args=dict(kind='node',automatic=True,overflow_approved=True,lease_fenced=True,
                      hourly_limit=Decimal('2'),quoted_hourly_cost=Decimal('1'),cloud_healthy=True)
            return plan(Incident(**(args|kw)))
        self.assertEqual(p(),'eligible_for_cloud_review')
        self.assertEqual(p(lease_fenced=False),'wait_for_fencing')
        self.assertEqual(p(automatic=False),'await_operator')
        self.assertEqual(p(overflow_approved=False),'hold_durable_queue')
        self.assertEqual(p(quoted_hourly_cost=None),'hold_durable_queue')
        self.assertEqual(p(quoted_hourly_cost=Decimal('3')),'hold_durable_queue')
        self.assertEqual(p(quoted_hourly_cost=Decimal('NaN')),'hold_durable_queue')
        self.assertEqual(p(cloud_healthy=False),'escalate_control_plane')
        self.assertEqual(p(kind='cloud'),'escalate_control_plane')


if __name__=='__main__':
    unittest.main()
