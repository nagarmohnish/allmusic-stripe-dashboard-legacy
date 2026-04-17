"""Generate a self-contained HTML dashboard for AllMusic Stripe transactions."""
import json
import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from plotly.subplots import make_subplots

ROOT = Path(__file__).parent
CSV = ROOT / "Allmusic_12m_txn.csv"
OUT = ROOT / "dashboard.html"

# ---------- Load ----------
df = pd.read_csv(CSV)
df["dt"] = pd.to_datetime(df["Created date (UTC)"], utc=True)
df["date"] = df["dt"].dt.date
df["month"] = df["dt"].dt.to_period("M").dt.to_timestamp()
df["week"] = df["dt"].dt.to_period("W").dt.start_time
df["dow"] = df["dt"].dt.day_name()
df["hour"] = df["dt"].dt.hour
df["amount"] = df["Amount"].astype(float)
df["refunded"] = df["Amount Refunded"].astype(float)
df["fee"] = df["Fee"].fillna(0).astype(float)
df["site"] = df["site (metadata)"].fillna("Unknown")
df["userid"] = df["userid (metadata)"].fillna("__missing__")
df["status"] = df["Status"]
df["is_paid"] = df["status"].isin(["Paid", "Refunded"])
df["net"] = df["amount"] - df["refunded"]

paid = df[df["is_paid"]].copy()

# ---------- KPIs ----------
total_txn = len(df)
paid_txn = int((df["status"] == "Paid").sum())
failed_txn = int((df["status"] == "Failed").sum())
refunded_txn = int((df["status"] == "Refunded").sum())
gross = float(paid["amount"].sum())
refund_total = float(paid["refunded"].sum())
net_rev = gross - refund_total
fees_total = float(paid["fee"].sum())
take_home = net_rev - fees_total
unique_users = int(df["userid"].nunique())
unique_paying = int(paid["userid"].nunique())
arpu = net_rev / unique_paying if unique_paying else 0
avg_txn = float(paid["amount"].mean())
success_rate = paid_txn / total_txn * 100 if total_txn else 0
date_min = df["dt"].min().strftime("%Y-%m-%d")
date_max = df["dt"].max().strftime("%Y-%m-%d")

# ---------- New vs recurring (per user, first txn = new, rest = recurring) ----------
first_txn = paid.groupby("userid")["dt"].min().rename("first_dt")
paid = paid.join(first_txn, on="userid")
paid["is_new"] = paid["dt"] == paid["first_dt"]
paid["cohort_month"] = paid["first_dt"].dt.to_period("M").dt.to_timestamp()

new_users_total = int(paid["is_new"].sum())
recurring_total = int((~paid["is_new"]).sum())
recurring_volume = float(paid.loc[~paid["is_new"], "amount"].sum())
new_volume = float(paid.loc[paid["is_new"], "amount"].sum())

# Per-user txn count
user_txn_count = paid.groupby("userid").size()
repeat_users = int((user_txn_count > 1).sum())
one_time_users = int((user_txn_count == 1).sum())
repeat_rate = repeat_users / unique_paying * 100 if unique_paying else 0

# ---------- Theme ----------
BG = "#0b0f17"
CARD = "#131a26"
GRID = "#1f2a3a"
FG = "#e7eef7"
MUTED = "#8a9ab0"
ACCENT = "#7c5cff"
GREEN = "#22c55e"
RED = "#ef4444"
YELLOW = "#f59e0b"
BLUE = "#3b82f6"
PINK = "#ec4899"
CYAN = "#06b6d4"
PALETTE = [ACCENT, CYAN, PINK, GREEN, YELLOW, BLUE, RED, "#a78bfa", "#f472b6", "#34d399"]

