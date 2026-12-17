"""Reading the local GCMT CSV and the EarthScope moment-tensor catalogue."""
import csv
import datetime as dt
import json
import math
import os
import time

from qgis.core import QgsApplication, QgsBlockingNetworkRequest
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from .compat import HTTP_STATUS_ATTRIBUTE, NETWORK_NO_ERROR

EARTHSCOPE_PORTAL = "https://data.earthscope.org/app/products/portal/moment_tensor/"
EARTHSCOPE_YEAR_URL = "https://data.earthscope.org/app/products/portal/catalog/moment_tensor/{year}/events.json"
FIRST_YEAR = 1962          # first year of the GCMT catalogue; earlier dates are ignored
MIN_DATE = dt.date(FIRST_YEAR, 1, 1)

GITHUB_REPO = "NimaDolatabadi/Focal-Mechanism"
DB_NAME = "world.1962.2026.csv"
DB_URL = "https://raw.githubusercontent.com/%s/main/data/{name}" % GITHUB_REPO
DB_API_URL = "https://api.github.com/repos/%s/contents/data?ref=main" % GITHUB_REPO
DB_CHECK_INTERVAL = 24 * 3600   # look for a newer database on GitHub at most once a day


class Event:
    __slots__ = ("event_id", "time", "lat", "lon", "depth", "mw", "mag_type", "mb", "ms",
                 "strike1", "dip1", "rake1", "strike2", "dip2", "rake2", "region", "source", "x")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


def moment_to_mw(m0_dyne_cm):
    """Hanks & Kanamori (1979) moment magnitude, M0 in dyne-cm.

    GCMT publishes 2/3 * (log10(M0) - 16.1), which is about 0.03 lower; see the README (Database)."""
    return 2.0 / 3.0 * math.log10(m0_dyne_cm) - 10.7


def _parse_dt(date_s, time_s):
    y, mo, d = (int(x) for x in date_s.replace("-", "/").split("/"))
    h, mi, s = time_s.split(":")
    # NDK times can carry seconds == 60.0, so build with a timedelta
    return dt.datetime(y, mo, d) + dt.timedelta(hours=int(h), minutes=int(mi), seconds=float(s))


def exponents_path_for(csv_path):
    root, ext = os.path.splitext(csv_path)
    return root + ".exponents" + ext


def local_coverage(csv_path):
    """(first, last) event datetime of a date-sorted CSV, read from its head and tail only."""
    with open(csv_path, "rb") as f:
        hdr = [h.strip() for h in next(csv.reader([f.readline().decode("latin-1")]))]
        missing = [n for n in ("date", "time") if n not in hdr]
        if missing:
            raise ValueError("CSV is missing columns: " + ", ".join(missing))
        di, ti = hdr.index("date"), hdr.index("time")
        first = next(csv.reader([f.readline().decode("latin-1")]))
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - 4096))
        tail = [line for line in f.read().decode("latin-1").splitlines() if line.strip()]
        last = next(csv.reader([tail[-1]]))
    return _parse_dt(first[di], first[ti]), _parse_dt(last[di], last[ti])


_LOCAL_CACHE = {}


