# ntgcalls: Shraddha build

This fork is upstream [ntgcalls](https://github.com/pytgcalls/ntgcalls) `master` with CPU fixes for bots that stream music and video into Telegram voice chats. The Python API is unchanged. `master` is the fork's only branch: upstream's `master` plus three commits, rebased when upstream moves.

py-tgcalls 3.x needs `ntgcalls<4`. For it, use the `v3.0.7-shraddha.*` [releases](https://github.com/Surendra9123/ntgcalls/releases), which carry the same fixes on top of 3.0.7.

## What changed

1. **SIMD H.264 encoder.** OpenH264's meson build defines `X86_ASM` only for C sources. The encoder is C++, so its SSE2/AVX2 routines are assembled and then dropped at link time ([cisco/openh264#4088](https://github.com/cisco/openh264/pull/4088)), and the official wheels encode video with the plain C code. This build compiles OpenH264 with `X86_ASM` for C++ as well, and CI fails if the SIMD routines are not linked.
2. **Quiet WebRTC log sink.** Upstream sets WebRTC's logging to verbose and hands every line to Python on the `LogSink` thread, only for Python's default WARNING level to drop it. This build starts at warning level. Set `NTGCALLS_LOG_LEVEL` to `verbose`, `info`, `error` or `none` before importing ntgcalls to change that.
3. **1 MiB ffmpeg pipe.** The shell stream enlarges the pipe from ffmpeg from 64 KiB to 1 MiB. For a 480p30 stream that cuts reads from about 400 to 70 a second.
4. **Fewer frame copies.** Read buffers are no longer zero-filled before being overwritten, large raw frames are read straight into their own buffer instead of being copied out of a batch, and each raw video frame is copied once into WebRTC's I420 buffer instead of twice.
5. **Opus passthrough mute fix.** Upstream keeps queueing Opus packets while a passthrough stream is muted and plays them after unmute, so the stream falls behind by however long it was muted. This build drops packets older than 300 ms and caps the queue at 100 packets.

Item 1 is proposed upstream in [pytgcalls/openh264#8](https://github.com/pytgcalls/openh264/pull/8), items 3 and 4 in [pytgcalls/ntgcalls#113](https://github.com/pytgcalls/ntgcalls/pull/113), and item 5 in [pytgcalls/ntgcalls#114](https://github.com/pytgcalls/ntgcalls/pull/114).

## CPU comparison

Baseline: stock upstream, built in the same workflow from the upstream commit this branch is based on, with upstream's own OpenH264. The numbers below are written by CI on every push to `master`.

<!-- shraddha-benchmark:start -->
Wheel measured: [v4.0.0rc1-shraddha.8](https://github.com/Surendra9123/ntgcalls/releases/tag/v4.0.0rc1-shraddha.8), built from d85cd80.

Measured by [this GitHub Actions run](https://github.com/Surendra9123/ntgcalls/actions/runs/49500191499).

Runner: Intel(R) Xeon(R) 6975P-C, 4 vCPUs, Linux 7.0.0-1018-aws, Python 3.14.10, ffmpeg version 8.0.1-3ubuntu2. Each figure is the median of 3 runs of 30 s after a 10 s warm-up; CPU is in percent of one core.

| Scenario | upstream e06650b sender CPU | shraddha sender CPU | Change | upstream e06650b whole process | shraddha whole process | Change |
|---|---:|---:|---:|---:|---:|---:|
| Audio only (48 kHz stereo) | 1.2% | 1.0% | -17% | 1.6% | 1.5% | -7% |
| Audio + 854x480 @ 30 fps | 11.4% | 5.8% | -49% | 15.2% | 9.6% | -37% |
| Audio + 1280x720 @ 30 fps | 19.9% | 9.2% | -54% | 25.7% | 14.6% | -43% |

Sender CPU is the encoder, frame reader and log sink threads, the work a bot pays for each stream. The whole process also includes the network thread and the test receiver decoding the stream, which are the same code in both builds.

<details><summary>Audio only (48 kHz stereo): per-thread breakdown</summary>

| Thread group | upstream e06650b | shraddha | Change |
|---|---:|---:|---:|
| Video encoder | 0.0% | 0.0% | – |
| Audio encoder | 0.6% | 0.7% | +5% |
| Frame reader | 0.3% | 0.3% | -0% |
| Log sink | 0.2% | 0.0% | -100% |
| Network | 0.5% | 0.5% | +7% |
| Test receiver (decode) | 0.0% | 0.0% | – |
| Other | 0.0% | 0.0% | -57% |
| Context switches per second | 394 | 362 | -8% |

</details>

<details><summary>Audio + 854x480 @ 30 fps: per-thread breakdown</summary>

| Thread group | upstream e06650b | shraddha | Change |
|---|---:|---:|---:|
| Video encoder | 8.5% | 4.1% | -52% |
| Audio encoder | 0.7% | 0.7% | +0% |
| Frame reader | 1.6% | 1.0% | -37% |
| Log sink | 0.6% | 0.0% | -100% |
| Network | 1.3% | 1.4% | +11% |
| Test receiver (decode) | 2.6% | 2.5% | -1% |
| Other | 0.0% | 0.0% | -60% |
| Context switches per second | 851 | 694 | -18% |
| Video received | 854x480 @ 29.6 fps | 854x480 @ 29.6 fps | |
| Encoder time per delivered frame | 2.87 ms | 1.37 ms | -52% |

</details>

<details><summary>Audio + 1280x720 @ 30 fps: per-thread breakdown</summary>

| Thread group | upstream e06650b | shraddha | Change |
|---|---:|---:|---:|
| Video encoder | 15.3% | 6.6% | -57% |
| Audio encoder | 0.7% | 0.7% | -0% |
| Frame reader | 3.4% | 1.9% | -43% |
| Log sink | 0.6% | 0.0% | -100% |
| Network | 1.4% | 1.2% | -14% |
| Test receiver (decode) | 4.3% | 4.1% | -5% |
| Other | 0.0% | 0.1% | +893% |
| Context switches per second | 868 | 721 | -17% |
| Video received | 1280x720 @ 30.0 fps | 1280x720 @ 30.0 fps | |
| Encoder time per delivered frame | 5.09 ms | 2.20 ms | -57% |

</details>

Install this wheel:

```bash
pip install --force-reinstall --no-deps https://github.com/Surendra9123/ntgcalls/releases/download/v4.0.0rc1-shraddha.8/ntgcalls-4.0.0rc1-cp314-cp314-manylinux_2_28_x86_64.whl
```
<!-- shraddha-benchmark:end -->

### How it is measured

[`benchmarks/cpu_compare.py`](benchmarks/cpu_compare.py) sets up a loopback P2P call between two `NTgCalls` instances in one process, so no Telegram account is needed. The sender streams ffmpeg test sources the way a music bot does: 48 kHz stereo s16le, and raw yuv420p video piped without `-re`, encoded in software at a fixed frame rate. The receiver decodes the stream, which shows that both builds delivered the same resolution and frame rate. Each measurement runs in a fresh process; after a warm-up, the CPU time of every thread is sampled. Builds alternate between rounds, and the median of the rounds is reported.

The benchmark runs as a job in [this workflow](.github/workflows/shraddha-wheel.yml), on a standard GitHub-hosted runner. Each run's report is in its job summary, and its JSON is attached as an artifact. Both wheels of a run are attached to it as artifacts too. To run it yourself:

```bash
python -m zipfile -e path/to/upstream.whl upstream/x
python -m zipfile -e path/to/shraddha.whl shraddha/x
python benchmarks/cpu_compare.py --build upstream=$(ls upstream/x/ntgcalls*.so) --build shraddha=$(ls shraddha/x/ntgcalls*.so)
```

## Running as root

WebRTC asks for realtime `SCHED_FIFO` priority for its threads. This only works with `CAP_SYS_NICE`, which a root process outside a container has. With it, every encoder and reader thread runs as realtime, and the kernel spends time moving them between CPUs (`pull_rt_task` and `push_rt_task` contending on run-queue locks). WebRTC ignores a refused priority request, so dropping the capability is safe; the benchmark runner and most containers already run without it. If your bot runs as root, start it with:

```bash
capsh --drop=cap_sys_nice -- -c 'python3 -m yourbot'
```

or set `CapabilityBoundingSet=~CAP_SYS_NICE` in its systemd unit.

## Install

Wheels are built for CPython 3.14 on Linux x86_64 (manylinux_2_28). Every push to `master` publishes one as a [prerelease](https://github.com/Surendra9123/ntgcalls/releases), and the results above end with the install command for the exact wheel they measured. The upstream README follows.

---

<img src="https://raw.githubusercontent.com/pytgcalls/ntgcalls/master/.github/images/banner.png" alt="pytgcalls logo" />
<p align="center">
    <b>A Native Implementation of Telegram Calls in a seamless way.</b>
    <br>
    <a href="https://github.com/pytgcalls/ntgcalls/tree/master/examples">
        Examples
    </a>
    •
    <a href="https://pytgcalls.github.io/">
        Documentation
    </a>
    •
    <a href="https://pypi.org/project/ntgcalls/">
        PyPi
    </a>
    •
    <a href="https://www.npmjs.com/package/ntgcalls">
        npm
    </a>
    •
    <a href="https://crates.io/crates/ntgcalls">
        crates.io
    </a>
    •
    <a href="https://central.sonatype.com/artifact/io.github.pytgcalls/ntgcalls">
        Maven Central
    </a>
    •
    <a href="https://github.com/pytgcalls/ntgcalls/releases">
        Releases
    </a>
    •
    <a href="https://t.me/pytgcallsnews">
        Channel
    </a>
    •
    <a href="https://t.me/pytgcallschat">
        Chat
    </a>
</p>

# NTgCalls [![Release](https://img.shields.io/github/v/release/pytgcalls/ntgcalls?include_prereleases&logo=github&logoColor=%23959DA5&label=release&labelColor=%23282f37)](https://github.com/pytgcalls/ntgcalls/releases) [![PyPI - Downloads](https://img.shields.io/pepy/dt/ntgcalls?logo=python&logoColor=%23959DA5&label=pypi&labelColor=%23282f37&color=%2328A745)](https://pepy.tech/project/ntgcalls) [![npm - Downloads](https://img.shields.io/npm/dm/ntgcalls?logo=npm&logoColor=%23959DA5&label=npm&labelColor=%23282f37&color=%2328A745)](https://www.npmjs.com/package/ntgcalls) [![Crates.io - Downloads](https://img.shields.io/crates/d/ntgcalls?logo=rust&logoColor=%23959DA5&label=crates.io&labelColor=%23282f37&color=%2328A745)](https://crates.io/crates/ntgcalls) [![OpenSSF Scorecard](https://img.shields.io/ossf-scorecard/github.com/pytgcalls/ntgcalls?logo=openssf&logoColor=%23959DA5&label=scorecard&labelColor=%23282f37)](https://scorecard.dev/viewer/?uri=github.com/pytgcalls/ntgcalls) [![OpenSSF Best Practices](https://img.shields.io/cii/level/18168?logo=openssf&logoColor=%23959DA5&label=best%20practices&labelColor=%23282f37)](https://www.bestpractices.dev/projects/18168)

NTgCalls is a lightweight open-source library for media streaming in Telegram calls. Built from scratch in C++ with WebRTC & Boost, it prioritizes accessibility to developers and resource efficiency.

|                                                                                     Powerful                                                                                      |                                                                                            Simple                                                                                            |                                                                                                   Light                                                                                                    |
|:---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------:|:--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------:|:----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------:|
| <img src="https://raw.githubusercontent.com/pytgcalls/ntgcalls/master/.github/images/fast.gif" width=150 alt="Fast Logo"/><br>Built from scratch in C++ using Boost and libwebrtc | <img src="https://raw.githubusercontent.com/pytgcalls/ntgcalls/master/.github/images/simple.gif" width=150 alt="Simple Logo"/><br>Simple Python, Node.js, Rust, GO, C Bindings and Java for Android SDK<br> | <img src="https://raw.githubusercontent.com/pytgcalls/ntgcalls/master/.github/images/light.gif" width=150 alt="Light logo"/><br>We removed anything that could burden the library, keeping every binding a thin layer over the same native core |

## Build Status
| Architecture |                                                                   Windows                                                                   |                                                                Linux                                                                |                                                                  MacOS                                                                  |
|:------------:|:-------------------------------------------------------------------------------------------------------------------------------------------:|:-----------------------------------------------------------------------------------------------------------------------------------:|:---------------------------------------------------------------------------------------------------------------------------------------:|
|    x86_64    |   ![BUILD](https://img.shields.io/badge/build-passing-dark_green?logo=windows11&logoColor=%23959DA5&labelColor=%23282f37&color=%2328A745)   | ![BUILD](https://img.shields.io/badge/build-passing-dark_green?logo=linux&logoColor=%23959DA5&labelColor=%23282f37&color=%2328A745) | ![BUILD](https://img.shields.io/badge/build-unsupported-dark_green?logo=apple&logoColor=%23959DA5&labelColor=%23282f37&color=%23959DA5) |
|    ARM64     | ![BUILD](https://img.shields.io/badge/build-unsupported-dark_green?logo=windows11&logoColor=%23959DA5&labelColor=%23282f37&color=%23959DA5) | ![BUILD](https://img.shields.io/badge/build-passing-dark_green?logo=linux&logoColor=%23959DA5&labelColor=%23282f37&color=%2328A745) |   ![BUILD](https://img.shields.io/badge/build-passing-dark_green?logo=apple&logoColor=%23959DA5&labelColor=%23282f37&color=%2328A745)   |

## Features
- Pre-built binaries for macOS (arm64-v8a), Linux (x86_64, arm64-v8a, glibc and musl), Windows (x86_64), and Android (x86, 86_64, arm64-v8a, armv7)
- Call flexibility: Group and private call support
- Media controls: pause/resume and mute/unmute
- Codec compatibility: H.264, HEVC (H.265), VP8, VP9, AV1, AAC, MP3, Opus
- Content sharing: Screen streaming, Microphone and Camera streaming
- Pre-built wheels for Python, npm packages for Node.js, crates for Rust & AAR SDK library for Android

## Benchmarks
CPU and memory used while streaming 60 seconds of the same 48 kHz stereo audio into group calls, compared with the official [tgcalls](https://github.com/TelegramMessenger/tgcalls) engine driven through its Python binding. Each value is the median of three runs; CPU is a share of one core.

| Calls | Source | NTgCalls | Official tgcalls | NTgCalls uses |
|:-----:|:-------|:--------:|:----------------:|:-------------:|
| 1     | PCM    | 1.1%     | 1.4%             | 21% less CPU  |
| 5     | PCM    | 3.6%     | 5.4%             | 33% less CPU  |
| 1     | Opus   | 0.7%     | 2.0%             | 65% less CPU  |
| 5     | Opus   | 2.5%     | 8.4%             | 70% less CPU  |

- **Opus sources** (WebM, Ogg, most YouTube streams) are sent by NTgCalls without re-encoding, at their original bitrate: 148 kbps in this test, against the 32 kbps sent by the official engine. The official engine only accepts PCM, so its Opus rows add the 0.6% of CPU that FFmpeg spends decoding each stream in real time.
- **Memory** added by the calls: about 13 MiB for one call and 15 MiB for five with NTgCalls, against 10 MiB and 19 MiB with the official engine.
- Measured on an AMD Ryzen 7 7700X, Linux, NTgCalls 4.0 with Py-TgCalls 4.0 on Python 3.15. The scripts and the steps to repeat the test are in [benchmarks](benchmarks/README.md).

## Installing
Prebuilt packages are published for every supported language, so most users never need to compile anything.

| Language          | Package                                                                                              | Install                          |
|:------------------|:-----------------------------------------------------------------------------------------------------|:---------------------------------|
| Python            | [ntgcalls](https://pypi.org/project/ntgcalls/)                                                        | `pip install ntgcalls`           |
| Node.js           | [ntgcalls](https://www.npmjs.com/package/ntgcalls)                                                    | `npm install ntgcalls`           |
| Rust              | [ntgcalls](https://crates.io/crates/ntgcalls)                                                         | `cargo add ntgcalls`             |
| Java (Android)    | [io.github.pytgcalls:ntgcalls](https://central.sonatype.com/artifact/io.github.pytgcalls/ntgcalls)    | Gradle dependency                |
| C, C++ and Go     | [Release archives](https://github.com/pytgcalls/ntgcalls/releases)                                    | Download the shared or static zip |

## Building from source
Prerequisites are listed in the
[Build Guide](https://pytgcalls.github.io/NTgCalls/Build%20Guide#Installing=Prerequisites).
All commands are run from the root of the repository.

| Target       | Command                                    | Output                                     |
|:-------------|:-------------------------------------------|:-------------------------------------------|
| Python       | `python3 setup.py install`                 | Installed in the current environment       |
| Node.js      | `python3 setup.py build_lib --target=node` | `targets/node/build/Release/ntgcalls.node` |
| C and C++    | `python3 setup.py build_lib`               | `shared-output` and `static-output`        |

The C target builds both the shared and the static library in a single run. Each output directory also
contains an `include` folder with the headers to add to your project.

The Rust bindings do not build the native library: the `ntgcalls-sys` build script downloads the matching
static libraries from the GitHub release for your platform. Set `NTGCALLS_RELEASE_BASE` to build against a
local release instead.

<details>
<summary><b>Using the library from Go</b></summary>

> [!WARNING]
> Static linking for Windows is not supported yet since our library is built with MSVC and Go uses MinGW for static linking.
> More info can be found [here](https://github.com/golang/go/issues/63903)

Go consumes the C bindings through an example project in `./examples/go/`:
1. Download the **shared** or **static** release from the [Releases](https://github.com/pytgcalls/ntgcalls/releases) page
2. Copy `ntgcalls.h` into `./examples/go/ntgcalls/`
3. Copy the remaining files into `./examples/go/`
    * `ntgcalls.dll` or `ntgcalls.lib` on Windows amd64
    * `libntgcalls.so` or `libntgcalls.a` on Linux amd64
    * `libntgcalls.dylib` or `libntgcalls.a` on macOS
4. Run `go build` or `go run .` with `CGO_ENABLED=1`
    * `$env:CGO_ENABLED=1; go run .` on Windows PowerShell
    * `CGO_ENABLED=1 go run .` on UNIX

</details>

## Key Contributors
* <b><a href="https://github.com/Laky-64">@Laky-64</a> (DevOps Engineer, Software Architect, Porting Engineer):</b>
    * Played a crucial role in developing NTgCalls.
    * Created the Python Bindings that made the library accessible to Python developers.
    * Developed the C Bindings, enabling the library's use in various environments.
* <b><a href="https://github.com/dadadani">@dadadani</a> (Senior C++ Developer, Performance engineer):</b>
    * Contributed to setting up CMakeLists and integrating with pybind11,
      greatly simplifying the library's usage for C++ developers.
* <b><a href="https://github.com/kuogi">@kuogi</a> (Senior UI/UX designer, Documenter):</b>
    * As a Senior UI/UX Designer, Kuogi has significantly improved the user interface of our documentation,
      making it more visually appealing and user-friendly.
    * It Has also played a key role in writing and structuring our documentation, ensuring that it is clear,
      informative, and accessible to all users.
* <b><a href="https://github.com/vrumger">@vrumger</a> (Mid-level NodeJS Developer):</b>
    * Avrumy has made important fixes and enhancements to the WebRTC component of the library,
      improving its stability and performance.
* <b><a href="https://github.com/ankit-chaubey">@ankit-chaubey</a> (Rust Developer):</b>
    * Authored the first Rust bindings for NTgCalls and generously transferred the
      <a href="https://crates.io/crates/ntgcalls">ntgcalls</a> crate to the official project.

## Junior Developers
* <b><a href="https://github.com/TuriOG">@TuriOG</a> (Junior Python Developer):</b>
    * Currently working on integrating NTgCalls into <a href="//github.com/pytgcalls/pytgcalls">Py-TgCalls</a>, an important step
      in expanding the functionality and usability of the library.
* <b><a href="https://github.com/doggyhaha">@doggyhaha</a> (Junior DevOps, Tester):</b>
    * Performs testing of NTgCalls on Linux to ensure its reliability and compatibility.
    * Specializes in creating and maintaining GitHub Actions, focusing on automation tasks.
* <b><a href="https://github.com/tappo03">@tappo03</a> (Junior Go Developer, Tester):</b>
    * Performs testing of NTgCalls on Windows to ensure its reliability and compatibility.
    * It Is in the process of integrating NTgCalls into a Go wrapper, further enhancing the library's
      versatility and accessibility.

## Special Thanks
* <b><a href="https://github.com/shiguredo">@shiguredo</a>:</b>
  We extend our special thanks to 時雨堂 (shiguredo) for their invaluable assistance in integrating the WebRTC component. Their contributions,
  using the Sora C++ SDK, have been instrumental in enhancing the functionality of our library.

* <b><a href="https://github.com/evgeny-nadymov">@evgeny-nadymov</a>:</b>
  A heartfelt thank you to Evgeny Nadymov for graciously allowing us to use their code from telegram-react.
  His contribution has been pivotal to the success of this project.

* <b><a href="https://github.com/morethanwords">@morethanwords</a>:</b>
  We extend our special thanks to morethanwords for their invaluable help in integrating the connection to WebRTC with Telegram Web K.
  Their assistance has been instrumental in enhancing the functionality of our library.

* <b><a href="https://github.com/MarshalX">@MarshalX</a>:</b> for their generous assistance in answering questions and providing insights regarding WebRTC.
  The first version of the wrtc module (August 2023) was based on <a href="https://github.com/MarshalX/python-webrtc">python-webrtc</a>
  (BSD-3-Clause, © 2022 Il'ya (Marshal)), itself based on <a href="https://github.com/node-webrtc/node-webrtc">node-webrtc</a>
  (BSD, © 2019 The node-webrtc project authors). wrtc has since been completely rewritten.

* <b><a href="https://github.com/LyzCoote">@LyzCoote</a>:</b> for providing an ARM64 Server and allowing us to build an image with clang-18 preinstalled on manylinux2014 arm64.

_We would like to extend a special thanks to <b><a href='https://github.com/null-nick'>@null-nick</a></b>
and <b><a href='https://github.com/branchscope'>@branchscope</a></b> for their valuable contributions to the testing phase of the library and to
<b><a href='https://github.com/SadLuffy'>@SadLuffy</a></b> for his assistance as a copywriter.
Their dedication to testing and optimizing the library has been instrumental in its success._

_Additionally, we extend our gratitude to all contributors for their exceptional work in making this project a reality._