pio.templates.default = "plotly_dark"
LAYOUT = dict(
    paper_bgcolor=CARD,
    plot_bgcolor=CARD,
    font=dict(family="Inter, system-ui, -apple-system, Segoe UI, sans-serif", color=FG, size=12),
    margin=dict(l=50, r=20, t=50, b=40),
    colorway=PALETTE,
    xaxis=dict(gridcolor=GRID, zerolinecolor=GRID),
    yaxis=dict(gridcolor=GRID, zerolinecolor=GRID),
    legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color=FG)),
    hoverlabel=dict(bgcolor="#0b0f17", bordercolor=ACCENT, font=dict(color=FG)),
)


def style(fig, title=None, height=380):
    fig.update_layout(**LAYOUT, height=height)
    if title:
        fig.update_layout(title=dict(text=title, x=0.01, xanchor="left", font=dict(size=15, color=FG)))
    return fig


def to_html(fig):
    return pio.to_html(fig, include_plotlyjs=False, full_html=False, config={"displaylogo": False, "responsive": True})


# ---------- Charts ----------

# 1. Daily transactions + revenue (dual axis)
daily = paid.groupby("date").agg(txn=("id", "count"), rev=("amount", "sum")).reset_index()
fig_daily = make_subplots(specs=[[{"secondary_y": True}]])
fig_daily.add_trace(go.Bar(x=daily["date"], y=daily["txn"], name="Transactions", marker_color=ACCENT, opacity=0.85))
fig_daily.add_trace(go.Scatter(x=daily["date"], y=daily["rev"], name="Revenue ($)", mode="lines",
                               line=dict(color=CYAN, width=2)), secondary_y=True)
fig_daily.update_yaxes(title_text="Transactions", secondary_y=False, gridcolor=GRID)
fig_daily.update_yaxes(title_text="Revenue ($)", secondary_y=True, showgrid=False)
chart_daily = to_html(style(fig_daily, "Daily transactions & revenue", height=400))

# 2. Monthly revenue stacked by site
monthly_site = paid.groupby(["month", "site"])["amount"].sum().unstack(fill_value=0)
fig_ms = go.Figure()
for i, c in enumerate(monthly_site.columns):
    fig_ms.add_trace(go.Bar(x=monthly_site.index, y=monthly_site[c], name=c, marker_color=PALETTE[i]))
fig_ms.update_layout(barmode="stack")
chart_monthly_site = to_html(style(fig_ms, "Monthly revenue by site"))

# 3. Status donut
status_counts = df["status"].value_counts()
fig_status = go.Figure(go.Pie(labels=status_counts.index, values=status_counts.values, hole=0.6,
                              marker=dict(colors=[GREEN, RED, YELLOW]),
                              textinfo="label+percent", textfont=dict(color=FG)))
chart_status = to_html(style(fig_status, "Transaction status mix"))

# 4. Amount distribution: frequency + volume
amt = paid.groupby("amount").agg(count=("id", "count"), volume=("amount", "sum")).reset_index().sort_values("amount")
amt["amount_label"] = "$" + amt["amount"].astype(int).astype(str)
fig_amt = make_subplots(specs=[[{"secondary_y": True}]])
fig_amt.add_trace(go.Bar(x=amt["amount_label"], y=amt["count"], name="# transactions",
                         marker_color=ACCENT, text=amt["count"], textposition="outside"))
fig_amt.add_trace(go.Scatter(x=amt["amount_label"], y=amt["volume"], name="Volume ($)", mode="lines+markers",
                             line=dict(color=GREEN, width=3), marker=dict(size=10)), secondary_y=True)
fig_amt.update_yaxes(title_text="Frequency", secondary_y=False)
fig_amt.update_yaxes(title_text="Volume ($)", secondary_y=True, showgrid=False)
chart_amt = to_html(style(fig_amt, "Payment amounts: frequency vs volume"))

# 5. Site breakdown
site_stats = paid.groupby("site").agg(txn=("id", "count"), rev=("amount", "sum"),
                                      users=("userid", "nunique")).reset_index()
fig_site = go.Figure()
fig_site.add_trace(go.Bar(x=site_stats["site"], y=site_stats["txn"], name="Transactions",
                          marker_color=ACCENT, text=site_stats["txn"], textposition="outside"))
