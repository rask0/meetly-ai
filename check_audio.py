"""
Meetly AI - Audio Diagnostic Tool
Run this while in a Teams meeting to check if audio is reaching Meetly.

Usage:  python check_audio.py
"""

import sys
import time
import numpy as np

try:
    import sounddevice as sd
except ImportError:
    print("ERROR: sounddevice not installed. Run: pip install sounddevice")
    sys.exit(1)


def list_devices():
    print("\n=== All Input Audio Devices ===")
    devices = sd.query_devices()
    for i, d in enumerate(devices):
        if d["max_input_channels"] > 0:
            marker = ""
            if "cable" in d["name"].lower() or "vb-audio" in d["name"].lower():
                marker = "  <-- VB-Audio Virtual Cable"
            elif "mix" in d["name"].lower() or "loopback" in d["name"].lower():
                marker = "  <-- possible loopback device"
            print(f"  [{i:2d}] {d['name']}{marker}")
    print()


def measure_rms(device_idx, duration=2.0, sample_rate=16000):
    """Record a short snippet and return RMS level."""
    try:
        recording = sd.rec(
            int(duration * sample_rate),
            samplerate=sample_rate,
            channels=1,
            device=device_idx,
            dtype="float32",
        )
        sd.wait()
        rms = float(np.sqrt(np.mean(recording ** 2)))
        peak = float(np.max(np.abs(recording)))
        return rms, peak
    except Exception as e:
        return None, str(e)


def monitor_device(device_idx, device_name, sample_rate=16000):
    """Continuously monitor a device and show live RMS levels."""
    print(f"\n=== Monitoring: {device_name} (index {device_idx}) ===")
    print("Make sure Teams is playing audio now (speak or play something).")
    print("Press Ctrl+C to stop.\n")
    print(f"{'Time':>6}  {'RMS':>10}  {'Peak':>10}  Level")
    print("-" * 50)

    start = time.time()
    try:
        while True:
            rms, peak = measure_rms(device_idx, duration=1.0, sample_rate=sample_rate)
            elapsed = time.time() - start

            if rms is None:
                print(f"{elapsed:6.1f}s  ERROR: {peak}")
                break

            # Visual bar
            bar_len = int(rms * 500)
            bar = "█" * min(bar_len, 40)
            status = "SILENT" if rms < 0.001 else ("quiet" if rms < 0.01 else "AUDIO ✓")

            print(f"{elapsed:6.1f}s  {rms:10.5f}  {peak:10.5f}  {bar:<40} {status}")

    except KeyboardInterrupt:
        print("\nMonitoring stopped.")


def main():
    print("=" * 60)
    print("  Meetly AI - Audio Diagnostic")
    print("=" * 60)

    list_devices()

    devices = sd.query_devices()
    input_devices = [(i, d) for i, d in enumerate(devices) if d["max_input_channels"] > 0]

    # Auto-find VB-Audio Cable
    cable_idx = None
    cable_name = None
    for i, d in input_devices:
        if "cable output" in d["name"].lower() or "vb-audio" in d["name"].lower():
            cable_idx = i
            cable_name = d["name"]
            break

    # Quick RMS scan of all input devices
    print("=== Quick scan of all input devices (2s each) ===")
    print("(Make sure Teams audio is playing during this scan)\n")
    active_devices = []
    for i, d in input_devices:
        rms, peak = measure_rms(i, duration=2.0)
        if rms is not None:
            status = "ACTIVE ✓" if rms > 0.001 else "silent"
            print(f"  [{i:2d}] {d['name'][:45]:<45}  RMS={rms:.5f}  {status}")
            if rms > 0.001:
                active_devices.append((i, d["name"], rms))
        else:
            print(f"  [{i:2d}] {d['name'][:45]:<45}  ERROR: {peak}")

    print()

    if not active_devices:
        print("⚠  NO ACTIVE AUDIO FOUND on any device.")
        print()
        print("Possible causes:")
        print("  1. Teams is not playing audio right now — join a meeting and speak")
        print("  2. VB-Audio Cable is not installed — download from https://vb-audio.com/Cable/")
        print("  3. Teams Speaker is not set to 'CABLE Input'")
        print("     Teams -> Settings -> Devices -> Speaker -> CABLE Input (VB-Audio Virtual Cable)")
        print()
    else:
        print(f"✓ Active audio found on {len(active_devices)} device(s):")
        for idx, name, rms in active_devices:
            print(f"   [{idx}] {name}  (RMS={rms:.5f})")

        if cable_idx is not None:
            cable_active = any(i == cable_idx for i, _, _ in active_devices)
            if cable_active:
                print(f"\n✓ VB-Audio Cable ({cable_name}) has audio — Meetly AI should work!")
            else:
                print(f"\n⚠  VB-Audio Cable ({cable_name}) is SILENT.")
                print("   Teams audio is reaching a different device.")
                print("   Fix: Teams -> Settings -> Devices -> Speaker ->")
                print(f"        set to '{cable_name}' or 'CABLE Input (VB-Audio Virtual Cable)'")
                # Suggest the active device instead
                if active_devices:
                    best = active_devices[0]
                    print(f"\n   Alternatively, update config.json to use the active device:")
                    print(f'   "audio_device": "{best[1]}"')
        else:
            print("\n⚠  VB-Audio Virtual Cable not found.")
            print("   Download and install from: https://vb-audio.com/Cable/")
            if active_devices:
                best = active_devices[0]
                print(f"\n   For now, you could use this active device in config.json:")
                print(f'   "audio_device": "{best[1]}"')

    # Offer live monitoring
    print()
    if cable_idx is not None:
        choice = input(f"Monitor VB-Audio Cable live? (Y/n): ").strip().lower()
        if choice != "n":
            monitor_device(cable_idx, cable_name)
    elif active_devices:
        best_idx, best_name, _ = active_devices[0]
        choice = input(f"Monitor '{best_name}' live? (Y/n): ").strip().lower()
        if choice != "n":
            monitor_device(best_idx, best_name)


if __name__ == "__main__":
    main()