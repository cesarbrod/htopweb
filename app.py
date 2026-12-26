"""
htop web interface — a beautiful web front-end for system/process monitoring.

Reads live data from /proc (the same sources htop uses) and serves it through
Flask, styled with the BrodTec look stolen from linkedin_articles.
"""

import glob
import os
import pwd
import re
import time
from flask import Flask, render_template, jsonify, request

app = Flask(__name__)
app.secret_key = os.urandom(24)

CLK_TCK = os.sysconf("SC_CLK_TCK")

# ── Module-level state for delta-based CPU% computation ──────────────────────
_prev_stat = None          # (total_ticks, idle_ticks) aggregate /proc/stat
_prev_cpu = {}             # label -> (total_ticks, idle_ticks) per CPU
_prev_proc = {}            # pid -> (utime+stime) ticks
_prev_time = None          # timestamp of previous read


def _read_cpu_entries():
    """Return list of (label, total_ticks, idle_ticks) for each CPU line."""
    entries = []
    with open("/proc/stat") as f:
        for line in f:
            parts = line.split()
            if not parts:
                continue
            label = parts[0]
            if not label.startswith("cpu"):
                continue
            nums = [int(x) for x in parts[1:]]
            total = sum(nums)
            idle = nums[3] if len(nums) > 3 else 0
            entries.append((label, total, idle))
    return entries


def _read_proc_stat(pid):
    """Return parsed fields from /proc/pid/stat, handling comm with parens."""
    path = f"/proc/{pid}/stat"
    try:
        with open(path) as f:
            line = f.read()
    except FileNotFoundError:
        return None
    end = line.rfind(")")
    if end == -1:
        return None
    fields = line[end + 2:].split()
    try:
        return {
            "state": fields[0],
            "ppid": int(fields[1]),
            "utime": int(fields[11]),
            "stime": int(fields[12]),
            "priority": int(fields[15]),
            "nice": int(fields[16]),
            "num_threads": int(fields[17]),
            "starttime": int(fields[19]),
        }
    except (IndexError, ValueError):
        return None


def _read_status(pid):
    """Return selected fields from /proc/pid/status."""
    info = {}
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith(("State:", "Uid:", "VmRSS:", "VmSize:", "Name:")):
                    key, _, val = line.partition(":")
                    info[key.strip()] = val.strip()
    except FileNotFoundError:
        pass
    return info


def _username(uid):
    try:
        return pwd.getpwuid(int(uid)).pw_name
    except KeyError:
        return str(uid)


def human_bytes(kb):
    if kb is None or kb == 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    val = kb * 1024
    i = 0
    while val >= 1024 and i < len(units) - 1:
        val /= 1024
        i += 1
    return f"{val:.1f} {units[i]}"


