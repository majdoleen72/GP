"""Experimental normalized image polygons; NOT calibrated distances."""
import cv2
import numpy as np
from config import WARNING_POLYGON, CRITICAL_POLYGON, WARNING_POLYGON_COLOR, CRITICAL_POLYGON_COLOR, POLYGON_ALPHA

ZONE_OUTSIDE = "OUTSIDE"
ZONE_WARNING = "WARNING"
ZONE_CRITICAL = "CRITICAL"

def get_polygons(frame_shape):
    h, w = frame_shape[:2]
    def pixels(points):
        return np.array([(round(x * (w-1)), round(y * (h-1))) for x,y in points], dtype=np.int32)
    return pixels(WARNING_POLYGON), pixels(CRITICAL_POLYGON)

def classify_zone(bbox, frame_shape):
    warning, critical = get_polygons(frame_shape)
    x1, _, x2, y2 = bbox
    pt = (float((x1+x2)/2), float(y2))
    if cv2.pointPolygonTest(critical, pt, False) >= 0:
        return ZONE_CRITICAL
    if cv2.pointPolygonTest(warning, pt, False) >= 0:
        return ZONE_WARNING
    return ZONE_OUTSIDE

def draw_polygons(frame):
    warning, critical = get_polygons(frame.shape)
    overlay = frame.copy()
    cv2.fillPoly(overlay, [warning], WARNING_POLYGON_COLOR)
    cv2.fillPoly(overlay, [critical], CRITICAL_POLYGON_COLOR)
    cv2.addWeighted(overlay, POLYGON_ALPHA, frame, 1-POLYGON_ALPHA, 0, frame)
    cv2.polylines(frame, [warning], True, WARNING_POLYGON_COLOR, 2)
    cv2.polylines(frame, [critical], True, CRITICAL_POLYGON_COLOR, 2)
    return frame