fig_site.add_trace(go.Bar(x=site_stats["site"], y=site_stats["rev"], name="Revenue ($)",
                          marker_color=GREEN, text=site_stats["rev"].round(0), textposition="outside"))
fig_site.add_trace(go.Bar(x=site_stats["site"], y=site_stats["users"], name="Unique users",
                          marker_color=CYAN, text=site_stats["users"], textposition="outside"))
fig_site.update_layout(barmode="group")
chart_site = to_html(style(fig_site, "Per-site breakdown"))

# 6. Decline reasons
decline = df[df["status"] == "Failed"]["Decline Reason"].fillna("unknown").value_counts().head(12).iloc[::-1]
fig_dec = go.Figure(go.Bar(y=decline.index, x=decline.values, orientation="h", marker_color=RED,
                           text=decline.values, textposition="outside"))
fig_dec.update_layout(yaxis=dict(gridcolor=GRID), xaxis=dict(gridcolor=GRID, title="# failed"))
chart_decline = to_html(style(fig_dec, "Top decline reasons", height=420))

# 7. New vs recurring monthly (paid txns)
nr = paid.groupby(["month", "is_new"]).size().unstack(fill_value=0).rename(columns={True: "New", False: "Recurring"})
fig_nr = go.Figure()
fig_nr.add_trace(go.Bar(x=nr.index, y=nr.get("Recurring", 0), name="Recurring (repeat)", marker_color=ACCENT))
fig_nr.add_trace(go.Bar(x=nr.index, y=nr.get("New", 0), name="New (first txn)", marker_color=GREEN))
fig_nr.update_layout(barmode="stack")
chart_nr = to_html(style(fig_nr, "New vs recurring transactions per month"))

# 8. Per-user transaction count distribution (capped)
counts = user_txn_count.value_counts().sort_index()
counts_capped = counts.copy()
if counts.index.max() > 12:
    over = counts[counts.index > 12].sum()
    counts_capped = counts[counts.index <= 12].copy()
    counts_capped[13] = over  # represent as "13+"
labels = [str(int(i)) if i <= 12 else "13+" for i in counts_capped.index]
fig_freq = go.Figure(go.Bar(x=labels, y=counts_capped.values, marker_color=PINK,
                            text=counts_capped.values, textposition="outside"))
fig_freq.update_layout(xaxis_title="Transactions per user", yaxis_title="# users")
chart_freq = to_html(style(fig_freq, "Distribution of transactions per user"))

# 9. Hour x DayOfWeek heatmap
dow_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
heat = paid.pivot_table(index="dow", columns="hour", values="id", aggfunc="count", fill_value=0)
heat = heat.reindex(dow_order)
heat = heat.reindex(columns=range(24), fill_value=0)
fig_heat = go.Figure(go.Heatmap(z=heat.values, x=[f"{h:02d}" for h in heat.columns], y=heat.index,
                                colorscale=[[0, "#131a26"], [0.3, "#3b2a6b"], [0.6, "#7c5cff"], [1, "#ec4899"]],
                                hovertemplate="%{y} %{x}:00<br>%{z} txns<extra></extra>"))
fig_heat.update_layout(xaxis_title="Hour of day (UTC)", yaxis_title="")
chart_heat = to_html(style(fig_heat, "When do payments happen? (Day × hour)", height=380))

# 10. Cumulative unique users over time
first_only = paid.sort_values("dt").drop_duplicates("userid", keep="first")
cum = first_only.groupby(first_only["dt"].dt.date).size().cumsum()
fig_cum = go.Figure(go.Scatter(x=cum.index, y=cum.values, mode="lines", line=dict(color=ACCENT, width=2.5),
                               fill="tozeroy", fillcolor="rgba(124,92,255,0.18)"))
fig_cum.update_layout(yaxis_title="Cumulative unique paying users")
chart_cum = to_html(style(fig_cum, "Cumulative unique users acquired"))

