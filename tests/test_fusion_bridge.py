"""Integration boundaries for live identified localization; no physical claims."""

import copy
import math
import unittest

import numpy as np
from spatial_fusion.filter import FilterState

from tools.fusion_bridge.stream import ClockAlignment, FusionSession


def event(kind, timestamp=10.0, event_id=None, **extra):
    data = {
        "imu": {"specific_force_mps2": [0, 0, 9.80665], "angular_rate_radps": [0, 0, 0]},
        "position": {"position_m": [1, 2, .8], "covariance_m2": (np.eye(3)*.0001).tolist()},
        "presence": {"state":"present", "count":1},
    }.get(kind, {})
    row = dict(schema_version=1, type=kind, synthetic=True,
               event_id=event_id or f"{kind}:{timestamp}", source_id=f"sensor:{kind}",
               target_id="remote", frame_id="body:remote" if kind == "imu" else "room:demo",
               clock_id="host:example", timestamp=timestamp, data=data)
    row.update(extra)
    return row


def session(**extra):
    state = FilterState(timestamp_s=10.0, position_m=[1, 2, .8], covariance=np.eye(15)*1e-4)
    return FusionSession(target_id="remote", frame_id="room:demo", body_frame_id="body:remote",
                         clock_id="host:example", initial_state=state, synthetic=True,
                         clock_uncertainty_s=.001, validation_error_m=.06, **extra)