def load_local(csv_path, feedback=None):
    """All events of the local CSV (cached per path + modification time)."""
    exp_path = exponents_path_for(csv_path)
    key = (csv_path, os.path.getmtime(csv_path),
           os.path.getmtime(exp_path) if os.path.exists(exp_path) else None)
    if key in _LOCAL_CACHE:
        return _LOCAL_CACHE[key]

    exponents = {}
    if os.path.exists(exp_path):
        with open(exp_path, newline="", encoding="latin-1") as f:
            r = csv.reader(f)
            next(r, None)
            for row in r:
                if len(row) >= 2:
                    exponents[row[0].strip()] = int(row[1])

    events = []
    with open(csv_path, newline="", encoding="latin-1") as f:
        r = csv.reader(f)
        hdr = next(r)
        col = {}
        for i, h in enumerate(hdr):
            col.setdefault(h.strip(), i)
        need = ["date", "time", "Location", "Event", "CENTROID_Latitude", "CENTROID_Longitude", "Depth",
                "Mb", "Ms", "Scalar_moment", "Strike1", "Dip1", "Rake1", "Strike2", "Dip2", "Rake2"]
        missing = [n for n in need if n not in col]
        if missing:
            raise ValueError("CSV is missing columns: " + ", ".join(missing))
        c = {n: col[n] for n in need}
        for n, row in enumerate(r):
            if feedback is not None and n % 5000 == 0 and feedback.isCanceled():
                return []
            try:
                eid = row[c["Event"]].strip()
                mb, ms = float(row[c["Mb"]]), float(row[c["Ms"]])
                exp = exponents.get(eid)
                if exp is not None:
                    mw, mtype = moment_to_mw(float(row[c["Scalar_moment"]]) * 10.0 ** exp), "Mw"
                else:
                    mw, mtype = max(mb, ms), ("Ms" if ms >= mb else "mb")
                events.append(Event(
                    event_id=eid, time=_parse_dt(row[c["date"]], row[c["time"]]),
                    lat=float(row[c["CENTROID_Latitude"]]), lon=float(row[c["CENTROID_Longitude"]]),
                    depth=float(row[c["Depth"]]), mw=round(mw, 2), mag_type=mtype, mb=mb, ms=ms,
                    strike1=float(row[c["Strike1"]]), dip1=float(row[c["Dip1"]]), rake1=float(row[c["Rake1"]]),
                    strike2=float(row[c["Strike2"]]), dip2=float(row[c["Dip2"]]), rake2=float(row[c["Rake2"]]),
                    region=row[c["Location"]].strip(), source="local"))
            except (ValueError, IndexError):
                continue
    _LOCAL_CACHE.clear()
    _LOCAL_CACHE[key] = events
    return events


def cache_dir():
    d = os.path.join(QgsApplication.qgisSettingsDirPath(), "cache", "focal_mechanisms")
    os.makedirs(d, exist_ok=True)
    return d


def _get(url, feedback=None, progress=None):
    req = QNetworkRequest(QUrl(url))
    req.setRawHeader(b"User-Agent", b"QGIS-FocalMechanisms-plugin")
    net = QgsBlockingNetworkRequest()
    if progress is not None:
        net.downloadProgress.connect(progress)
    err = net.get(req, True, feedback)
    reply = net.reply()
    status = reply.attribute(HTTP_STATUS_ATTRIBUTE)
    if err != NETWORK_NO_ERROR or status != 200:
        raise RuntimeError("%s (HTTP %s): %s" % (url, status, net.errorMessage()))
    data = bytes(reply.content())
    if not data:
        raise RuntimeError("%s returned an empty response" % url)
    return data


def _remote_shas(feedback=None):
    """{file name: git blob sha} of the data/ folder of the GitHub repository (one small API call)."""
    listing = json.loads(_get(DB_API_URL, feedback).decode("utf-8"))
    return {item["name"]: item["sha"] for item in listing if item.get("type") == "file"}


def online_database_path():
    """Where the GitHub database is cached (it may not exist yet)."""
    return os.path.join(cache_dir(), "db", DB_NAME)


