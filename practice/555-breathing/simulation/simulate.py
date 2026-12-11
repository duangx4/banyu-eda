"""Simulate the two revisions at three cell voltages and record measured waveforms."""
import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from string import Template

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from ti_model import MODEL_HASH, MODEL_URL, load_model, ngspice_model

HERE = Path(__file__).resolve().parent
REVISIONS = [("v1", 1.5, 2.0), ("v2", 3.0, 4.0)]
VOLTAGES = [3.0, 3.7, 4.2]

def schematic_fixture(version):
    path = HERE.parent / "design" / version / "netlist.xml"
    data = path.read_bytes()
    doc = ET.fromstring(data)
    values = {item.get("ref"): item.findtext("value") for item in doc.findall("./components/comp")}
    nets = {(pin.get("ref"), pin.get("pin")): net.get("name") for net in doc.findall("./nets/net")
            for pin in net.findall("node")}
    expected = {
        "U2": ("GND", "TIM", "CLK", "VLED", "CTRL", "TIM", "unconnected-(U2-DISCH-Pad7)", "VLED"),
        "U3": ("LED_A", "GND", "ENV", "SENSE", "VLED"), "D1": ("SENSE", "LED_A"),
        "SW1": ("CHG_BAT", "BAT", "VLED"), "J2": ("BAT", "GND"),
        "R4": ("CLK", "TIM"), "R5": ("CLK", "ENV"), "R6": ("ENV", "GND"), "R7": ("SENSE", "GND"),
        "C3": ("TIM", "GND"), "C4": ("CTRL", "GND"), "C5": ("VLED", "GND"),
        "C6": ("ENV", "GND"), "C7": ("VLED", "GND"),
    }
    for ref, targets in expected.items():
        for pin, target in enumerate(targets, start=1):
            if nets[(ref, str(pin))] != target:
                raise ValueError(f"{version} netlist mismatch: {ref}.{pin} expected {target}")
    passives = {ref: values[ref] for ref in expected if ref.startswith(("C", "R"))}
    # SPICE uses 'M' for milli. The schematic's uppercase M denotes megaohms.
    if not passives["R4"].endswith("M") or float(passives["R7"]) != 150:
        raise ValueError("Check the fitted timing and current-sense resistors")
    passives["R4"] = passives["R4"][:-1] + "meg"
    return passives, hashlib.sha256(data).hexdigest()


def crossings(t, signal, level, rising):
    mask = ((signal[:-1] < level) & (signal[1:] >= level) if rising else
            (signal[:-1] > level) & (signal[1:] <= level))
    idx = np.where(mask)[0]
    return t[idx] + (t[idx + 1] - t[idx]) * (
        (level - signal[idx]) / (signal[idx + 1] - signal[idx]))


def measure(trace, vbat, nominal):
    t, timing, clk, env, sense, led_anode = trace.T
    current = 1000 * sense / 150
    if t[-1] < 17.99 or not np.isfinite(trace).all():
        raise ValueError("SPICE did not finish the full 18 s transient")
    rise = crossings(t, clk, vbat / 2, True)
    rise = rise[rise >= 4.0]
    if len(rise) < 3:
        raise ValueError(f"Not enough steady-state clock cycles at {vbat} V")
    period = float(np.median(np.diff(rise)))
    cycle = (t >= rise[-2]) & (t <= rise[-1])
    t1, i1 = t[cycle], current[cycle]
    low, high = float(i1.min()), float(i1.max())
    delta = high - low
    lo, hi = low + delta * 0.1, low + delta * 0.9
    ramp_rise = float(crossings(t1, i1, hi, True)[0] - crossings(t1, i1, lo, True)[0])
    ramp_fall = float(crossings(t1, i1, lo, False)[0] - crossings(t1, i1, hi, False)[0])
    peak = int(np.argmax(i1))
    mono_tol_ma = 0.002  # Ignore sub-2 µA numerical ripple at the switching instants.
    monotone = bool(np.all(np.diff(i1[:peak + 1]) >= -mono_tol_ma)
                    and np.all(np.diff(i1[peak:]) <= mono_tol_ma))
    tracking = float(np.max(np.abs(env[cycle] - sense[cycle])) * 1000)
    ok = (abs(period / nominal - 1) <= 0.10 and high >= 2 and low <= 0.15 * high
          and ramp_rise >= 0.3 and ramp_fall >= 0.3 and tracking <= 5 and monotone)
    return {
        "vbat_V": vbat, "period_s": round(period, 5),
        "measured_clock_cycles": int(len(rise) - 1),
        "led_min_mA": round(low, 4), "led_max_mA": round(high, 4),
        "led_rise_10_90_s": round(ramp_rise, 4), "led_fall_90_10_s": round(ramp_fall, 4),
        "min_supply_minus_output_V": round(float(np.min(vbat - led_anode[cycle])), 4),
        "max_tracking_error_mV": round(tracking, 4), "monotonic_within_2uA": monotone,
        "passed": bool(ok),
    }, rise[0]