class FusionBridgeTests(unittest.TestCase):
    def test_no_position_from_small_prior_or_imu_alone(self):
        tracker = session()
        self.assertTrue(tracker.ingest(event("imu"), now_s=10.0)["accepted"])
        self.assertEqual(tracker.publication(now_s=10.0)["reason"], "no_fresh_3d_evidence")

    def test_presence_of_a_person_never_updates_remote_position(self):
        tracker = session()
        before = tracker.estimator.snapshot().to_dict()
        row = event("presence", target_id="room:demo")
        row["data"]["tracks"] = [{"local_track_id":"1", "target_id":"person:1", "position_m":[5,6]}]
        result = tracker.ingest(row, now_s=10.0)
        self.assertTrue(result["context_only"])
        self.assertEqual(before, tracker.estimator.snapshot().to_dict())

    def test_fresh_identified_position_has_conservative_bound_and_expires(self):
        tracker = session()
        tracker.ingest(event("imu"), now_s=10.0)
        p = event("position")
        p["data"]["covariance_m2"] = (np.eye(3)*.0001).tolist()
        self.assertTrue(tracker.ingest(p, now_s=10.0)["accepted"])
        out = tracker.publication(now_s=10.01)
        self.assertTrue(out["eligible"])
        self.assertGreaterEqual(out["accuracy_m"], .06 + 3*math.sqrt(.00005))
        self.assertEqual(out["position_m"], [1, 2, .8])
        self.assertFalse(tracker.publication(now_s=11.0)["eligible"])

    def test_target_clock_frame_future_stale_and_synthetic_are_rejected_atomically(self):
        for patch in ({"target_id":"person"}, {"clock_id":"other:boot"},
                      {"frame_id":"other-room"}, {"timestamp":11.0},
                      {"timestamp":9.0}, {"synthetic":False}):
            tracker = session()
            row = event("position"); row.update(patch)
            before = tracker.estimator.snapshot().to_dict()
            self.assertFalse(tracker.ingest(row, now_s=10.0)["accepted"], patch)
            self.assertEqual(before, tracker.estimator.snapshot().to_dict())

    def test_old_imu_gap_never_reinitializes_as_still(self):
        tracker = session()
        tracker.ingest(event("imu"), now_s=10.0)
        out = tracker.ingest(event("imu", 11.0), now_s=11.0)
        self.assertFalse(out["accepted"])
        self.assertEqual(out["reason"], "imu_gap")
        self.assertEqual(tracker.estimator.snapshot().timestamp_s, 10.0)

    def test_duplicate_and_correlated_measurements_do_not_reduce_covariance_twice(self):
        tracker = session(); tracker.ingest(event("imu"), now_s=10.0)
        row = event("position", correlation_id="one-physical-packet")
        self.assertTrue(tracker.ingest(row, now_s=10.0)["accepted"])
        before = tracker.estimator.snapshot().to_dict()
        self.assertEqual(tracker.ingest(row, now_s=10.0)["reason"], "duplicate_event")
        row["event_id"] = "derived-from-same-packet"
        self.assertEqual(tracker.ingest(row, now_s=10.0)["reason"], "correlated_evidence")
        self.assertEqual(before, tracker.estimator.snapshot().to_dict())

    def test_rejected_outlier_does_not_refresh_position_evidence(self):
        tracker = session(); tracker.ingest(event("imu"), now_s=10.0)
        row = event("position"); row["data"]["position_m"] = [100, 100, 100]
        self.assertFalse(tracker.ingest(row, now_s=10.0)["accepted"])
        self.assertFalse(tracker.publication(now_s=10.0)["eligible"])

    def test_radio_geometry_requires_four_recent_non_coplanar_anchors(self):
        tracker = session(); tracker.ingest(event("imu"), now_s=10.0)
        pos = np.array([1, 2, .8])
        for i, anchor in enumerate(([0,0,0], [4,0,0], [0,5,0], [0,0,3])):
            row = event("range", event_id=f"range:{i}")
            row["data"] = {"anchor_id":f"anchor:{i}", "anchor_position_m":list(anchor),
                           "range_m":float(np.linalg.norm(pos-anchor)), "variance_m2":.0001}
            self.assertTrue(tracker.ingest(row, now_s=10.0)["accepted"])
            if i < 3: self.assertFalse(tracker.publication(now_s=10.0)["eligible"])
        self.assertTrue(tracker.publication(now_s=10.0)["eligible"])
        tracker2 = session(); tracker2.ingest(event("imu"), now_s=10.0)
        for i, anchor in enumerate(([0,0,0], [4,0,0], [0,5,0], [4,5,0])):
            row = event("range", event_id=f"coplanar:{i}")
            row["data"] = {"anchor_id":f"anchor:{i}", "anchor_position_m":list(anchor),
                           "range_m":float(np.linalg.norm(pos-anchor)), "variance_m2":.0001}
            tracker2.ingest(row, now_s=10.0)
        self.assertFalse(tracker2.publication(now_s=10.0)["eligible"])

    def test_clock_alignment_does_not_replace_acquisition_time_or_accept_expired_calibration(self):
        align = ClockAlignment("remote:boot:7", "host:example", 100.0, 20.0, 1.00001, .002, 60.0)
        row = event("imu", 102.0, clock_id="remote:boot:7")
        mapped = align.map(row)
        self.assertAlmostEqual(mapped["timestamp"], 22.00002)
        self.assertEqual(mapped["clock_id"], "host:example")
        self.assertEqual(row["timestamp"], 102.0)
        with self.assertRaises(ValueError): align.map(event("imu", 170., clock_id="remote:boot:7"))
        with self.assertRaises(ValueError): align.map(event("imu", 102., clock_id="remote:boot:8"))

    def test_range_only_cannot_advance_without_imu(self):
        tracker = session()
        out = tracker.ingest(event("position", 10.1), now_s=10.1)
        self.assertEqual(out["reason"], "missing_imu")

    def test_large_validation_error_and_unobserved_motion_prevent_auto_pointing(self):
        tracker = session(max_accuracy_m=.25)
        tracker.validation_error_m = .4
        tracker.ingest(event("imu"), now_s=10.0)
        tracker.ingest(event("position"), now_s=10.0)
        self.assertEqual(tracker.publication(now_s=10.0)["reason"], "uncertainty")

    def test_weak_external_position_cannot_launder_a_tiny_prior_into_precision(self):
        tracker=session(); tracker.ingest(event('imu'),now_s=10.)
        weak=event('position'); weak['data']['position_m']=[100.,100.,100.]
        weak['data']['covariance_m2']=(np.eye(3)*1e12).tolist()
        self.assertTrue(tracker.ingest(weak,now_s=10.)['accepted'])
        self.assertFalse(tracker.publication(now_s=10.)['eligible'])

    def test_four_very_noisy_ranges_are_not_precise_3d_evidence(self):
        tracker=session(); tracker.ingest(event('imu'),now_s=10.)
        pos=np.array([1,2,.8])
        for i,anchor in enumerate(([0,0,0],[4,0,0],[0,5,0],[0,0,3])):
            row=event('range',event_id=f'weak-range:{i}')
            row['data']={'anchor_id':f'anchor:{i}','anchor_position_m':list(anchor),
                         'range_m':float(np.linalg.norm(pos-anchor)),'variance_m2':1e6}
            self.assertTrue(tracker.ingest(row,now_s=10.)['accepted'])
        self.assertFalse(tracker.publication(now_s=10.)['eligible'])

    def test_report_bounds_movement_during_its_entire_future_lifetime(self):
        tracker = session()
        tracker.estimator = type(tracker.estimator)(target_id='remote',frame_id='room:demo',
            body_frame_id='body:remote',clock_id='host:example',
            state=FilterState(timestamp_s=10.,position_m=[1,2,.8],velocity_mps=[2.,0,0],
                              covariance=np.eye(15)*.0001))
        tracker.ingest(event('imu'),now_s=10.)
        tracker.ingest(event('position'),now_s=10.)
        report = tracker.publication(now_s=10.)
        self.assertTrue(report['eligible'])
        state = tracker.estimator.snapshot()
        minimum = (tracker.validation_error_m + 3*math.sqrt(np.linalg.eigvalsh(state.covariance[:3,:3])[-1])
            +2*(report['valid_for_s']+.001)+15*(report['valid_for_s']+.001)**2)
        self.assertGreaterEqual(report['accuracy_m']+1e-10,minimum)
        self.assertLess(report['valid_for_s'],.1)

    def test_one_precise_range_cannot_create_two_other_precise_axes(self):
        for strong_variance in (1e-12,1e-300):
            with self.subTest(strong_variance=strong_variance):
                tracker=session(); tracker.ingest(event('imu'),now_s=10.)
                pos=np.array([1,2,.8])
                for i,anchor in enumerate(([0,0,0],[4,0,0],[0,5,0],[0,0,3])):
                    row=event('range',event_id=f'ill-conditioned:{i}')
                    row['data']={'anchor_id':f'anchor:{i}','anchor_position_m':list(anchor),
                        'range_m':float(np.linalg.norm(pos-anchor)),
                        'variance_m2':strong_variance if i==0 else 1e12}
                    self.assertTrue(tracker.ingest(row,now_s=10.)['accepted'])
                self.assertFalse(tracker.publication(now_s=10.)['eligible'])

    def test_report_never_outlives_remaining_independent_evidence(self):
        tracker = session()
        tracker.ingest(event('imu'),now_s=10.)
        tracker.ingest(event('position'),now_s=10.)
        for i in range(1,25):
            t=10+i*.02
            tracker.ingest(event('imu',t),now_s=t)
        report = tracker.publication(now_s=10.48)
        self.assertTrue(report['eligible'])
        self.assertLessEqual(report['valid_for_s'],.02+1e-12)


if __name__ == "__main__": unittest.main()
