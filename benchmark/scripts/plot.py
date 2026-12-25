#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.scale import FuncScale

TIERS = [10, 50, 100, 200, 500, 1000]
LABEL_IDX = {0, 3, 4, 5}

PROXIES = [
    ("endgate-rattle", "endgate-tiers.json", "endgate-rattle", "#0D9488", "#0F766E", "o", 2.6),
    ("endgate-cpp", "endgate-cpp-tiers.json", "endgate-cpp", "#2563EB", "#1D4ED8", "D", 2.2),
    ("beacon-proxy", "beacon-tiers.json", "beacon-proxy (Go)", "#475569", "#334155", "s", 2.0),
    ("waterdogpe", "waterdogpe-tiers.json", "WaterdogPE (Java)", "#D97706", "#B45309", "^", 2.0),
]


def detect_root():
    ws = os.environ.get("BUILD_WORKSPACE_DIRECTORY")
    if ws:
        return Path(ws)
    return Path(__file__).resolve().parents[2]


def load_all(results_dir):
    by_tier = {}
    for key, fname, _, _, _, _, _ in PROXIES:
        path = Path(results_dir) / fname
        if not path.is_file():
            by_tier[key] = {}
            continue
        with open(path) as f:
            doc = json.load(f)
        by_tier[key] = {s["players"]: s for s in doc["scenarios"]}
    return by_tier


def extract_series(by_tier, extractor):
    out = []
    for p_idx, (key, _, label, color, txt_color, marker, lw) in enumerate(PROXIES):
        xs, ys = [], []
        fail_x = None
        for idx, n in enumerate(TIERS):
            r = by_tier[key].get(n)
            if not r:
                continue
            if r["status"] == "ok":
                xs.append(idx)
                ys.append(extractor(r))
            elif r["status"] == "failed" and fail_x is None:
                fail_x = idx
        out.append((p_idx, key, label, color, txt_color, marker, lw, xs, ys, fail_x))
    return out


def make_shifted_log(shift):
    def fwd(y):
        arr = np.asarray(y, dtype=float)
        return np.log(np.maximum(arr - shift, 1e-6))

    def inv(z):
        arr = np.asarray(z, dtype=float)
        return np.exp(arr) + shift

    return fwd, inv


def style_trend_ax(ax, title, subtitle, ylabel):
    ax.set_facecolor("#FFFFFF")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.tick_params(axis="x", colors="#334155", labelsize=9.5)
    ax.tick_params(axis="y", which="both", left=False, labelleft=False)
    ax.grid(True, axis="x", linestyle="--", linewidth=0.6, color="#E2E8F0", zorder=0)
    for frac in (0.2, 0.4, 0.6, 0.8):
        ax.plot([0, 1], [frac, frac], transform=ax.transAxes, linestyle="--", linewidth=0.55, color="#EEF2F6", zorder=0)
    ax.set_axisbelow(True)
    ax.set_title(f"{title}\n", fontsize=11.5, fontweight="bold", color="#0F172A", loc="left", pad=5)
    ax.text(0.0, 1.018, subtitle, transform=ax.transAxes, fontsize=8.6, color="#64748B", va="bottom", ha="left")
    ax.set_xlabel("Concurrent Players", fontsize=9.5, color="#334155")
    ax.set_xticks(range(len(TIERS)))
    ax.set_xticklabels([str(t) for t in TIERS], fontsize=9.5)
    ax.set_xlim(-0.55, len(TIERS) - 0.12)

    ax.text(-0.022, 0.96, "High", transform=ax.transAxes, ha="right", va="top", fontsize=8.4, color="#64748B")
    ax.text(-0.022, 0.04, "Low", transform=ax.transAxes, ha="right", va="bottom", fontsize=8.4, color="#64748B")
    ax.annotate(
        "",
        xy=(-0.036, 0.84),
        xytext=(-0.036, 0.16),
        xycoords="axes fraction",
        textcoords="axes fraction",
        arrowprops=dict(arrowstyle="->", color="#94A3B8", lw=1.1),
        annotation_clip=False,
    )
    ax.text(-0.078, 0.50, ylabel, transform=ax.transAxes, ha="center", va="center",
            rotation=90, fontsize=9.3, color="#334155")


