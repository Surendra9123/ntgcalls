"""Compare the CPU cost of two ntgcalls builds on the same media.

Each measurement runs in a fresh process that loads one build, sets up a
loopback P2P call between two NTgCalls instances (no Telegram involved), and
streams ffmpeg test sources the way a music bot does: 48 kHz stereo s16le,
and optionally raw yuv420p video, piped from ffmpeg without -re. After a
warm-up the CPU time of every thread is sampled over a fixed window. The
receiving instance decodes what it gets, so the report can show that both
builds delivered the same resolution and frame rate.

    python benchmarks/cpu_compare.py \\
        --build upstream=path/to/original/ntgcalls.cpython-314-x86_64-linux-gnu.so \\
        --build shraddha=path/to/patched/ntgcalls.cpython-314-x86_64-linux-gnu.so \\
        --json results.json --markdown results.md
"""

import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
import time

SCENARIOS = {
    "audio": {"label": "Audio only (48 kHz stereo)", "video": None},
    "480p": {"label": "Audio + 854x480 @ 30 fps", "video": (854, 480, 30)},
    "720p": {"label": "Audio + 1280x720 @ 30 fps", "video": (1280, 720, 30)},
}

GROUPS = [
    ("video_encoder", "Video encoder", ("VideoEncoderQue",)),
    ("audio_encoder", "Audio encoder", ("AudioEncoderQue",)),
    ("reader", "Frame reader", ("ThreadedReader_", "ReaderRead", "ReaderPace")),
    ("log_sink", "Log sink", ("LogSink",)),
    ("network", "Network", ("ntg-net",)),
    ("receiver", "Test receiver (decode)", ("IncomingVideoSt", "VideoDecoderQue", "AudioDecoderQue")),
]
SENDER = ("video_encoder", "audio_encoder", "reader", "log_sink")


def thread_cpu():
    tick = os.sysconf("SC_CLK_TCK")
    out = {}
    for tid in os.listdir("/proc/self/task"):
        try:
            with open(f"/proc/self/task/{tid}/comm") as f:
                name = f.read().strip()
            with open(f"/proc/self/task/{tid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError):
            continue
        out[name] = out.get(name, 0.0) + (int(fields[11]) + int(fields[12])) / tick
    return out


def describe(ntg, kind, *args, **extras):
    cls = getattr(ntg, kind)
    if not hasattr(ntg, "Format"):
        return cls(*args)
    return cls(*args, **extras)


def process_usage():
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime + r.ru_stime, r.ru_nvcsw + r.ru_nivcsw


async def measure(ntg, scenario, warmup, duration):
    loop = asyncio.get_running_loop()
    sender, receiver = ntg.NTgCalls(), ntg.NTgCalls()
    connected = {"sender": asyncio.Event(), "receiver": asyncio.Event()}
    received = {"frames": 0, "size": None}

    def relay(target, peer):
        def forward(_chat, data):
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(target.send_signaling_data(peer, data)))
        return forward

    def watch(side):
        def changed(_chat, info):
            if info.state == ntg.ConnectionState.CONNECTED:
                loop.call_soon_threadsafe(connected[side].set)
        return changed

    def on_frames(_chat, _mode, device, frames):
        if device == ntg.StreamDevice.CAMERA and frames:
            received["frames"] += len(frames)
            received["size"] = (frames[-1].frame_data.width, frames[-1].frame_data.height)

    sender.on_signaling_data(relay(receiver, 1))
    receiver.on_signaling_data(relay(sender, 2))
    sender.on_connection_change(watch("sender"))
    receiver.on_connection_change(watch("receiver"))
    receiver.on_frames(on_frames)

    audio_cmd = ("ffmpeg -nostdin -loglevel quiet -f lavfi -i sine=frequency=440:sample_rate=48000 "
                 "-ac 2 -ar 48000 -f s16le pipe:1")
    fmt = getattr(ntg, "Format", None)
    pcm, i420 = (fmt.PCM, fmt.I420) if fmt else (None, None)
    microphone = describe(ntg, "AudioDescription", ntg.MediaSource.SHELL, 48000, 2, audio_cmd, False, format=pcm)
    speaker = describe(ntg, "AudioDescription", ntg.MediaSource.EXTERNAL, 48000, 2, "", False, format=pcm)
    camera = playback_camera = None
    video = SCENARIOS[scenario]["video"]
    if video:
        w, h, fps = video
        video_cmd = (f"ffmpeg -nostdin -loglevel quiet -f lavfi -i testsrc2=size={w}x{h}:rate={fps} "
                     f"-pix_fmt yuv420p -f rawvideo pipe:1")
        camera = describe(ntg, "VideoDescription", ntg.MediaSource.SHELL, w, h, fps, video_cmd, False,
                          format=i420, encoder="software", adaptive_fps=False)
        playback_camera = describe(ntg, "VideoDescription", ntg.MediaSource.EXTERNAL, w, h, fps, "", False,
                                   format=i420)

    await sender.create_p2p_call(2)
    await sender.set_stream_sources(2, ntg.StreamMode.CAPTURE, ntg.MediaDescription(
        microphone=microphone, speaker=None, camera=camera, screen=None))
    await receiver.create_p2p_call(1)
    await receiver.set_stream_sources(1, ntg.StreamMode.PLAYBACK, ntg.MediaDescription(
        microphone=None, speaker=speaker, camera=playback_camera, screen=None))
    key = os.urandom(256)
    await sender.skip_exchange(2, key, True)
    await receiver.skip_exchange(1, key, False)
    versions = ntg.NTgCalls.get_protocol().library_versions
    started = time.monotonic()
    await sender.connect_p2p(2, [], versions, True, None)
    await receiver.connect_p2p(1, [], versions, True, None)
    await asyncio.wait_for(asyncio.gather(connected["sender"].wait(), connected["receiver"].wait()), 30)
    connect_s = time.monotonic() - started

    await asyncio.sleep(warmup)
    threads0, (cpu0, switches0), frames0, t0 = thread_cpu(), process_usage(), received["frames"], time.monotonic()
    await asyncio.sleep(duration)
    threads1, (cpu1, switches1), frames1, t1 = thread_cpu(), process_usage(), received["frames"], time.monotonic()
    window = t1 - t0

    per_thread = {name: (threads1[name] - threads0.get(name, 0.0)) / window * 100 for name in threads1}
    groups = {}
    for key_name, _label, prefixes in GROUPS:
        names = [name for name in per_thread if name.startswith(prefixes)]
        groups[key_name] = sum(per_thread[name] for name in names)
    process_cpu = (cpu1 - cpu0) / window * 100
    groups["other"] = max(0.0, process_cpu - sum(groups.values()))

    await sender.stop(2)
    await receiver.stop(1)
    return {
        "scenario": scenario,
        "connect_s": round(connect_s, 3),
        "window_s": round(window, 3),
        "process_cpu": process_cpu,
        "context_switches_per_s": (switches1 - switches0) / window,
        "groups": groups,
        "threads": {k: round(v, 3) for k, v in sorted(per_thread.items(), key=lambda kv: -kv[1]) if v > 0.01},
        "received_fps": (frames1 - frames0) / window if video else None,
        "received_size": received["size"],
    }