def ensure_online_database(feedback=None, log=None, progress=None):
    """Make sure the GitHub database (CSV + exponents) is cached and current; return the CSV path.

    At most once a day the repository is asked for the files' git hashes; a file is downloaded
    only if it is missing or its hash changed. Without internet a cached copy is used."""
    path = online_database_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    files = {DB_NAME: path, os.path.basename(exponents_path_for(DB_NAME)): exponents_path_for(path)}
    stamp = path + ".checked"
    have_all = all(os.path.exists(p) for p in files.values())
    if have_all and os.path.exists(stamp) and time.time() - os.path.getmtime(stamp) < DB_CHECK_INTERVAL:
        return path
    try:
        try:
            remote = _remote_shas(feedback)
        except Exception as ex:   # noqa: BLE001 - API unavailable/rate limited: fall back to plain download
            if have_all:
                raise
            remote = {}
            if log:
                log("GitHub API unavailable (%s); downloading the database directly" % ex)
        for name, target in files.items():
            sha_file = target + ".sha"
            local_sha = open(sha_file).read().strip() if os.path.exists(sha_file) else None
            if os.path.exists(target) and remote.get(name) and remote[name] == local_sha:
                continue
            data = _get(DB_URL.format(name=name), feedback, progress if name == DB_NAME else None)
            with open(target + ".tmp", "wb") as f:
                f.write(data)
            os.replace(target + ".tmp", target)
            if remote.get(name):
                with open(sha_file, "w") as f:
                    f.write(remote[name])
            if log:
                log("Downloaded %s from GitHub (%.1f MB)" % (name, len(data) / 1e6))
        with open(stamp, "w") as f:
            f.write(str(time.time()))
    except Exception as ex:   # noqa: BLE001
        if have_all:
            if log:
                log("Could not check the database on GitHub (%s); using the cached copy" % ex)
            return path
        raise RuntimeError("Could not download the focal-mechanism database from GitHub: %s" % ex)
    return path


def fetch_earthscope_year(year, feedback=None, log=None):
    """Event dict for one year from EarthScope (cached on disk).

    Past years are cached for 30 days, the current and previous year for 6 hours."""
    path = os.path.join(cache_dir(), "%d.json" % year)
    max_age = 6 * 3600 if year >= dt.date.today().year - 1 else 30 * 86400
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age:
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    url = EARTHSCOPE_YEAR_URL.format(year=year)
    req = QNetworkRequest(QUrl(url))
    req.setRawHeader(b"User-Agent", b"QGIS-FocalMechanisms-plugin")
    net = QgsBlockingNetworkRequest()
    err = net.get(req, True, feedback)
    if err != NETWORK_NO_ERROR:
        status = net.reply().attribute(HTTP_STATUS_ATTRIBUTE)
        if status == 404:
            if log:
                log("EarthScope has no catalogue for %d" % year)
            return {}
        if os.path.exists(path):          # stale cache beats nothing
            if log:
                log("Download of %d failed (%s); using cached copy" % (year, net.errorMessage()))
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        raise RuntimeError("EarthScope download failed for %d: %s" % (year, net.errorMessage()))
    data = bytes(net.reply().content())
    try:
        events = json.loads(data.decode("utf-8"))
        if not isinstance(events, dict):
            raise ValueError("unexpected JSON layout")
    except ValueError as ex:
        if os.path.exists(path):
            if log:
                log("EarthScope returned an invalid response for %d (%s); using cached copy" % (year, ex))
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        raise RuntimeError("EarthScope returned an invalid response for %d (%d bytes): %s"
                           % (year, len(data), ex))
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)
    return events


def parse_earthscope(events_dict):
    out = []
    for v in events_dict.values():
        try:
            np1 = v["NodalPlanes"]["NodalPlane1"]
            np2 = v["NodalPlanes"]["NodalPlane2"]
            t = dt.datetime.fromisoformat(v["Time"].replace("Z", ""))
            mag = float(v["Magnitude"])
            out.append(Event(
                event_id=v.get("EventName", ""), time=t, lat=float(v["Latitude"]), lon=float(v["Longitude"]),
                depth=float(v["Depth"]), mw=round(mag, 2), mag_type=(v.get("MagnitudeType") or "Mw").capitalize(),
                mb=None, ms=None,
                strike1=float(np1["Strike"]), dip1=float(np1["Dip"]), rake1=float(np1["Rake"]),
                strike2=float(np2["Strike"]), dip2=float(np2["Dip"]), rake2=float(np2["Rake"]),
                region=v.get("Region", ""), source="earthscope"))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def missing_intervals(start, end, cov_first, cov_last):
    """Parts of [start, end] outside the local coverage [cov_first, cov_last]."""
    out = []
    if cov_first is None:
        return [(start, end)]
    if start < cov_first:
        out.append((start, min(end, cov_first)))
    if end > cov_last:
        out.append((max(start, cov_last), end))
    return out
