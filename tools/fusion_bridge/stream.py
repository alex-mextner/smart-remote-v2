"""Incremental event fusion with freshness, identity and observability gates.

Uses spatial-fusion's public filter/measurement API. A small covariance from an
initial prior is never sufficient evidence to publish the remote's location.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
import math
from typing import Any, Mapping

import numpy as np
from spatial_fusion.events import CONTEXT_TYPES, Event, parse_event
from spatial_fusion.filter import ErrorStateEKF, FilterConfig, FilterState
from spatial_fusion.measurements import (
    AzimuthMeasurement, IMUSample, MeasurementMeta, OrientationMeasurement,
    PositionMeasurement, RangeMeasurement, RssiMeasurement, VelocityMeasurement,
)


def finite(value, name, *, minimum=0.0, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if value < minimum or (positive and value == minimum):
        raise ValueError(f"{name} is outside its allowed range")
    return float(value)


@dataclass(frozen=True)
class ClockAlignment:
    """One measured affine clock relation, tied to the complete boot clock ID.

    References and validity span are in their named clock's seconds. Uncertainty
    is a bound on target-clock error over that complete span, including drift.
    Receiving a packet is not a clock calibration.
    """

    source_clock_id: str
    target_clock_id: str
    source_reference_s: float
    target_reference_s: float
    scale: float
    uncertainty_s: float
    valid_span_s: float

    def __post_init__(self):
        for field in ("source_clock_id", "target_clock_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value or len(value) > 256:
                raise ValueError("clock identities must be explicit")
        for field in ("source_reference_s", "target_reference_s", "uncertainty_s"):
            finite(getattr(self, field), field)
        finite(self.scale, "scale", positive=True)
        finite(self.valid_span_s, "valid_span_s", positive=True)
        if not .99 <= self.scale <= 1.01:
            raise ValueError("clock scale is not a plausible calibrated seconds ratio")

    def map(self, raw: Mapping[str, Any]) -> dict:
        event = parse_event(raw)
        if event.clock_id != self.source_clock_id:
            raise ValueError("clock/boot identity differs from calibration")
        delta = event.timestamp - self.source_reference_s
        if abs(delta) > self.valid_span_s:
            raise ValueError("clock calibration expired")
        mapped = event.to_dict()
        mapped["timestamp"] = self.target_reference_s + delta*self.scale
        mapped["clock_id"] = self.target_clock_id
        return parse_event(mapped).to_dict()


def meta(event: Event, *, timestamp=None, derived=False):
    return MeasurementMeta(timestamp_s=event.timestamp if timestamp is None else timestamp,
                           source_id=event.source_id,
                           event_id=("held:" if derived else "") + event.event_id,
                           target_id=event.target_id, frame_id=event.frame_id,
                           clock_id=event.clock_id)


def observation(event: Event):
    data = event.to_dict()["data"]
    for key in ("anchor_id", "link", "independent"):
        data.pop(key, None)
    if event.type == "zero_velocity":
        data.pop("stationary")
        data.pop("evidence_source_id")
        return VelocityMeasurement(meta(event), velocity_mps=[0.,0.,0.], **data)
    cls = {"position":PositionMeasurement, "velocity":VelocityMeasurement,
           "range":RangeMeasurement, "rssi":RssiMeasurement,
           "azimuth":AzimuthMeasurement, "orientation":OrientationMeasurement}[event.type]
    return cls(meta(event), **data)


class FusionSession:
    """One identified rigid body, one calibrated clock and one explicit prior.

    No replay, rewind, guessed clock alignment, automatic initialization or
    person-to-handheld association. A gap needs an explicit new measured prior.
    Event/correlation ledgers are retained for the entire input-freshness window;
    older acquisition times cannot re-enter the estimator after eviction.
    """

    def __init__(self, *, target_id: str, frame_id: str, body_frame_id: str,
                 clock_id: str, initial_state: FilterState, synthetic: bool,
                 clock_uncertainty_s: float, validation_error_m: float,
                 max_accuracy_m=.25, max_input_age_s=.25, evidence_age_s=.5,
                 max_hold_s=.1, max_acceleration_mps2=30., max_ids=8192,
                 config: FilterConfig | None = None):
        if type(synthetic) is not bool:
            raise ValueError("synthetic must be boolean")
        self.synthetic = synthetic
        self.clock_uncertainty_s = finite(clock_uncertainty_s, "clock_uncertainty_s")
        self.validation_error_m = finite(validation_error_m, "validation_error_m", positive=True)
        self.max_accuracy_m = finite(max_accuracy_m, "max_accuracy_m", positive=True)
        self.max_input_age_s = finite(max_input_age_s, "max_input_age_s", positive=True)
        self.evidence_age_s = finite(evidence_age_s, "evidence_age_s", positive=True)
        self.max_hold_s = finite(max_hold_s, "max_hold_s", positive=True)
        self.max_acceleration_mps2 = finite(max_acceleration_mps2, "max_acceleration_mps2", positive=True)
        if self.clock_uncertainty_s > self.max_input_age_s/2:
            raise ValueError("clock uncertainty consumes the freshness budget")
        if type(max_ids) is not int or not 16 <= max_ids <= 100000:
            raise ValueError("invalid replay-ledger capacity")
        self.max_ids = max_ids
        self.estimator = ErrorStateEKF(target_id=target_id, frame_id=frame_id,
                                       body_frame_id=body_frame_id, clock_id=clock_id,
                                       state=initial_state, config=config or FilterConfig())
        if self.estimator.config.allow_approximate_calibration_covariance:
            raise ValueError("live publication forbids optimistic independent calibration approximation")
        self._seen: dict[tuple[str,str], float] = {}
        self._correlations: dict[str,float] = {}
        self._last_imu: Event | None = None
        self._position_time: float | None = None
        self._position_sigma: float | None = None
        self._anchors: dict[str, tuple[float,np.ndarray,float]] = {}
        self._last_now: float | None = None
        self.accepted_count = self.rejected_count = self.context_count = 0

    def _result(self, accepted: bool, reason: str, *, context=False):
        self.accepted_count += int(accepted and not context)
        self.rejected_count += int(not accepted)
        self.context_count += int(context)
        return {"accepted":accepted, "reason":reason, "context_only":context}

    def ingest(self, raw: Mapping[str,Any], *, now_s: float) -> dict:
        now_s = finite(now_s, "now_s")
        event = parse_event(raw)
        if self._last_now is not None and now_s < self._last_now:
            return self._result(False, "host_clock_reversed")
        self._last_now = now_s
        if event.synthetic != self.synthetic:
            return self._result(False, "synthetic_mismatch")
        if event.clock_id != self.estimator.clock_id:
            return self._result(False, "wrong_clock")
        age = now_s - event.timestamp
        if age < -self.clock_uncertainty_s:
            return self._result(False, "future_event")
        if age + self.clock_uncertainty_s > self.max_input_age_s:
            return self._result(False, "expired_event")
        if event.type in CONTEXT_TYPES:
            # Context is useful to other consumers, but never acquires the remote's identity.
            return self._result(True, "context_only", context=True)
        if event.target_id != self.estimator.target_id:
            return self._result(False, "wrong_target")
        expected = self.estimator.body_frame_id if event.type == "imu" else self.estimator.frame_id
        actual = event.data["pose_frame_id"] if event.type == "azimuth" else event.frame_id
        if actual != expected:
            return self._result(False, "wrong_frame")
        tolerance = self.estimator.config.timestamp_tolerance_s
        current = self.estimator.snapshot().timestamp_s
        if event.timestamp < current - tolerance:
            return self._result(False, "stale_event")
        # Keep identities through the complete freshness interval. A clock reversal
        # cannot extend that interval and synthetic/live traces cannot share it.
        cutoff = now_s - self.max_input_age_s - self.clock_uncertainty_s
        self._seen = {k:v for k,v in self._seen.items() if v >= cutoff}
        self._correlations = {k:v for k,v in self._correlations.items() if v >= cutoff}
        token = event.source_id, event.event_id
        if token in self._seen:
            return self._result(False, "duplicate_event")
        if event.correlation_id and event.correlation_id in self._correlations:
            return self._result(False, "correlated_evidence")
        if len(self._seen) >= self.max_ids or len(self._correlations) >= self.max_ids:
            return self._result(False, "identity_capacity")
        self._seen[token] = event.timestamp
        delta = event.timestamp - current
        if delta > tolerance:
            if self._last_imu is None:
                return self._result(False, "missing_imu")
            if event.timestamp - self._last_imu.timestamp > self.estimator.config.max_imu_gap_s + tolerance:
                return self._result(False, "imu_gap")
            held = IMUSample(meta(self._last_imu, timestamp=event.timestamp, derived=True),
                             **self._last_imu.to_dict()["data"])
            propagated = self.estimator.predict_imu(held)
            if not propagated.accepted:
                return self._result(False, "propagation_rejected")
        if event.type == "imu":
            result = self.estimator.predict_imu(IMUSample(meta(event), **event.to_dict()["data"]))
            if result.accepted:
                self._last_imu = event
        else:
            result = self.estimator.update(observation(event))
        if not result.accepted:
            return self._result(False, result.status)
        if event.correlation_id:
            self._correlations[event.correlation_id] = event.timestamp
        if event.type == "position":
            self._position_time = event.timestamp
            self._position_sigma = math.sqrt(float(np.linalg.eigvalsh(
                np.asarray(event.data["covariance_m2"]))[-1]))
            # The observation is at an antenna/sensor point. An unknown attitude
            # could displace a nonzero lever arm by up to twice its length.
            self._position_sigma += 2*float(np.linalg.norm(event.data.get("lever_arm_m",[0,0,0])))/3
        elif event.type in {"range", "rssi"}:
            # Preserve one latest observation for each surveyed anchor, not each packet.
            anchor = np.asarray(event.data["anchor_position_m"], dtype=float)
            if event.type == "range":
                variance = event.data["variance_m2"]
            else:
                distance = max(.01, float(np.linalg.norm(self.estimator.snapshot().position_m-anchor)))
                slope = math.log(10)*distance/(10*event.data["path_loss_exponent"])
                variance = event.data["variance_db2"]*slope*slope
            variance += (2*float(np.linalg.norm(event.data.get("lever_arm_m",[0,0,0])))/3)**2
            self._anchors[event.data["anchor_id"]] = (
                event.timestamp, anchor, variance)
        self._anchors = {k:v for k,v in self._anchors.items()
                         if event.timestamp-v[0] <= self.evidence_age_s}
        return self._result(True, "accepted")

    def _evidence(self, now_s: float, position: np.ndarray) -> tuple[float,float] | None:
        if self._position_time is not None and now_s-self._position_time <= self.evidence_age_s:
            return self._position_time+self.evidence_age_s, self._position_sigma
        recent = [(t,a,v) for t,a,v in self._anchors.values() if now_s-t <= self.evidence_age_s]
        anchors = [a for t,a,v in recent]
        if len(anchors) < 4:
            return None
        xyz = np.stack(anchors)
        # Coplanar ranges admit a mirror ambiguity even when a local Jacobian has
        # rank three. Refuse publication until 3D anchor geometry or independent
        # position resolves it. This is a conservative gate, not global relocalization.
        if np.linalg.matrix_rank(xyz - xyz.mean(axis=0), tol=.01) < 3:
            return None
        delta = position-xyz
        lengths = np.linalg.norm(delta, axis=1)
        if np.any(lengths < .01):
            return None
        singular = np.linalg.svd(delta/lengths[:,None], compute_uv=False)
        if singular[-1] > .1 and singular[0]/singular[-1] < 30.:
            jacobian = delta/lengths[:,None]
            variance = np.asarray([v for t,a,v in recent])
            if not np.all(np.isfinite(variance)) or np.any(variance <= 0):
                return None
            # Forming J.T W J squares the condition number and can invent a
            # precise inverse when only one direction has useful evidence.
            # Singular values of the whitened Jacobian give the weakest-axis
            # standard deviation directly, without that unstable inversion.
            weighted = jacobian/np.sqrt(variance[:,None])
            if not np.all(np.isfinite(weighted)):
                return None
            try:
                weighted_singular = np.linalg.svd(weighted, compute_uv=False)
            except np.linalg.LinAlgError:
                return None
            if (not np.all(np.isfinite(weighted_singular))
                    or weighted_singular[-1] <= 0
                    or weighted_singular[-1] <= weighted_singular[0]*1e-6):
                return None
            sigma = 1./float(weighted_singular[-1])
            if not math.isfinite(sigma):
                return None
            return min(t for t,a,v in recent)+self.evidence_age_s, sigma
        return None

    def publication(self, *, now_s: float) -> dict:
        now_s = finite(now_s, "now_s")
        state = self.estimator.snapshot()
        base = {"eligible":False, "synthetic":self.synthetic, "timestamp":state.timestamp_s,
                "frame_id":self.estimator.frame_id, "target_id":self.estimator.target_id}
        age = now_s-state.timestamp_s
        if age < -self.clock_uncertainty_s or age+self.clock_uncertainty_s > self.max_input_age_s:
            return dict(base, reason="stale_state")
        if self._last_imu is None or now_s-self._last_imu.timestamp > self.estimator.config.max_imu_gap_s:
            return dict(base, reason="stale_imu")
        evidence = self._evidence(now_s, state.position_m)
        if evidence is None:
            return dict(base, reason="no_fresh_3d_evidence")
        evidence_deadline, evidence_sigma = evidence
        sigma = math.sqrt(max(0., float(np.linalg.eigvalsh(state.covariance[:3,:3])[-1])))
        sigma = max(sigma, evidence_sigma)
        velocity_sigma = math.sqrt(max(0., float(np.linalg.eigvalsh(state.covariance[3:6,3:6])[-1])))
        # The empirical validation bound adds model/calibration error not covered
        # by the local EKF covariance. It must come from held-out physical traces.
        base_error = 3*sigma + self.validation_error_m
        speed = float(np.linalg.norm(state.velocity_mps))+3*velocity_sigma
        budget = self.max_accuracy_m-base_error
        if not math.isfinite(budget) or budget <= 0.:
            return dict(base, reason="uncertainty", accuracy_m=base_error)
        # Keep the *stored* XYZ valid throughout its future HA hold, rather than
        # quoting uncertainty only at send time. The acceleration envelope is an
        # explicit model assumption to validate on physical traces, not a sensor.
        acceleration = self.max_acceleration_mps2
        horizon = 2*budget/(math.sqrt(speed*speed+2*acceleration*budget)+speed)
        current_age = max(0., age+self.clock_uncertainty_s)
        ttl = min(self.max_hold_s, horizon-current_age,
                  self.max_input_age_s-age-self.clock_uncertainty_s,
                  evidence_deadline-now_s-self.clock_uncertainty_s,
                  self._last_imu.timestamp+self.estimator.config.max_imu_gap_s-now_s-self.clock_uncertainty_s)
        if ttl <= .001:
            return dict(base, reason="uncertainty")
        horizon = current_age+ttl
        bound = base_error+speed*horizon+.5*acceleration*horizon*horizon
        if not math.isfinite(bound) or bound > self.max_accuracy_m+1e-12:
            return dict(base, reason="stale_state")
        return dict(base, eligible=True, reason="eligible", generated_at_s=now_s, position_m=state.position_m.tolist(),
                    accuracy_m=min(bound,self.max_accuracy_m), valid_for_s=ttl)