def simulate(tmp, version, vbat, passives, dll, model, netlist):
    folder = tmp / f"{version}-{vbat:.1f}"
    folder.mkdir()
    (folder / "tlc555-ng.lib").write_text(model, encoding="ascii")
    (folder / ".spiceinit").write_text("set ngbehavior=ps\n", encoding="ascii")
    deck = folder / "transient.cir"
    deck.write_text(netlist.substitute(VBAT=vbat, **passives), encoding="ascii")
    command = [sys.executable, str(HERE / "spice_runner.py"), str(deck)]
    if dll:
        command.extend(["--dll", str(dll)])
    proc = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=180)
    log = proc.stdout + proc.stderr
    output = folder / "trace.tsv"
    if proc.returncode != 0 or not output.exists() or "simulation(s) aborted" in log.lower():
        raise RuntimeError(log[-4500:])
    trace = np.loadtxt(output, skiprows=1)
    return trace, log


def plot_waveforms(output, nominal_traces):
    fig, axes = plt.subplots(2, 1, figsize=(9.2, 5.6), sharex=True, layout="constrained")
    colors = ["#00786d", "#ca5b20"]
    for (version, x, timing, current, period), color in zip(nominal_traces, colors):
        label = f"{version}   {period:.3f} s"
        axes[0].plot(x, timing, label=label, color=color, lw=1.7)
        axes[1].plot(x, current, label=label, color=color, lw=1.9)
    axes[0].set_ylabel("Timing capacitor (V)")
    axes[1].set_ylabel("LED current (mA)")
    axes[1].set_xlabel("Time from a steady-state clock rising edge (s)")
    axes[0].set_title("555 breathing LED  |  3.7 V cell, 25 °C", loc="left", weight="bold")
    for ax in axes:
        ax.grid(axis="y", alpha=0.24)
        ax.spines[["top", "right"]].set_visible(False)
        ax.legend(loc="upper right", frameon=True, ncols=2)
        ax.set_xlim(0, 8)
    axes[0].set_ylim(1.05, 2.75)
    axes[1].set_ylim(0, 5.25)
    fig.savefig(output / "waveforms.png", dpi=170)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=Path(os.getenv("LOCALAPPDATA") or Path.home() / ".cache")
                        / "competition-workbench" / "spice" / "TLC555_6.LIB",
                        help="Cached original TI model. Fetched from TI on first use.")
    parser.add_argument("--dll", type=Path, help="KiCad ngspice.dll if ngspice is not on PATH")
    parser.add_argument("--output", type=Path, default=HERE / "results")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    model = ngspice_model(load_model(args.model))
    netlist = Template((HERE / "breathing.cir.in").read_text(encoding="ascii"))
    cases = []
    nominal_traces = []
    source_hashes = {}
    with tempfile.TemporaryDirectory(prefix="breathing-spice-") as tmp:
        for version, resistance, target in REVISIONS:
            passives, source_hashes[version] = schematic_fixture(version)
            if float(passives["R4"].removesuffix("meg")) != resistance:
                raise ValueError(f"{version} R4 does not match the selected test case")
            for vbat in VOLTAGES:
                trace, log = simulate(Path(tmp), version, vbat, passives, args.dll, model, netlist)
                result, phase_origin = measure(trace, vbat, target)
                cases.append({"revision": version, "R4_Mohm": resistance, **result})
                if vbat != 3.7:
                    continue
                # Plot the same eight-second window from each revision's settled rising edge.
                x = np.arange(801) / 100
                t, vt, clk, env, sense, led_a = trace.T
                curves = [np.interp(x + phase_origin, t, v) for v in [vt, clk, env, sense, led_a]]
                i_led = curves[3] * 1000 / 150
                with (output / f"waveform-{version}.csv").open("w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    writer.writerow(["t_phase_s", "tim_V", "clk_V", "env_V", "sense_V", "led_anode_V", "led_mA"])
                    writer.writerows(tuple(f"{v:.8g}" for v in row) for row in zip(x, *curves, i_led))
                nominal_traces.append((version, x, curves[0], i_led, result["period_s"]))
        version_match = re.search(r"ngspice[- ](\d+)", log, re.I)
    report = {
        "source": "SPICE transient, SW1 in RUN, 25 degC, nominal components",
        "simulator": "ngspice " + (version_match.group(1) if version_match else "batch executable"),
        "python": sys.version.split()[0], "numpy": np.__version__, "matplotlib": matplotlib.__version__,
        "exported_netlist_sha256": source_hashes,
        "ti_model_url": MODEL_URL, "ti_original_sha256": MODEL_HASH, "cases": cases,
        "passed": all(row["passed"] for row in cases),
    }
    (output / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    plot_waveforms(output, nominal_traces)
    for case in cases:
        print(f"{case['revision']}  {case['vbat_V']} V  T={case['period_s']} s  "
              f"LED={case['led_min_mA']}..{case['led_max_mA']} mA  pass={case['passed']}")
    if not report["passed"]:
        raise SystemExit("One or more cases did not meet the criteria")


if __name__ == "__main__":
    main()
