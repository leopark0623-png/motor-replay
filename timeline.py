"""Generate a standalone SVG from numeric readings and internal event codes."""


def render(rows, result):
    a, b = rows[0].ms, rows[-1].ms
    cfg = result["limits"]
    scale = max(max(s.rpm for s in rows), cfg["on_rpm"]) * 1.12
    green, blue, red, ink = "#007a69", "#3456b0", "#bd461e", "#143442"
    grey, rule = "#506575", "#d8e2e4"
    colors = {"pass": green, "review": "#956013", "fail": red}
    color = colors[result["verdict"]]
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="980" height="476" '
           'viewBox="0 0 980 476" font-family="DejaVu Sans, sans-serif">',
           '<title>Motor Replay — sampled command, speed and event decisions</title>',
           '<rect width="980" height="476" fill="#fff" rx="12"/>',
           '<rect width="980" height="70" fill="#112f3b"/>']

    def x(ms):
        return round(118 + (ms - a) / (b - a) * 810, 3)

    def y(rpm):
        return round(314 - rpm / scale * 156, 3)

    def label(left, top, value, size=14, fill=grey, anchor="start", weight=400):
        svg.append(f'<text x="{left}" y="{top}" fill="{fill}" font-size="{size}" '
                   f'text-anchor="{anchor}" font-weight="{weight}">{value}</text>')

    def line(left, top, right, bottom, stroke=rule, width=1, dash="none"):
        svg.append(f'<line x1="{left}" y1="{top}" x2="{right}" y2="{bottom}" '
                   f'stroke="{stroke}" stroke-width="{width}" stroke-dasharray="{dash}"/>')

    label(28, 43, "Motor Replay", 24, "#ffffff", weight=700)
    label(232, 42, "COMMAND &amp; SPEED   /   OFFLINE TRACE", 14, "#9adad2")
    label(946, 43, result["verdict"].upper(), 21, "#ffffff", "end", 700)
    for start, end in result["gaps_ms"]:
        svg.append(f'<rect x="{x(start)}" width="{x(end)-x(start):.3f}" '
                   'y="88" height="233" fill="#fff0cf"><title>Missing samples</title></rect>')
    ticks = min(b - a, 5)
    for i in range(ticks + 1):
        t = round((b - a) * i / ticks)
        line(x(a+t), 88, x(a+t), 324)
        label(x(a+t), 346, t, 13, anchor="middle")
    label(26, 110, "RUN", 14, ink, weight=700)
    label(103, 99, "1", anchor="end")
    label(103, 134, "0", anchor="end")
    label(26, 165, "RPM", 14, ink, weight=700)
    label(26, 346, "Δt (ms)", 14, ink, weight=700)
    for threshold in [cfg["on_rpm"], cfg["off_rpm"]]:
        line(118, y(threshold), 928, y(threshold), "#8a9ba0", 1.2, "5 5")
    label(103, y(cfg["on_rpm"]) - 3, cfg["on_rpm"], 13, anchor="end")
    label(103, y(cfg["off_rpm"]) + 12, cfg["off_rpm"], 13, anchor="end")
    line(118, 315, 928, 315)
    prev = None
    for sample in rows:
        left, top = x(sample.ms), y(sample.rpm)
        level = 130 - 35 * sample.command
        if prev and sample.ms - prev.ms <= cfg["max_gap_ms"]:
            old = 130 - 35 * prev.command
            line(x(prev.ms), old, left, old, blue, 3)
            line(left, old, left, level, blue, 3)
            line(x(prev.ms), y(prev.rpm), left, top, green, 2.6)
        for pos, fill in ((level, blue), (top, green)):
            svg.append(f'<circle cx="{left}" cy="{pos}" r="3.6" fill="{fill}">'
                       f'<title>{sample.ms} ms · run {sample.command} · {sample.rpm:g} rpm</title></circle>')
        prev = sample
    for event in result["events"]:
        outcome = event["outcome"]
        if outcome in ("confirmed", "timeout", "mismatch"):
            pos = x(event["at_ms"])
            marker = green if outcome == "confirmed" else red
            line(pos, 88, pos, 320, marker, 1.6, "4 4")
            svg.append(f'<path d="M{pos} 94l-6 -9h12z" fill="{marker}">'
                       f'<title>{event["kind"]} · {outcome} · {event["at_ms"]} ms</title></path>')
    line(26, 367, 954, 367)
    label(26, 399, f'{result["confirmed"]} / {result["commands"]} commands confirmed', 17, color, weight=700)
    label(950, 399, f'{len(rows)} samples   ·   {len(result["gaps_ms"])} gaps   ·   '
          f'{cfg["dwell_ms"]} ms dwell', 15, ink, "end")
    for i, (text, col) in enumerate([("Command", blue), ("Speed", green),
                                      ("Confirmed", green), ("Failed", red), ("Gap", "#e7ac40")]):
        left = 28 + 184 * i
        line(left, 440, left+26, 440, col, 4, "5 3" if i in (2, 3) else "none")
        label(left+36, 445, text, 14, ink)
    return "\n".join(svg + ["</svg>", ""])