def worker(args):
    spec = importlib.util.spec_from_file_location("ntgcalls", args.worker)
    ntg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ntg)
    result = asyncio.run(measure(ntg, args.scenario, args.warmup, args.duration))
    print("RESULT " + json.dumps(result), flush=True)


def run_one(path, scenario, args):
    cmd = [sys.executable, "-I", os.path.abspath(__file__), "--worker", path, "--scenario", scenario,
           "--warmup", str(args.warmup), "--duration", str(args.duration)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=args.warmup + args.duration + 120)
    for line in proc.stdout.splitlines():
        if line.startswith("RESULT "):
            return json.loads(line[len("RESULT "):])
    raise RuntimeError(f"worker failed ({proc.returncode}):\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def system_info():
    cpu = "unknown"
    try:
        with open("/proc/cpuinfo") as f:
            cpu = next(line.split(":", 1)[1].strip() for line in f if line.startswith("model name"))
    except (OSError, StopIteration):
        pass
    try:
        first = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.split("\n", 1)[0]
        ffmpeg = " ".join(first.split()[:3])
    except OSError:
        ffmpeg = "missing"
    return {"cpu": cpu, "cores": os.cpu_count(), "kernel": platform.release(),
            "python": platform.python_version(), "ffmpeg": ffmpeg}


def median(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def summarise(runs, builds, scenarios):
    summary = {}
    for scenario in scenarios:
        for name in builds:
            rows = [r for r in runs if r["scenario"] == scenario and r["build"] == name]
            groups = {key: median([r["groups"][key] for r in rows]) for key, _l, _p in GROUPS}
            groups["other"] = median([r["groups"]["other"] for r in rows])
            fps = median([r["received_fps"] for r in rows])
            sender = sum(groups[key] for key in SENDER)
            summary[(scenario, name)] = {
                "groups": groups,
                "sender": sender,
                "process": median([r["process_cpu"] for r in rows]),
                "switches": median([r["context_switches_per_s"] for r in rows]),
                "fps": fps,
                "size": rows[-1]["received_size"] if rows else None,
                "encoder_ms_per_frame": groups["video_encoder"] * 10 / fps if fps else None,
                "runs": len(rows),
            }
    return summary


def pct(value):
    return "–" if value is None else f"{value:.1f}%"


def change(before, after):
    if not before or after is None:
        return "–"
    return f"{(after - before) / before * 100:+.0f}%"


def markdown(summary, builds, scenarios, info, args, run_url):
    base, new = builds[0], builds[1]
    lines = []
    if run_url:
        lines.append(f"Measured by [this GitHub Actions run]({run_url}).")
        lines.append("")
    lines.append(f"Runner: {info['cpu']}, {info['cores']} vCPUs, Linux {info['kernel']}, "
                 f"Python {info['python']}, {info['ffmpeg']}. Each figure is the median of "
                 f"{args.rounds} runs of {args.duration:g} s after a {args.warmup:g} s warm-up; "
                 f"CPU is in percent of one core.")
    lines.append("")
    lines.append(f"| Scenario | {base} sender CPU | {new} sender CPU | Change | {base} whole process | "
                 f"{new} whole process | Change |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for scenario in scenarios:
        a, b = summary[(scenario, base)], summary[(scenario, new)]
        lines.append(f"| {SCENARIOS[scenario]['label']} | {pct(a['sender'])} | {pct(b['sender'])} | "
                     f"{change(a['sender'], b['sender'])} | {pct(a['process'])} | {pct(b['process'])} | "
                     f"{change(a['process'], b['process'])} |")
    lines.append("")
    lines.append("Sender CPU is the encoder, frame reader and log sink threads, the work a bot pays for each "
                 "stream. The whole process also includes the network thread and the test receiver decoding "
                 "the stream, which are the same code in both builds.")
    lines.append("")
    for scenario in scenarios:
        a, b = summary[(scenario, base)], summary[(scenario, new)]
        lines.append(f"<details><summary>{SCENARIOS[scenario]['label']}: per-thread breakdown</summary>")
        lines.append("")
        lines.append(f"| Thread group | {base} | {new} | Change |")
        lines.append("|---|---:|---:|---:|")
        for key, label, _p in GROUPS + [("other", "Other", ())]:
            lines.append(f"| {label} | {pct(a['groups'][key])} | {pct(b['groups'][key])} | "
                         f"{change(a['groups'][key], b['groups'][key])} |")
        lines.append(f"| Context switches per second | {a['switches']:.0f} | {b['switches']:.0f} | "
                     f"{change(a['switches'], b['switches'])} |")
        if a["fps"] is not None:
            size_a = "x".join(map(str, a["size"])) if a["size"] else "?"
            size_b = "x".join(map(str, b["size"])) if b["size"] else "?"
            lines.append(f"| Video received | {size_a} @ {a['fps']:.1f} fps | {size_b} @ {b['fps']:.1f} fps | |")
            lines.append(f"| Encoder time per delivered frame | {a['encoder_ms_per_frame']:.2f} ms | "
                         f"{b['encoder_ms_per_frame']:.2f} ms | "
                         f"{change(a['encoder_ms_per_frame'], b['encoder_ms_per_frame'])} |")
        lines.append("")
        lines.append("</details>")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build", action="append", default=[], metavar="NAME=PATH",
                        help="name and path of an ntgcalls extension module; give exactly two, baseline first")
    parser.add_argument("--scenario", action="append", choices=sorted(SCENARIOS))
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--warmup", type=float, default=10)
    parser.add_argument("--duration", type=float, default=30)
    parser.add_argument("--json")
    parser.add_argument("--markdown")
    parser.add_argument("--run-url", default=os.environ.get("BENCHMARK_RUN_URL", ""))
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker:
        args.scenario = args.scenario[0]
        worker(args)
        return

    builds = dict(item.split("=", 1) for item in args.build)
    if len(builds) != 2:
        parser.error("give exactly two --build NAME=PATH values, baseline first")
    names = list(builds)
    scenarios = args.scenario or list(SCENARIOS)
    runs = []
    for round_index in range(args.rounds):
        for scenario in scenarios:
            order = names if round_index % 2 == 0 else names[::-1]
            for name in order:
                result = run_one(builds[name], scenario, args)
                result["build"] = name
                result["round"] = round_index + 1
                runs.append(result)
                print(f"round {round_index + 1} {scenario:<6} {name:<10} sender "
                      f"{sum(result['groups'][k] for k in SENDER):6.1f}%  process {result['process_cpu']:6.1f}%  "
                      f"fps {result['received_fps'] if result['received_fps'] is not None else '-'}", flush=True)

    info = system_info()
    summary = summarise(runs, names, scenarios)
    report = markdown(summary, names, scenarios, info, args, args.run_url)
    print(report)
    if args.markdown:
        with open(args.markdown, "w") as f:
            f.write(report)
    if args.json:
        with open(args.json, "w") as f:
            json.dump({
                "system": info,
                "builds": {name: {"path": path, "sha256": sha256(path)} for name, path in builds.items()},
                "settings": {"rounds": args.rounds, "warmup": args.warmup, "duration": args.duration},
                "summary": {f"{s}/{b}": v for (s, b), v in summary.items()},
                "runs": runs,
            }, f, indent=2)


if __name__ == "__main__":
    main()