def place_labels(fig, ax, pts_by_x, fail_by_x, min_gap_pt=14.5, clear_pt=13.0,
                 below_keys=None, custom_offsets=None, fail_offsets=None):
    fig.canvas.draw()
    dpi = fig.dpi
    bbox = ax.get_window_extent()
    px_to_pt = 72.0 / dpi
    y_min_pt = bbox.y0 * px_to_pt + 10.0
    y_max_pt = bbox.y1 * px_to_pt - 9.0
    below_keys = below_keys or set()
    custom_offsets = custom_offsets or {}
    fail_offsets = fail_offsets or {}

    for x, items in pts_by_x.items():
        if not items:
            continue
        entries = []
        for val, p_idx, txt_color, txt in items:
            _, py = ax.transData.transform((x, val))
            entries.append({
                "val": val,
                "p_idx": p_idx,
                "color": txt_color,
                "txt": txt,
                "anchor_pt": py * px_to_pt,
                "target_pt": py * px_to_pt,
                "dx": 0.0,
                "ha": "center",
            })
        entries.sort(key=lambda e: e["anchor_pt"])

        auto_entries = []
        for e in entries:
            if (x, e["p_idx"]) in custom_offsets:
                dx, dy, ha = custom_offsets[(x, e["p_idx"])]
                e["dx"] = dx
                e["target_pt"] = e["anchor_pt"] + dy
                e["ha"] = ha
            else:
                auto_entries.append(e)

        if auto_entries:
            clusters = [[auto_entries[0]]]
            for e in auto_entries[1:]:
                if e["anchor_pt"] - clusters[-1][-1]["anchor_pt"] < 24.0:
                    clusters[-1].append(e)
                else:
                    clusters.append([e])

            for cl in clusters:
                k = len(cl)
                lo, hi = cl[0]["anchor_pt"], cl[-1]["anchor_pt"]
                if k == 1:
                    e = cl[0]
                    if (x, e["p_idx"]) in below_keys or (-1, e["p_idx"]) in below_keys:
                        e["target_pt"] = e["anchor_pt"] - clear_pt
                    elif e["anchor_pt"] + clear_pt <= y_max_pt:
                        e["target_pt"] = e["anchor_pt"] + clear_pt
                    else:
                        e["target_pt"] = e["anchor_pt"] - clear_pt
                elif k == 2:
                    cl[0]["target_pt"] = lo - clear_pt
                    cl[1]["target_pt"] = hi + clear_pt
                else:
                    half = k // 2
                    for j in range(half):
                        cl[j]["target_pt"] = lo - clear_pt - ((half - 1) - j) * min_gap_pt
                    for j in range(half, k):
                        cl[j]["target_pt"] = hi + clear_pt + (j - half) * min_gap_pt

            for _ in range(40):
                changed = False
                for i in range(1, len(auto_entries)):
                    gap = auto_entries[i]["target_pt"] - auto_entries[i - 1]["target_pt"]
                    if gap < min_gap_pt:
                        need = (min_gap_pt - gap) / 2.0 + 0.1
                        auto_entries[i - 1]["target_pt"] -= need
                        auto_entries[i]["target_pt"] += need
                        changed = True
                if auto_entries[0]["target_pt"] < y_min_pt:
                    shift = y_min_pt - auto_entries[0]["target_pt"]
                    auto_entries[0]["target_pt"] += shift
                    for i in range(1, len(auto_entries)):
                        if auto_entries[i]["target_pt"] < auto_entries[i - 1]["target_pt"] + min_gap_pt:
                            auto_entries[i]["target_pt"] = auto_entries[i - 1]["target_pt"] + min_gap_pt
                    changed = True
                if auto_entries[-1]["target_pt"] > y_max_pt:
                    shift = auto_entries[-1]["target_pt"] - y_max_pt
                    auto_entries[-1]["target_pt"] -= shift
                    for i in range(len(auto_entries) - 2, -1, -1):
                        if auto_entries[i]["target_pt"] > auto_entries[i + 1]["target_pt"] - min_gap_pt:
                            auto_entries[i]["target_pt"] = auto_entries[i + 1]["target_pt"] - min_gap_pt
                    changed = True
                if not changed:
                    break

        for e in entries:
            dy = e["target_pt"] - e["anchor_pt"]
            ax.annotate(
                e["txt"],
                (x, e["val"]),
                textcoords="offset points",
                xytext=(e["dx"], dy),
                ha=e["ha"],
                va="center",
                fontsize=8.3,
                color=e["color"],
                fontweight="bold" if e["p_idx"] == 0 else "normal",
                bbox=dict(boxstyle="round,pad=0.14", facecolor="#FFFFFF", edgecolor="none", alpha=0.86),
                zorder=8,
            )

    for x, fitems in fail_by_x.items():
        for val, key, txt in fitems:
            dx, dy, ha = fail_offsets.get(key, (10.0, 0.0, "left"))
            ax.annotate(
                txt,
                (x, val),
                textcoords="offset points",
                xytext=(dx, dy),
                ha=ha,
                va="center",
                fontsize=7.9,
                color="#DC2626",
                fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.12", facecolor="#FFFFFF", edgecolor="none", alpha=0.88),
                zorder=9,
            )


