import datetime as dt
import unittest
from zoneinfo import ZoneInfo
from unittest.mock import patch
from app_reference import target_index,target_reference,select

class AppReferenceTests(unittest.TestCase):
    def setUp(self):
        self.index=target_index({"directions":[{"status":"unique_candidate","direction_id":"d","matches":[{"segment_id":"s","positions":[{"position":2,"station_id":"p"}]}]}]})
        self.now=dt.datetime(2026,12,7,9,0,tzinfo=ZoneInfo("Asia/Shanghai"))
    @patch("app_reference.reference")
    def test_target_identity_and_future_only(self,ref):
        ref.return_value={"samples":[{"reference_at":"2026-12-07T08:59:59"},{"reference_at":"2026-12-07T09:30:00"}]}
        self.assertEqual(target_reference(None,self.index,"s",2,"wrong",self.now)["reason"],"target_not_matched")
        ref.assert_not_called()
        out=target_reference(None,self.index,"s",2,"p",self.now)
        ref.assert_called_once_with(None,"d",2,"2026-12-07")
        self.assertEqual(out["samples"],[{"reference_at":"2026-12-07T09:30:00"}])
        self.assertEqual(out["reference_epochs"],[dt.datetime(2026,12,7,9,30,tzinfo=self.now.tzinfo).timestamp()])
        self.assertEqual(out["departure_clocks"],[])
        self.assertEqual(out["source_date"],"2026-12-06")
        self.assertFalse(out["is_realtime"])
    @patch("app_reference.reference")
    def test_no_older_fallback(self,ref):
        ref.return_value={"samples":[],"reason":"no_yesterday_observations"}
        self.assertEqual(target_reference(None,self.index,"s",2,"p",self.now)["status"],"no_reference")
    @patch("app_reference.reference")
    def test_full_day_origin_includes_elapsed_times(self,ref):
        samples=[{"reference_at":"2026-12-07T06:00:00"},{"reference_at":"2026-12-07T10:00:00"}]
        ref.return_value={"samples":samples}
        idx={"s":("d",{1:"origin"})}
        full=target_reference(None,idx,"s",1,"origin",self.now,full_day=True)
        self.assertEqual(full["samples"],samples)
        self.assertEqual(full["departure_clocks"],["06:00","10:00"])
        self.assertEqual(target_reference(None,idx,"s",1,"origin",self.now)["samples"],samples[1:])
        with self.assertRaises(ValueError):target_reference(None,self.index,"s",2,"p",self.now,full_day=True)
    def test_live_priority(self):
        live={"status":"predicted","arrivals":[{"arrival_epoch":123}]}
        self.assertEqual(select(live,{"samples":[1]}),{"mode":"realtime","live":live,"historical_reference":None})
    def test_fallback_separate_and_pending_protected(self):
        h={"samples":[1]}
        live={"status":"not_verified","arrivals":None}
        self.assertEqual(select(live,h),{"mode":"historical_candidate","live":live,"historical_reference":h})
        for status in ("refresh_pending","target_changed","unexpected"):
            self.assertIsNone(select({"status":status},h)["historical_reference"])
        self.assertEqual(select(live,{"samples":[]})["mode"],"unavailable")
    def test_naive_time_rejected(self):
        with self.assertRaises(ValueError):target_reference(None,self.index,"s",2,"p",self.now.replace(tzinfo=None))
if __name__=="__main__":unittest.main()
