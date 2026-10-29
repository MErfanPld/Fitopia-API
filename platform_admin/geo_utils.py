"""استخراج lat/lng از لینک گوگل‌مپ، نشان، یا متن مختصات."""
from __future__ import annotations

import re
from typing import Optional, Tuple

# @lat,lng یا @lat,lng,zoom
_AT = re.compile(
    r"@(-?\d{1,2}(?:\.\d+)?),\s*(-?\d{1,3}(?:\.\d+)?)(?:\s*,\s*[\d.]+[a-z]?)?",
    re.I,
)
# q=lat,lng / query= / ll= / center=
_Q = re.compile(
    r"(?:[?&](?:q|query|ll|center|destination)=)(-?\d{1,2}(?:\.\d+)?)[,\s]+(-?\d{1,3}(?:\.\d+)?)",
    re.I,
)
# !3dLAT!4dLNG (گوگل)
_BANG = re.compile(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)")
# نشان: lat= & lng= یا latitude=
_NESHAN_QS = re.compile(
    r"(?:lat|latitude)=(-?\d+\.\d+).{0,80}?(?:lng|lon|longitude)=(-?\d+\.\d+)",
    re.I,
)
_NESHAN_QS_REV = re.compile(
    r"(?:lng|lon|longitude)=(-?\d+\.\d+).{0,80}?(?:lat|latitude)=(-?\d+\.\d+)",
    re.I,
)
# متن ساده: 35.6892, 51.3890
_PLAIN = re.compile(
    r"^(-?\d{1,2}(?:\.\d+)?)\s*[,\s]\s*(-?\d{1,3}(?:\.\d+)?)$"
)


def parse_lat_lng(text: str) -> Optional[Tuple[float, float]]:
    if not text:
        return None
    s = str(text).strip()

    m = _PLAIN.match(s)
    if m:
        return _valid(float(m.group(1)), float(m.group(2)))

    m = _AT.search(s)
    if m:
        return _valid(float(m.group(1)), float(m.group(2)))

    m = _BANG.search(s)
    if m:
        return _valid(float(m.group(1)), float(m.group(2)))

    m = _Q.search(s)
    if m:
        return _valid(float(m.group(1)), float(m.group(2)))

    m = _NESHAN_QS.search(s)
    if m:
        return _valid(float(m.group(1)), float(m.group(2)))

    m = _NESHAN_QS_REV.search(s)
    if m:
        # group1=lng group2=lat
        return _valid(float(m.group(2)), float(m.group(1)))

    # نشان مسیر: /#/maps/... یا مختصات داخل مسیر
    m = re.search(
        r"(-?\d{2}\.\d{3,}),\s*(-?\d{2}\.\d{3,})",
        s,
    )
    if m:
        return _valid(float(m.group(1)), float(m.group(2)))

    return None


def _valid(lat: float, lng: float) -> Optional[Tuple[float, float]]:
    if -90 <= lat <= 90 and -180 <= lng <= 180:
        return lat, lng
    # گاهی ترتیب lng,lat اشتباه paste می‌شود
    if -90 <= lng <= 90 and -180 <= lat <= 180:
        return lng, lat
    return None