def plot_panel(fig, ax, by_tier, extractor, fmt_fn, title, subtitle, ylabel,
               scale, ylim, below_keys=None, custom_offsets=None, fail_offsets=None):
    style_trend_ax(ax, title, subtitle, ylabel)
    if scale == "log":
        ax.set_yscale("log")
    else:
        ax.set_yscale(FuncScale(ax, scale))
    ax.set_ylim(*ylim)
    ax.tick_params(axis="y", which="both", left=False, labelleft=False)

    series = extract_series(by_tier, extractor)
    pts_by_x = {i: [] for i in range(len(TIERS))}
    fail_by_x = {i: [] for i in range(len(TIERS))}

    for p_idx, key, label, color, txt_color, marker, lw, xs, ys, fail_x in series:
        if xs:
            ax.plot(xs, ys, color=color, marker=marker, markersize=6.8, linewidth=lw, label=label, zorder=4 - p_idx * 0.1)
            for x, y in zip(xs, ys):
                if x in LABEL_IDX:
                    pts_by_x[x].append((y, p_idx, txt_color, fmt_fn(y)))
        if fail_x is not None and xs:
            last_x, last_y = xs[-1], ys[-1]
            ax.plot([last_x, fail_x], [last_y, last_y], color="#DC2626", linestyle=":", linewidth=1.35, zorder=3)
            ax.scatter([fail_x], [last_y], color="#DC2626", marker="X", s=68, zorder=6)
            short_tag = "FAIL (beacon)" if key == "beacon-proxy" else ("FAIL (WD)" if key == "waterdogpe" else "FAIL")
            fail_by_x[fail_x].append((last_y, key, short_tag))

    place_labels(fig, ax, pts_by_x, fail_by_x, below_keys=below_keys,
                 custom_offsets=custom_offsets, fail_offsets=fail_offsets)