# 11. Cohort retention (count of paying users by acquisition month vs months since)
paid["months_since"] = ((paid["dt"].dt.year - paid["cohort_month"].dt.year) * 12
                       + (paid["dt"].dt.month - paid["cohort_month"].dt.month))
cohort = paid.groupby(["cohort_month", "months_since"])["userid"].nunique().unstack(fill_value=0)
cohort_size = cohort.iloc[:, 0].replace(0, 1)
cohort_pct = cohort.divide(cohort_size, axis=0) * 100
cohort_pct.index = cohort_pct.index.strftime("%Y-%m")
fig_co = go.Figure(go.Heatmap(
    z=cohort_pct.values, x=[f"M+{c}" for c in cohort_pct.columns], y=cohort_pct.index,
    colorscale=[[0, "#131a26"], [0.3, "#1f6feb"], [0.7, "#7c5cff"], [1, "#22c55e"]],
    text=cohort_pct.round(0).astype(int).astype(str) + "%", texttemplate="%{text}",
    textfont=dict(size=10, color=FG),
    hovertemplate="Cohort %{y}<br>%{x}: %{z:.1f}%<extra></extra>"))
fig_co.update_layout(xaxis_title="Months since first txn", yaxis_title="Acquisition cohort", yaxis_autorange="reversed")
chart_cohort = to_html(style(fig_co, "Cohort retention (% of cohort transacting)", height=460))

# 12. Effective fee % per amount tier
fee_tier = paid.groupby("amount").agg(rev=("amount", "sum"), fee=("fee", "sum"),
                                      n=("id", "count")).reset_index().sort_values("amount")
fee_tier["fee_pct"] = fee_tier["fee"] / fee_tier["rev"] * 100
fee_tier["label"] = "$" + fee_tier["amount"].astype(int).astype(str)
fig_fee = go.Figure(go.Bar(x=fee_tier["label"], y=fee_tier["fee_pct"], marker_color=YELLOW,
                           text=fee_tier["fee_pct"].round(2).astype(str) + "%", textposition="outside"))
fig_fee.update_layout(yaxis_title="Effective fee %", xaxis_title="Amount tier")
chart_fee = to_html(style(fig_fee, "Effective Stripe fee % by amount tier"))

# 13. Top customers by spend (table)
top = paid.groupby("userid").agg(
    name=("name (metadata)", "first"),
    email=("email (metadata)", "first"),
    site=("site", lambda s: ", ".join(sorted(set(s)))),
    txns=("id", "count"),
    spend=("amount", "sum"),
    last_seen=("dt", "max"),
).sort_values("spend", ascending=False).head(15).reset_index(drop=True)
top["last_seen"] = top["last_seen"].dt.strftime("%Y-%m-%d")
top["spend"] = top["spend"].apply(lambda x: f"${x:,.2f}")

REDACT = os.environ.get("REDACT_PII", "0") == "1"
if REDACT:
    def _mask_email(e):
        if not isinstance(e, str) or "@" not in e:
            return "—"
        local, _, dom = e.partition("@")
        return f"{local[0]}***@{dom}"
    def _mask_name(n):
        if not isinstance(n, str) or not n.strip():
            return "—"
        parts = n.strip().split()
        return parts[0][0] + "***" + (" " + parts[-1][0] + "." if len(parts) > 1 else "")
    top["email"] = top["email"].apply(_mask_email)
    top["name"] = top["name"].apply(_mask_name)
fig_top = go.Figure(go.Table(
    header=dict(values=["#", "Name", "Email", "Site", "Txns", "Total spend", "Last seen"],
                fill_color="#0b0f17", font=dict(color=FG, size=12), align="left", height=32),
    cells=dict(values=[list(range(1, len(top)+1)), top["name"], top["email"], top["site"],
                       top["txns"], top["spend"], top["last_seen"]],
               fill_color=CARD, font=dict(color=FG, size=11), align="left", height=28),
))
chart_top = to_html(style(fig_top, "Top 15 customers by lifetime spend", height=560))

