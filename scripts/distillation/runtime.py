"""Local resource checks and durable per-example outputs for long runs."""
import fcntl
import json
import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from app.identity import canonical_json


def digest(value):
    return sha256(canonical_json(value).encode()).hexdigest()


def verify_observation(client, trace_id, observation_id, name):
    client.flush()
    for _ in range(20):
        page = client.api.observations.get_many(trace_id=trace_id, name=name, fields="basic", limit=10)
        if any(row.id == observation_id for row in page.data):
            return
        time.sleep(0.5)
    raise RuntimeError(f"Missing local telemetry for {trace_id}")


def verify_file(path):
    data = json.loads(path.read_text())
    if digest(data["payload"]) != data["sha256"]:
        raise ValueError(f"Changed artifact {path}")
    return data["payload"]


def resources(directory):
    memory = Path("/proc/meminfo").read_text().splitlines()
    available = next(line.split()[1] for line in memory if line.startswith("MemAvailable:"))
    stats = {"available_gib": round(int(available) / 2**20, 2),
             "disk_free_gib": round(shutil.disk_usage(directory).free / 2**30, 2)}
    for sensor in Path("/sys/class/hwmon").glob("hwmon*"):
        name = (sensor / "name").read_text().strip()
        if name in {"amdgpu", "k10temp"} and (sensor / "temp1_input").exists():
            stats[name + "_c"] = int((sensor / "temp1_input").read_text()) / 1000
    for used in Path("/sys/class/drm").glob("card*/device/mem_info_gtt_used"):
        limit = used.with_name("mem_info_gtt_total")
        stats["gtt_free_gib"] = round((int(limit.read_text()) - int(used.read_text())) / 2**30, 2)
    return stats


def check_resources(directory, *, min_ram=20, min_disk=40, min_gtt=4):
    for _ in range(12):
        stats = resources(directory)
        if (stats["available_gib"] < min_ram or stats["disk_free_gib"] < min_disk
                or ("gtt_free_gib" in stats and stats["gtt_free_gib"] < min_gtt)):
            raise RuntimeError(f"Resource reserve reached, stopping at checkpoint: {stats}")
        if max(stats.get("k10temp_c", 0), stats.get("amdgpu_c", 0)) < 88:
            return stats
        print(json.dumps({"cooling": stats}), flush=True)
        time.sleep(10)
    raise RuntimeError("Temperature remained elevated during cooldown")


@contextmanager
def exclusive(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
        temporary = Path(out.name)
        try:
            json.dump(value, out, ensure_ascii=False, allow_nan=False)
            out.flush()
            os.fsync(out.fileno())
            # One-off app containers write as root inside the private host workspace.
            os.fchmod(out.fileno(), 0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
