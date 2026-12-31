"""Render a small GitHub preview without publishing the dashboard."""

import json

import matplotlib

matplotlib.use("Agg")
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import PercentFormatter


def main():
    root = Path("reports")
    month = pd.read_csv(root / "monthly.csv").query("orders>=100").reset_index(drop=True)
    caps = pd.read_csv(root / "capacity.csv")
    info = json.loads((root / "audit.json").read_text())
    one = caps[caps.reach == 10].iloc[0]
    ink = "#16333a"
    muted = "#526b6d"
    green = "#11796a"
    rust = "#c36139"
    fig = plt.figure(figsize=(13, 6.2), facecolor="#f6f8f4")
    fig.text(
        0.055,
        0.905,
        "OLIST    /    BRAZIL                                      DELIVERY ANALYTICS",
        fontsize=11,
        weight="bold",
        color=green,
    )
    fig.text(0.055, 0.81, "Which orders need attention?", fontsize=25, weight="bold", color=ink)
    fig.text(
        0.055,
        0.746,
        f"{info['orders']:,} deliveries     /     {info['late']:,} late arrivals     /     R$ {info['gmv'] / 1e6:.2f}M in merchandise",
        fontsize=13,
        color=muted,
    )
    fig.text(
        0.055, 0.625, "Late deliveries by purchase month", fontsize=15, color=ink, weight="bold"
    )
    fig.text(
        0.55, 0.625, "Delays captured by review capacity", fontsize=15, color=ink, weight="bold"
    )
    a = fig.add_axes([0.098, 0.213, 0.368, 0.337])
    b = fig.add_axes([0.59, 0.213, 0.36, 0.337])
    for ax in (a, b):
        ax.set_facecolor("#f6f8f4")
        ax.spines[:].set_visible(False)
        ax.grid(axis="y", color="#dfe8e5")
        ax.yaxis.set_major_formatter(PercentFormatter(1, 0))
        ax.tick_params(colors=muted, length=0, pad=8)
    x = pd.to_datetime(month.month_start)
    a.plot(x, month.late_rate, color=green, lw=2.8, marker="o", ms=4)
    a.fill_between(x, month.late_rate, alpha=0.07, color=green)
    a.set_ylim(0, 0.245)
    a.set_xticks(x.iloc[[0, 5, 10, 15, -1]], x.iloc[[0, 5, 10, 15, -1]].dt.strftime("%b %y"))
    peak = month.late_rate.idxmax()
    a.text(
        x[peak],
        month.loc[peak, "late_rate"] + 0.018,
        f"Mar 2018   {month.loc[peak, 'late_rate']:.1%}",
        color=green,
        ha="center",
        weight="bold",
    )
    b.plot([0, 1], [0, 1], ls="--", color="#718085", lw=1.7)
    b.plot([0, *list(caps.reach / 100)], [0, *list(caps.recall)], color=rust, lw=2.8)
    b.set_xticks([0, 0.2, 0.4, 0.6, 0.8, 1])
    b.xaxis.set_major_formatter(PercentFormatter(1, 0))
    b.scatter([0.1], [one.recall], s=50, color=rust)
    b.text(
        0.13,
        one.recall - 0.046,
        f"{one.recall:.1%} at 10% review",
        color=rust,
        fontsize=10,
        weight="bold",
    )
    fig.text(
        0.055,
        0.09,
        "Months with at least 100 orders. Late means after the promised date.",
        color=muted,
        fontsize=9.5,
    )
    fig.text(
        0.55,
        0.09,
        "Jun–Aug 2018 test orders. The dashed line shows random review.",
        color=muted,
        fontsize=9.5,
    )
    fig.savefig(root / "overview.png", dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    main()