# 14. Amount mix evolution over time (% of monthly txns by tier)
mix = paid.groupby(["month", "amount"]).size().unstack(fill_value=0)
mix_pct = mix.divide(mix.sum(axis=1), axis=0) * 100
fig_mix = go.Figure()
for i, c in enumerate(sorted(mix_pct.columns)):
    fig_mix.add_trace(go.Scatter(x=mix_pct.index, y=mix_pct[c], name=f"${int(c)}",
                                 mode="lines", stackgroup="one", line=dict(width=0.5),
                                 fillcolor=PALETTE[i % len(PALETTE)]))
fig_mix.update_layout(yaxis_title="% of monthly transactions", yaxis=dict(range=[0, 100]))
chart_mix = to_html(style(fig_mix, "Monthly amount-tier mix (share %)"))

# 15. Success rate over time (weekly)
weekly_status = df.groupby(["week", "status"]).size().unstack(fill_value=0)
total_w = weekly_status.sum(axis=1)
sr = (weekly_status.get("Paid", 0) + weekly_status.get("Refunded", 0)) / total_w * 100
fig_sr = go.Figure(go.Scatter(x=sr.index, y=sr.values, mode="lines+markers",
                              line=dict(color=GREEN, width=2.5), marker=dict(size=6, color=GREEN)))
fig_sr.update_layout(yaxis_title="Success rate %", yaxis=dict(range=[max(60, sr.min() - 5), 101]))
chart_sr = to_html(style(fig_sr, "Weekly payment success rate"))

# 16. Customer lifetime spend distribution (paid users)
ltv = paid.groupby("userid")["amount"].sum()
bins = [0, 16, 32, 50, 100, 200, 500, 1000, ltv.max() + 1]
labels = ["≤$16", "$17-32", "$33-50", "$51-100", "$101-200", "$201-500", "$501-1000", "$1000+"]
ltv_bin = pd.cut(ltv, bins=bins, labels=labels, include_lowest=True).value_counts().reindex(labels, fill_value=0)
fig_ltv = go.Figure(go.Bar(x=ltv_bin.index, y=ltv_bin.values, marker_color=CYAN,
                           text=ltv_bin.values, textposition="outside"))
fig_ltv.update_layout(xaxis_title="Lifetime spend bucket", yaxis_title="# users")
chart_ltv = to_html(style(fig_ltv, "Customer lifetime spend distribution"))

# 17. Refund timing
ref = df[df["status"] == "Refunded"].copy()
ref["refund_dt"] = pd.to_datetime(ref["Refunded date (UTC)"], utc=True, errors="coerce")
ref["days_to_refund"] = (ref["refund_dt"] - ref["dt"]).dt.total_seconds() / 86400
ref_clean = ref.dropna(subset=["days_to_refund"])
if len(ref_clean):
    fig_ref = go.Figure(go.Histogram(x=ref_clean["days_to_refund"], nbinsx=20, marker_color=YELLOW))
    fig_ref.update_layout(xaxis_title="Days from charge to refund", yaxis_title="# refunds")
    chart_refund = to_html(style(fig_ref, "Refund timing"))
else:
    chart_refund = "<p style='color:#8a9ab0'>No refund-date data.</p>"

# ---------- Insight bullets ----------
top_amount = int(amt.sort_values("count", ascending=False).iloc[0]["amount"])
top_amount_share = amt.sort_values("count", ascending=False).iloc[0]["count"] / paid_txn * 100
top_volume_amount = int(amt.sort_values("volume", ascending=False).iloc[0]["amount"])
top_decline = decline.index[-1] if len(decline) else "n/a"
peak_hour = paid["hour"].value_counts().idxmax()
peak_day = paid["dow"].value_counts().idxmax()
power_user_share = (user_txn_count > 1).sum() / unique_paying * 100
allmusic_share = paid[paid["site"] == "AllMusic"]["amount"].sum() / gross * 100

