import unittest
from verify_public_contract import verify_origin,verify_arrival

class PublicContractTests(unittest.TestCase):
    def setUp(self):
        self.origin=dict(status="no_reference",is_realtime=False,publication="disabled",
                         reference_epochs=[],departure_clocks=[],samples=[])
        self.row=dict(reference_mode="unavailable",status="not_verified",
                      history_status="ok",live_source_status="ok",historical_reference=None)
    def test_empty_and_old_contract(self):
        verify_origin(self.origin);verify_arrival(self.row)
        with self.assertRaises(KeyError):verify_origin({k:v for k,v in self.origin.items() if k!="departure_clocks"})
        with self.assertRaises(KeyError):verify_arrival({k:v for k,v in self.row.items() if k!="history_status"})
    def test_bad_state(self):
        with self.assertRaises(AssertionError):verify_arrival(dict(self.row,status="source_error"))
        with self.assertRaises(AssertionError):verify_origin(dict(self.origin,status="candidate_only"))
    def test_valid_history_and_failure(self):
        identity=dict(segment_id="s",position=1,station_id="p")
        h=dict(self.origin,**identity,status="candidate_only",reference_epochs=[123.0])
        verify_arrival(dict(self.row,**identity,reference_mode="historical_candidate",historical_reference=h,arrivals=[]))
        verify_origin(dict(h,departure_clocks=["06:30"]))
        verify_arrival(dict(self.row,reference_mode="error",status="source_error",history_status="error"))