def make_chart(by_tier, out_png):
    plt.rcParams["font.family"] = "DejaVu Sans"
    fig, axes = plt.subplots(2, 2, figsize=(15.8, 10.2), dpi=200, facecolor="#F8FAFC")
    fig.subplots_adjust(left=0.078, right=0.975, top=0.822, bottom=0.080, wspace=0.22, hspace=0.40)

    fig.suptitle(
        "Bedrock 2259 (1.26.70) NetherNet Proxy Scaling Benchmark",
        fontsize=15.0,
        fontweight="bold",
        color="#0F172A",
        x=0.038,
        y=0.966,
        ha="left",
    )
    fig.text(
        0.038,
        0.932,
        "Unified Realistic Mixed Workload across 10 to 1,000 Players (monotonic trend Y-axis; exact labels at 10 / 200 / 500 / 1,000, full table below)",
        fontsize=8.8,
        color="#475569",
        ha="left",
    )

    handles = [
        plt.Line2D([0], [0], color=color, marker=marker, markersize=7.2, linewidth=lw, label=label)
        for _, _, label, color, _, marker, lw in PROXIES
    ] + [
        plt.Line2D([0], [0], color="#DC2626", marker="X", linestyle=":", markersize=7.2, linewidth=1.4, label="Tier Failed (at 500p)")
    ]
    fig.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0.034, 0.908),
        ncol=5,
        frameon=True,
        facecolor="#FFFFFF",
        edgecolor="#E2E8F0",
        fontsize=9.0,
    )

    ax1, ax2, ax3, ax4 = axes[0, 0], axes[0, 1], axes[1, 0], axes[1, 1]

    plot_panel(
        fig, ax1, by_tier,
        extractor=lambda r: r["latency"]["p99_us"] / 1000.0,
        fmt_fn=lambda v: f"{v:.1f} ms" if v >= 10 else f"{v:.2f} ms",
        title="1. Gameplay Tail Latency (P99 RTT)",
        subtitle="20Hz bidirectional RTT + ID rewrite (lower is better)",
        ylabel="P99 RTT (trend)",
        scale=make_shifted_log(0.56),
        ylim=(0.595, 65.0),
        custom_offsets={
            (0, 0): (0.0, -13.5, "center"),
            (0, 1): (9.0, 2.0, "left"),
            (0, 2): (9.0, -1.0, "left"),
            (0, 3): (-8.0, 3.0, "right"),
            (3, 3): (0.0, 12.5, "center"),
            (3, 2): (0.0, 12.5, "center"),
            (3, 1): (-8.0, 7.0, "right"),
            (3, 0): (0.0, -13.5, "center"),
            (4, 1): (-10.0, 9.0, "right"),
            (4, 0): (10.0, -2.0, "left"),
            (5, 1): (0.0, 13.0, "center"),
            (5, 0): (9.0, -8.0, "left"),
        },
        fail_offsets={
            "waterdogpe": (11.0, 3.0, "left"),
            "beacon-proxy": (10.0, 0.0, "left"),
        },
    )

    plot_panel(
        fig, ax2, by_tier,
        extractor=lambda r: r["extra"]["switch_latency"]["p50_us"] / 1000.0,
        fmt_fn=lambda v: f"{v:.0f} ms" if v >= 100 else f"{v:.1f} ms",
        title="2. Server-Switch Median Latency (P50)",
        subtitle="Live lobby <-> hub transfers under load (lower is better)",
        ylabel="Switch P50 (trend)",
        scale=make_shifted_log(6.2),
        ylim=(6.55, 800.0),
        below_keys={(-1, 0)},
        custom_offsets={
            (0, 0): (0.0, -13.0, "center"),
            (0, 1): (0.0, -12.0, "center"),
            (3, 1): (0.0, -12.5, "center"),
            (4, 1): (0.0, -12.5, "center"),
            (4, 0): (0.0, -13.0, "center"),
            (5, 0): (0.0, -13.0, "center"),
            (5, 1): (0.0, 13.0, "center"),
        },
        fail_offsets={
            "waterdogpe": (10.0, 0.0, "left"),
            "beacon-proxy": (0.0, 13.0, "center"),
        },
    )

    plot_panel(
        fig, ax3, by_tier,
        extractor=lambda r: r["median_mean_rss_mib"],
        fmt_fn=lambda v: f"{v:,.0f} MiB" if v >= 100 else f"{v:.1f} MiB",
        title="3. Steady-State Memory (Mean RSS)",
        subtitle="Continuous ramp-up working set (lower is better)",
        ylabel="Mean RSS (trend)",
        scale="log",
        ylim=(6.0, 9500.0),
        below_keys={(-1, 0), (4, 1)},
        fail_offsets={
            "waterdogpe": (0.0, 13.0, "center"),
            "beacon-proxy": (0.0, 13.0, "center"),
        },
    )

    plot_panel(
        fig, ax4, by_tier,
        extractor=lambda r: r["extra"]["cpu_util"],
        fmt_fn=lambda v: f"{v:.2f} c",
        title="4. Proxy CPU Consumption",
        subtitle="Average logical cores burned on 8-core proxy pin (lower is better)",
        ylabel="CPU Cores (trend)",
        scale="log",
        ylim=(0.0155, 3.9),
        below_keys={(-1, 0)},
        custom_offsets={
            (0, 0): (0.0, 13.0, "center"),
            (0, 1): (0.0, -13.0, "center"),
            (3, 2): (0.0, -14.0, "center"),
            (3, 1): (0.0, 13.0, "center"),
            (3, 0): (0.0, -13.0, "center"),
            (4, 1): (-9.0, 10.0, "right"),
            (4, 0): (0.0, -13.0, "center"),
            (5, 1): (0.0, 13.0, "center"),
            (5, 0): (0.0, -13.5, "center"),
        },
        fail_offsets={
            "waterdogpe": (0.0, 13.0, "center"),
            "beacon-proxy": (8.0, 7.0, "left"),
        },
    )

    fig.text(
        0.038,
        0.016,
        "Source: Unified bazel run //:bench on Linux 7.3.9 x86_64 (Intel Core i7-14700HX, proxy cores 0-7, bench cores 8-27). 3 x 4s measured rounds per tier.",
        fontsize=8.2,
        color="#64748B",
        ha="left",
    )

    out_path = Path(out_png)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=200, facecolor=fig.get_facecolor())
    print(f"Saved scaling chart to {out_path}")


def main():
    root = detect_root()
    parser = argparse.ArgumentParser(description="Generate benchmark scaling chart")
    parser.add_argument("--results-dir", default=str(root / "benchmark/results"))
    parser.add_argument("--out", default=str(root / "benchmark/assets/benchmark_overview.png"))
    args = parser.parse_args()
    by_tier = load_all(args.results_dir)
    make_chart(by_tier, args.out)


if __name__ == "__main__":
    main()