insights = [
    f"<b>{top_amount_share:.1f}%</b> of paid transactions are at the <b>${top_amount}</b> tier — the de facto standard subscription price.",
    f"The <b>${top_volume_amount}</b> tier drives the largest dollar volume, indicating premium-tier customers move the needle.",
    f"<b>AllMusic</b> contributes <b>{allmusic_share:.1f}%</b> of paid revenue; SideReel + AllMovie are small but additive.",
    f"<b>{repeat_users:,}</b> users ({power_user_share:.1f}%) transacted more than once → repeat behaviour exists despite no Stripe Subscription objects.",
    f"Peak activity: <b>{peak_day}s</b> around <b>{peak_hour:02d}:00 UTC</b>.",
    f"Top failure reason: <b>{top_decline}</b>. Overall success rate is <b>{success_rate:.1f}%</b> — healthy but card-update flows could recover ~{failed_txn} declined attempts.",
    f"Effective Stripe fee runs ~<b>{fees_total/gross*100:.2f}%</b> of gross — lower-priced tiers carry a higher % overhead.",
    f"Acquired <b>{unique_paying:,}</b> unique paying users in 12 months — averaging <b>{unique_paying/12:.0f}</b> new payers per month.",
]

# ---------- HTML ----------
def kpi(label, value, sub="", color=ACCENT):
    return f"""
    <div class="kpi">
      <div class="kpi-label">{label}</div>
      <div class="kpi-value" style="color:{color}">{value}</div>
      <div class="kpi-sub">{sub}</div>
    </div>"""

kpis_html = "".join([
    kpi("Total transactions", f"{total_txn:,}", f"{date_min} → {date_max}"),
    kpi("Paid", f"{paid_txn:,}", f"{success_rate:.1f}% success", GREEN),
    kpi("Failed", f"{failed_txn:,}", "declined / errored", RED),
    kpi("Refunded", f"{refunded_txn:,}", f"${refund_total:,.0f} returned", YELLOW),
    kpi("Gross volume", f"${gross:,.0f}", "all paid charges", CYAN),
    kpi("Net revenue", f"${net_rev:,.0f}", "after refunds", GREEN),
    kpi("Stripe fees", f"${fees_total:,.0f}", f"{fees_total/gross*100:.2f}% of gross", YELLOW),
    kpi("Take-home", f"${take_home:,.0f}", "net minus fees", ACCENT),
    kpi("Unique paying users", f"{unique_paying:,}", f"{unique_users:,} total userIDs"),
    kpi("ARPU", f"${arpu:,.2f}", "net rev / paying user", PINK),
    kpi("Avg transaction", f"${avg_txn:,.2f}", "per paid charge"),
    kpi("Repeat users", f"{repeat_users:,}", f"{repeat_rate:.1f}% repeat rate", CYAN),
    kpi("New payments (12m)", f"{new_users_total:,}", f"${new_volume:,.0f} value", GREEN),
    kpi("Recurring payments", f"{recurring_total:,}", f"${recurring_volume:,.0f} value", ACCENT),
])

insights_html = "<ul class='insights'>" + "".join(f"<li>{x}</li>" for x in insights) + "</ul>"

def card(title, body, full=False):
    cls = "card full" if full else "card"
    return f'<div class="{cls}"><h3>{title}</h3>{body}</div>'