def fmt_uptime(seconds):
    days = int(seconds // 86400)
    hours = int((seconds % 86400) // 3600)
    mins = int((seconds % 3600) // 60)
    if days:
        return f"{days} days, {hours:02d}:{mins:02d}"
    return f"{hours:02d}:{mins:02d}"


def collect_system():
    """Gather system-wide stats: per-CPU, memory, swap, tasks, load, uptime."""
    global _prev_stat, _prev_cpu, _prev_time

    now = time.time()

    # uptime
    with open("/proc/uptime") as f:
        uptime_sec = float(f.read().split()[0])

    # loadavg
    with open("/proc/loadavg") as f:
        load = [float(x) for x in f.read().split()[:3]]

    # meminfo
    mem = {}
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith(("MemTotal:", "MemAvailable:", "MemFree:",
                                "Buffers:", "Cached:", "SwapTotal:", "SwapFree:")):
                key, _, val = line.partition(":")
                mem[key.strip()] = int(val.split()[0])

    mem_total = mem.get("MemTotal", 0)
    mem_avail = mem.get("MemAvailable", 0)
    mem_used = mem_total - mem_avail if mem_total and mem_avail else 0
    mem_pct = (mem_used / mem_total * 100) if mem_total else 0

    swap_total = mem.get("SwapTotal", 0)
    swap_free = mem.get("SwapFree", 0)
    swap_used = swap_total - swap_free if swap_total else 0
    swap_pct = (swap_used / swap_total * 100) if swap_total else 0

    # cpu model + cores
    cpu_model = "unknown"
    cores = 0
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    cpu_model = line.split(":", 1)[1].strip()
                if line.startswith("processor"):
                    cores += 1
    except FileNotFoundError:
        pass

    # per-CPU entries from /proc/stat
    entries = _read_cpu_entries()
    cpus = []
    # entries[0] is the aggregate "cpu"; skip it for per-CPU display
    for label, total, idle in entries[1:]:
        pct = 0.0
        prev = _prev_cpu.get(label)
        if prev is not None and _prev_time is not None:
            dt = now - _prev_time
            if dt > 0:
                total_d = total - prev[0]
                idle_d = idle - prev[1]
                if total_d > 0:
                    pct = max(0.0, min(100.0, (1.0 - idle_d / total_d) * 100.0))
        _prev_cpu[label] = (total, idle)
        cpus.append({"label": label, "pct": round(pct, 1)})

    # aggregate system CPU%
    sys_cpu = 0.0
    agg = entries[0] if entries else None
    if agg is not None and _prev_stat is not None and _prev_time is not None:
        dt = now - _prev_time
        if dt > 0:
            total_d = agg[1] - _prev_stat[0]
            idle_d = agg[2] - _prev_stat[1]
            if total_d > 0:
                sys_cpu = max(0.0, min(100.0, (1.0 - idle_d / total_d) * 100.0))
    if agg is not None:
        _prev_stat = (agg[1], agg[2])
    _prev_time = now

    tasks = len([p for p in glob.glob("/proc/[0-9]*")])

    return {
        "cpus": cpus,
        "sys_cpu": round(sys_cpu, 1),
        "cores": cores,
        "cpu_model": cpu_model,
        "mem_total": human_bytes(mem_total),
        "mem_used": human_bytes(mem_used),
        "mem_pct": round(mem_pct, 1),
        "swap_total": human_bytes(swap_total),
        "swap_used": human_bytes(swap_used),
        "swap_pct": round(swap_pct, 1),
        "tasks": tasks,
        "load1": load[0],
        "load5": load[1],
        "load15": load[2],
        "uptime": fmt_uptime(uptime_sec),
    }


def collect_processes(sort_by="cpu"):
    """Gather per-process stats with instantaneous CPU% via delta sampling."""
    global _prev_proc, _prev_time

    now = time.time()

    processes = []
    for path in glob.glob("/proc/[0-9]*"):
        pid = int(os.path.basename(path))
        pstat = _read_proc_stat(pid)
        if pstat is None:
            continue
        status = _read_status(pid)

        # CPU% delta for this process
        p_cpu = 0.0
        cur_ticks = pstat["utime"] + pstat["stime"]
        prev = _prev_proc.get(pid)
        if prev is not None and _prev_time is not None:
            dt = now - _prev_time
            if dt > 0:
                tick_d = cur_ticks - prev
                p_cpu = max(0.0, min(100.0, (tick_d / CLK_TCK) / dt * 100.0))
        _prev_proc[pid] = cur_ticks

        # Memory
        vmrss_str = status.get("VmRSS", "0 kB")
        try:
            vmrss_kb = int(vmrss_str.split()[0])
        except (ValueError, IndexError):
            vmrss_kb = 0
        mem_total_kb = None
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        mem_total_kb = int(line.split()[1])
                        break
        except FileNotFoundError:
            pass
        mem_pct = (vmrss_kb / mem_total_kb * 100) if mem_total_kb else 0

        # User
        uid_match = re.match(r"(\d+)", status.get("Uid", "0"))
        uid = int(uid_match.group(1)) if uid_match else 0
        user = _username(uid)

        state = status.get("State", pstat["state"])
        state_short = state.split("(")[0].strip() if state else pstat["state"]

        cmd = _read_cmdline(pid)
        if not cmd:
            cmd = status.get("Name", f"pid {pid}")

        total_sec = cur_ticks / CLK_TCK
        h = int(total_sec // 3600)
        m = int((total_sec % 3600) // 60)
        s = int(total_sec % 60)
        cputime = f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

        processes.append({
            "pid": pid,
            "user": user,
            "pr": pstat["priority"],
            "ni": pstat["nice"],
            "virt": "—",
            "res": f"{vmrss_kb/1024:.1f}",
            "shr": "—",
            "cpu": round(p_cpu, 1),
            "mem": round(mem_pct, 1),
            "time": cputime,
            "state": state_short,
            "threads": pstat["num_threads"],
            "cmd": cmd,
        })

    # Sort
    if sort_by == "pid":
        processes.sort(key=lambda p: p["pid"], reverse=False)
    elif sort_by == "pri":
        processes.sort(key=lambda p: p["pr"], reverse=True)
    elif sort_by == "ni":
        processes.sort(key=lambda p: p["ni"], reverse=True)
    elif sort_by == "res":
        processes.sort(key=lambda p: float(p["res"]), reverse=True)
    elif sort_by == "mem":
        processes.sort(key=lambda p: p["mem"], reverse=True)
    elif sort_by == "user":
        processes.sort(key=lambda p: p["user"])
    elif sort_by == "time":
        processes.sort(key=lambda p: p["time"], reverse=True)
    elif sort_by == "thr":
        processes.sort(key=lambda p: p["threads"], reverse=True)
    elif sort_by == "cmd":
        processes.sort(key=lambda p: p["cmd"])
    else:
        processes.sort(key=lambda p: p["cpu"], reverse=True)

    return {
        "sys_cpu": 0.0,
        "processes": processes[:200],
    }


def _read_cmdline(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return ""
    parts = [p.decode("utf-8", "replace") for p in raw.split(b"\0") if p]
    return " ".join(parts) or f"[{pid}]"


# ── Routes ───────────────────────────────────────────────────────────────────

@app.route("/", methods=["GET"])
def index():
    sys_info = collect_system()
    proc_info = collect_processes(request.args.get("sort", "cpu"))
    # Use the aggregate sys_cpu computed in collect_system
    return render_template(
        "index.html",
        sys=sys_info,
        proc=proc_info,
        sort=request.args.get("sort", "cpu"),
        min=min,
        max=max,
    )


@app.route("/api/stats", methods=["GET"])
def api_stats():
    return jsonify(collect_system())


@app.route("/api/processes", methods=["GET"])
def api_processes():
    data = collect_processes(request.args.get("sort", "cpu"))
    # overlay aggregate sys_cpu from a fresh system read for the live bar
    sys_info = collect_system()
    data["sys_cpu"] = sys_info["sys_cpu"]
    data["cpus"] = sys_info["cpus"]
    return jsonify(data)


@app.route("/api/search", methods=["GET"])
def api_search():
    """Autocomplete search over running process names."""
    q = (request.args.get("q", "") or "").strip()
    if not q:
        return jsonify({"matches": []})
    matches = []
    seen = set()
    for path in glob.glob("/proc/[0-9]*"):
        pid = int(os.path.basename(path))
        pstat = _read_proc_stat(pid)
        if pstat is None:
            continue
        status = _read_status(pid)
        name = status.get("Name", "")
        cmd = _read_cmdline(pid)
        label = name or cmd.split(" ")[0] if cmd else f"pid {pid}"
        haystack = f"{label} {cmd}".lower()
        if q.lower() in haystack and pid not in seen:
            seen.add(pid)
            matches.append({
                "pid": pid,
                "name": label,
                "cmd": cmd,
                "user": _username(
                    int(re.match(r"(\d+)", status.get("Uid", "0")).group(1))
                    if re.match(r"(\d+)", status.get("Uid", "0")) else 0
                ),
            })
        if len(matches) >= 20:
            break
    return jsonify({"matches": matches})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
