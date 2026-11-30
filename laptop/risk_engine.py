"""Experimental RiderShield risk fusion; not validated collision prediction."""
from enum import IntEnum
from config import (TTC_UNSAFE_BELOW_S, TTC_MEDIUM_BELOW_S, PATH_CENTER_TOLERANCE,
                    RISK_ESCALATE_HIGH_FRAMES, RISK_DEESCALATE_HOLD_S,
                    RISK_DEESCALATE_HIGH_CONSECUTIVE)
from polygon_zones import ZONE_OUTSIDE, ZONE_WARNING, ZONE_CRITICAL

class Risk(IntEnum):
    SAFE = 0
    MEDIUM = 1
    HIGH = 2

def fuse_vehicle_risk(zone, ttc_info, bbox, frame_width, motorcycle_speed_kmh=None):
    # Image center is only a rough proxy for collision path, not lane geometry.
    x1, _, x2, _ = bbox
    relevant = abs((x1+x2)/2 - frame_width/2) <= PATH_CENTER_TOLERANCE * frame_width
    value = (ttc_info or {}).get('ttc')
    approaching = (ttc_info or {}).get('approaching') is True
    reliable = (ttc_info or {}).get('reliable') is True
    valid = reliable and approaching and value is not None and 0 < value < float('inf')
    # TTC outside the polygons remains a warning; the zones are not physical distance.
    if valid and relevant and value < TTC_UNSAFE_BELOW_S:
        return Risk.HIGH
    if valid and relevant and zone == ZONE_CRITICAL and value < TTC_MEDIUM_BELOW_S:
        return Risk.HIGH
    if zone in (ZONE_WARNING, ZONE_CRITICAL):
        return Risk.MEDIUM
    if valid and relevant and value < TTC_MEDIUM_BELOW_S:
        return Risk.MEDIUM
    return Risk.SAFE

class RiskStabilizer:
    def __init__(self):
        self.reset()
    def reset(self):
        self.current = Risk.SAFE
        self.high_streak = 0
        self.below_high_streak = 0
        self.last_high_time = None
        self.lower_since = None
    def update(self, raw, now):
        if raw == Risk.HIGH:
            self.high_streak += 1
            self.below_high_streak = 0
            self.lower_since = None
            if self.high_streak >= RISK_ESCALATE_HIGH_FRAMES:
                self.current = Risk.HIGH
                self.last_high_time = now
            return self.current
        self.high_streak = 0
        if self.current == Risk.HIGH:
            self.below_high_streak += 1
            if self.lower_since is None:
                self.lower_since = now
            if (self.below_high_streak >= RISK_DEESCALATE_HIGH_CONSECUTIVE
                and now-self.lower_since >= RISK_DEESCALATE_HOLD_S):
                self.current = raw
                self.lower_since = None
            return self.current
        if raw > self.current:
            self.current = raw
            self.lower_since = None
        elif raw < self.current:
            if self.lower_since is None:
                self.lower_since = now
            if now-self.lower_since >= RISK_DEESCALATE_HOLD_S:
                self.current = raw
                self.lower_since = None
        else:
            self.lower_since = None
        return self.current

def aggregate_overall(risks):
    return max(risks, default=Risk.SAFE)