html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>AllMusic · Stripe transaction dashboard</title>
<script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<style>
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; padding: 0; background: {BG}; color: {FG};
    font-family: 'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif; }}
  .wrap {{ max-width: 1500px; margin: 0 auto; padding: 32px 28px 80px; }}
  header {{ display: flex; flex-direction: column; gap: 6px; margin-bottom: 8px; }}
  header .eyebrow {{ color: {MUTED}; font-size: 13px; letter-spacing: .12em; text-transform: uppercase; }}
  header h1 {{ margin: 0; font-size: 32px; font-weight: 700; letter-spacing: -0.02em; }}
  header h1 span {{ background: linear-gradient(90deg, {ACCENT}, {PINK}); -webkit-background-clip: text;
    -webkit-text-fill-color: transparent; background-clip: text; }}
  header .meta {{ color: {MUTED}; font-size: 14px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: 14px; margin: 24px 0 28px; }}
  .kpi {{ background: {CARD}; border: 1px solid {GRID}; border-radius: 14px; padding: 16px 18px;
    transition: transform .15s, border-color .15s; }}
  .kpi:hover {{ transform: translateY(-2px); border-color: {ACCENT}; }}
  .kpi-label {{ color: {MUTED}; font-size: 12px; font-weight: 500; letter-spacing: .04em;
    text-transform: uppercase; margin-bottom: 6px; }}
  .kpi-value {{ font-size: 24px; font-weight: 700; letter-spacing: -0.01em; }}
  .kpi-sub {{ color: {MUTED}; font-size: 12px; margin-top: 4px; }}
  .insights-card {{ background: linear-gradient(135deg, rgba(124,92,255,.08), rgba(236,72,153,.05));
    border: 1px solid {GRID}; border-radius: 14px; padding: 18px 22px; margin-bottom: 24px; }}
  .insights-card h2 {{ margin: 0 0 8px; font-size: 16px; font-weight: 600; color: {FG}; }}
  .insights {{ margin: 0; padding-left: 20px; color: #cdd6e4; line-height: 1.8; font-size: 14px; }}
  .insights li {{ margin: 2px 0; }}
  .grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }}
  .card {{ background: {CARD}; border: 1px solid {GRID}; border-radius: 14px;
    padding: 12px 14px 4px; overflow: hidden; }}
  .card.full {{ grid-column: 1 / -1; }}
  .card h3 {{ margin: 6px 6px 0; font-size: 13px; font-weight: 600; letter-spacing: .04em;
    text-transform: uppercase; color: {MUTED}; }}
  footer {{ color: {MUTED}; font-size: 12px; text-align: center; margin-top: 40px; }}
  @media (max-width: 900px) {{ .grid {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
  <div class="wrap">
    <header>
      <div class="eyebrow">Stripe analytics · 12-month window</div>
      <h1><span>AllMusic</span> transaction intelligence</h1>
      <div class="meta">{date_min} → {date_max} · {total_txn:,} charges · {unique_paying:,} paying users · ${gross:,.0f} gross</div>
    </header>

    <div class="kpi-grid">{kpis_html}</div>

    <div class="insights-card">
      <h2>Headline insights</h2>
      {insights_html}
    </div>

    <div class="grid">
      {card("Daily activity", chart_daily, full=True)}
      {card("Monthly revenue by site", chart_monthly_site)}
      {card("Status mix", chart_status)}
      {card("Amount tiers · frequency vs volume", chart_amt)}
      {card("Per-site breakdown", chart_site)}
      {card("New vs recurring per month", chart_nr)}
      {card("Transactions per user", chart_freq)}
      {card("Cumulative paying users", chart_cum)}
      {card("Weekly success rate", chart_sr)}
      {card("Day × hour heatmap", chart_heat)}
      {card("Decline reasons", chart_decline)}
      {card("Cohort retention", chart_cohort, full=True)}
      {card("Amount-tier mix over time", chart_mix)}
      {card("Customer lifetime spend buckets", chart_ltv)}
      {card("Effective fee % by tier", chart_fee)}
      {card("Refund timing", chart_refund)}
      {card("Top customers by spend", chart_top, full=True)}
    </div>

    <footer>Generated from Allmusic_12m_txn.csv · Plotly + pandas · dark theme</footer>
  </div>
</body>
</html>
"""

OUT.write_text(html, encoding="utf-8")
print(f"Wrote {OUT} ({OUT.stat().st_size / 1024:.1f} KB)")
