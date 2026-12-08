import math
import os
import re
import sys
from datetime import datetime

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.segment import Segment
from rich.table import Table
from rich.text import Text


def _supports_unicode(console):
    enc = (console.encoding or "utf-8").lower()
    if "utf" in enc:
        return True
    try:
        "╭─╮│╰╯●█░₹└".encode(enc)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def _bar_text(pct, width, filled_char, empty_char, fill_style, empty_style="dim"):
    clamped = max(0.0, min(100.0, float(pct)))
    filled = int(round((clamped / 100.0) * width))
    filled = max(0, min(width, filled))
    t = Text()
    if filled > 0:
        t.append(filled_char * filled, style=fill_style)
    if width - filled > 0:
        t.append(empty_char * (width - filled), style=empty_style)
    return t


def _fmt_inr(val, cur="₹", decimals=2):
    num = float(val or 0)
    sign = "-" if num < 0 else ""
    s = f"{abs(num):.{decimals}f}"
    if "." in s:
        int_part, dec_part = s.split(".", 1)
        dec_str = f".{dec_part}"
    else:
        int_part, dec_str = s, ""
    if len(int_part) <= 3:
        grouped = int_part
    else:
        head = int_part[:-3]
        tail = int_part[-3:]
        pairs = []
        while len(head) > 2:
            pairs.append(head[-2:])
            head = head[:-2]
        if head:
            pairs.append(head)
        grouped = ",".join(reversed(pairs)) + "," + tail
    return f"{sign}{cur}{grouped}{dec_str}"


def _parse_legacy_trigger(rec):
    """Fallback parser when recommendation dict only has legacy keys."""
    trig = rec.get("trigger", "")
    action = rec.get("action", "")
    entry_type = rec.get("entry_type")
    entry_price = rec.get("entry_price")
    exit_rule = rec.get("exit_rule")
    exit_level = rec.get("exit_level")

    if entry_type is None or entry_price is None:
        m = re.search(r"(LIMIT|MARKET)\s+(?:BUY|SELL)\s+@\s+[^\d]*([\d,]+\.?\d*)", trig)
        if m:
            entry_type = entry_type or m.group(1)
            entry_price = entry_price if entry_price is not None else float(m.group(2).replace(",", ""))
        else:
            entry_type = entry_type or "MARKET"
            entry_price = entry_price if entry_price is not None else float(rec.get("price", 0) or 0)

    if exit_rule is None or exit_level is None:
        if "TRAIL SL" in trig or "TRAIL arms" in trig:
            exit_rule = exit_rule or "TRAIL"
            m2 = re.search(r"TRAIL (?:SL|arms)\s*[<>]\s*[^\d]*([\d,]+\.?\d*)", trig)
            if m2 and exit_level is None:
                exit_level = float(m2.group(1).replace(",", ""))
        else:
            exit_rule = exit_rule or "FIXED 5D/2.5R"
            if exit_level is None:
                if rec.get("tp") is not None:
                    exit_level = float(rec["tp"])
                else:
                    m2 = re.search(r"FIXED TP[^@]*@\s*[^\d]*([\d,]+\.?\d*)", trig)
                    exit_level = float(m2.group(1).replace(",", "")) if m2 else 0.0

    return entry_type, float(entry_price or 0), exit_rule, float(exit_level or 0)


class _RecommendationsBody:
    """Renders an aligned recommendations table with a dim reason line under each row."""

    def __init__(self, recs, cur, box_style, tree_prefix, has_header_divider):
        self.recs = recs
        self.cur = cur
        self.box_style = box_style
        self.tree_prefix = tree_prefix
        self.has_header_divider = has_header_divider

    def __rich_console__(self, console, options):
        ultra_narrow = options.max_width < 95
        overflow_mode = "ellipsis" if self.has_header_divider else "crop"
        table = Table(
            box=self.box_style,
            expand=True,
            show_edge=False,
            pad_edge=False,
            padding=(0, 1, 0, 0) if ultra_narrow else (0, 1),
            header_style="bold cyan",
        )
        table.add_column("#", justify="right", no_wrap=True, style="dim")
        table.add_column("Act" if ultra_narrow else "Action", no_wrap=True)
        table.add_column("Symbol", no_wrap=True, overflow=overflow_mode)
        table.add_column("Qty", justify="right", no_wrap=True)
        table.add_column("Entry", no_wrap=True, overflow=overflow_mode)
        table.add_column("Exit" if ultra_narrow else "Exit Rule", no_wrap=True, overflow=overflow_mode)
        table.add_column("SL" if ultra_narrow else "Stop Loss", justify="right", no_wrap=True)
        table.add_column("Scr" if ultra_narrow else "Score", justify="right", no_wrap=True)

        for idx, rec in enumerate(self.recs, start=1):
            action = rec.get("action", "")
            act_style = "bold green" if action == "BUY" else "bold red" if action == "SELL" else "yellow"
            entry_type, entry_price, exit_rule, exit_level = _parse_legacy_trigger(rec)
            if exit_rule == "TRAIL":
                exit_level = rec.get("trailing_stop_activation", exit_level)
            else:
                exit_level = rec.get("take_profit", exit_level)

            if ultra_narrow:
                e_lbl = "LMT" if entry_type == "LIMIT" else "MKT"
                entry_str = f"{e_lbl} {self.cur}{entry_price:,.2f}"
                if exit_rule == "TRAIL":
                    op = ">" if action == "BUY" else "<"
                    exit_str = f"TRL{op}{_fmt_inr(exit_level, self.cur)}"
                    exit_style = "cyan"
                else:
                    exit_str = f"TP {_fmt_inr(exit_level, self.cur)}"
                    exit_style = "yellow"
            else:
                entry_str = f"{entry_type} @ {self.cur}{entry_price:,.2f}"
                if exit_rule == "TRAIL":
                    op = ">" if action == "BUY" else "<"
                    exit_str = f"TRAIL arms {op} {_fmt_inr(exit_level, self.cur)}"
                    exit_style = "cyan"
                else:
                    exit_str = f"FIXED TP {_fmt_inr(exit_level, self.cur)}"
                    exit_style = "yellow"

            sl_raw = rec.get("stop_loss", rec.get("sl"))
            sl_val = float(sl_raw) if sl_raw is not None else None
            strength = float(rec.get("strength", rec.get("score", 0)) or 0)

            table.add_row(
                str(idx),
                Text(action, style=act_style),
                Text(str(rec.get("symbol", "")), style="bold white"),
                f"{int(rec.get('qty', 0)):,}",
                entry_str,
                Text(exit_str, style=exit_style),
                Text(_fmt_inr(sl_val, self.cur) if sl_val is not None else "N/A", style="red"),
                Text(f"{strength * 100:.1f}%", style="bold"),
            )

        lines = console.render_lines(table, options, pad=False, new_lines=False)
        header_lines = 2 if self.has_header_divider else 1

        for line in lines[:header_lines]:
            yield from line
            yield Segment.line()

        if not self.has_header_divider and lines:
            yield Segment("-" * max(10, options.max_width), style=console.get_style("dim"))
            yield Segment.line()

        data_lines = lines[header_lines:]
        for idx, line in enumerate(data_lines):
            yield from line
            yield Segment.line()
            if idx < len(self.recs):
                reason = self.recs[idx].get("reason", "")
                if reason:
                    sub = Text(f"   {self.tree_prefix}{reason}", style="dim")
                    yield from console.render(sub, options)


class BloombergTerminal:
    def __init__(self, console=None, width=None):
        self.c = {
            'bg': '\033[48;2;13;17;23m',
            'p': '\033[38;2;248;248;242m',
            'h': '\033[38;2;0;255;255m',
            's': '\033[38;2;0;255;0m',
            'd': '\033[38;2;255;0;0m',
            'w': '\033[38;2;255;255;0m',
            'a': '\033[38;2;255;0;255m',
            'g': '\033[38;2;211;211;211m',
            'r': '\033[0m',
        }
        self._custom_console = console
        self._width = width

    def _make_console(self, ascii_only=False):
        if self._custom_console is not None and not ascii_only:
            return self._custom_console
        kwargs = {}
        if self._width is not None:
            kwargs["width"] = self._width
        return Console(**kwargs)

    def clear(self):
        console = self._make_console()
        if console.is_terminal:
            os.system('cls' if os.name == 'nt' else 'clear')

    def _tag_style(self, tag_name):
        upper = str(tag_name).upper()
        if upper == "LIVE" or "MARKET OPEN" in upper or upper == "OPEN":
            return "bold green"
        if "PRE-OPEN" in upper:
            return "bold cyan"
        if "CLOSED" in upper:
            return "bold yellow"
        if "HIGH" in upper:
            return "bold red"
        if "LOW" in upper:
            return "green"
        if "TREND" in upper:
            return "bold cyan"
        if "RANG" in upper:
            return "yellow"
        return "white"

    def _layout_row(self, panels, wide):
        if not panels:
            return Text("")
        if wide and len(panels) > 1:
            grid = Table.grid(expand=True, padding=(0, 1, 0, 0))
            for _ in panels:
                grid.add_column(ratio=1)
            grid.add_row(*panels)
            return grid
        return Group(*panels)

    def _build_renderables(self, data, console, force_ascii=False):
        unicode_ok = (not force_ascii) and _supports_unicode(console)
        panel_box = box.ROUNDED if unicode_ok else box.ASCII
        banner_box = box.DOUBLE if unicode_ok else box.ASCII2
        table_box = box.SIMPLE_HEAD if unicode_ok else None
        has_header_divider = unicode_ok
        cur = "₹" if unicode_ok else "Rs."
        funded_mark = "●" if unicode_ok else "*"
        bar_on, bar_off = ("█", "░") if unicode_ok else ("#", "-")
        tree_prefix = "└─ " if unicode_ok else "\\-- "

        wide = console.width >= 120
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        tags = data.get("tags", [])

        # ---- a) BANNER ----
        tag_text = Text()
        for idx, tag_item in enumerate(tags):
            tag_label = tag_item[0] if isinstance(tag_item, (list, tuple)) else str(tag_item)
            if idx > 0:
                tag_text.append(" ")
            tag_text.append(f"[{tag_label}]", style=self._tag_style(tag_label))

        banner_grid = Table.grid(expand=True)
        banner_grid.add_column(justify="left", ratio=2)
        banner_grid.add_column(justify="right", ratio=1)

        data_as_of = data.get("data_as_of")
        is_stale = bool(data.get("is_stale", False))

        title_block = Text()
        title_block.append("HYBRID STOCK PREDICTION MODEL\n", style="bold cyan")
        title_block.append("AI-Powered Valuation & Trading Signal Terminal", style="dim")
        if data_as_of:
            title_block.append(f"\nPrices as of {data_as_of} close", style="dim")
        if is_stale:
            title_block.append("  [STALE DATA - run import_data.py]", style="bold yellow")

        meta_block = Text()
        meta_block.append(f"Generated: {now_str}\n", style="dim")
        meta_block.append_text(tag_text)

        banner_grid.add_row(title_block, meta_block)
        banner_panel = Panel(banner_grid, box=banner_box, border_style="cyan", padding=(0, 1))

        # ---- b) MARKET STATUS & PORTFOLIO ----
        vix = data.get("vix")
        breadth = data.get("breadth")
        dcf_have = int(data.get("dcf_coverage", 0) or 0)
        dcf_total = int(data.get("dcf_total", 0) or 0)
        universe_size = int(data.get("universe_size", dcf_total) or 0)
        scanned_count = int(data.get("scanned_count", len(data.get("indicators", []))) or 0)

        trend_str = "N/A"
        vol_str = "N/A"
        for tag_item in tags:
            label = str(tag_item[0] if isinstance(tag_item, (list, tuple)) else tag_item).upper()
            if "TREND" in label or "RANG" in label:
                trend_str = label
            elif "VOL" in label:
                vol_str = label

        vix_val = float(vix) if isinstance(vix, (int, float)) else None
        vix_style = "bold red" if vix_val is not None and vix_val > 18 else "yellow" if vix_val is not None and vix_val > 15 else "dim"
        breadth_val = float(breadth) if isinstance(breadth, (int, float)) else None
        breadth_style = "green" if breadth_val is not None and breadth_val >= 60 else "yellow" if breadth_val is not None and breadth_val >= 40 else "dim"

        mkt_tbl = Table.grid(expand=True, padding=(0, 1))
        mkt_tbl.add_column(style="dim", no_wrap=True)
        mkt_tbl.add_column(justify="right")

        mkt_tbl.add_row("India VIX", Text(f"{vix_val:.1f}" if vix_val is not None else "Unavailable", style=vix_style))
        breadth_cell = Text()
        if breadth_val is None:
            breadth_cell.append("Unavailable", style="dim")
        else:
            breadth_cell.append_text(_bar_text(breadth_val, 14, bar_on, bar_off, breadth_style))
            breadth_cell.append(f" {breadth_val:.1f}%", style=breadth_style)
        mkt_tbl.add_row("Market Breadth", breadth_cell)
        mkt_tbl.add_row("Trend", Text(trend_str, style=self._tag_style(trend_str)))
        mkt_tbl.add_row("Volatility", Text(vol_str, style=self._tag_style(vol_str)))

        cov_pct = (dcf_have / dcf_total * 100.0) if dcf_total > 0 else 0.0
        cov_style = "green" if cov_pct >= 70 else "yellow" if cov_pct >= 30 else "red"
        fund_avail = int(data.get("fundamentals_available", dcf_have) or 0)
        dcf_comp_total = int(data.get("dcf_computed", 0) or 0)
        mkt_tbl.add_row(
            "Fundamentals data",
            Text(f"{fund_avail:,} / {dcf_total:,} ({cov_pct:.2f}%)", style=cov_style),
        )
        mkt_tbl.add_row("DCF computed", f"{dcf_comp_total:,} / {scanned_count:,} stocks")
        mkt_tbl.add_row("Stocks Scanned", f"{scanned_count:,} / {universe_size:,}")

        market_panel = Panel(
            mkt_tbl,
            title="[bold cyan]MARKET STATUS[/bold cyan]",
            box=panel_box,
            border_style="cyan",
            padding=(0, 1),
        )

        capital = float(data.get("capital", 0) or 0)
        long_dep = float(data.get("long_deployed", data.get("deployed", 0)) or 0)
        short_dep = float(data.get("short_deployed", 0) or 0)
        total_dep = long_dep + short_dep
        remaining = float(data.get("remaining", max(0.0, capital - total_dep)) or 0)
        dep_pct = (total_dep / capital * 100.0) if capital > 0 else 0.0
        long_n = len(data.get("positions", []))
        short_n = len(data.get("short_positions", []))

        port_tbl = Table.grid(expand=True, padding=(0, 1))
        port_tbl.add_column(style="dim", no_wrap=True)
        port_tbl.add_column(justify="right")
        port_tbl.add_row("Capital", Text(_fmt_inr(capital, cur), style="bold white"))
        port_tbl.add_row("Long Deployed", Text(_fmt_inr(long_dep, cur), style="green"))
        port_tbl.add_row("Short Deployed", Text(_fmt_inr(short_dep, cur), style="red"))

        dep_cell = Text()
        dep_cell.append_text(_bar_text(dep_pct, 12, bar_on, bar_off, "cyan"))
        dep_cell.append(f" {_fmt_inr(total_dep, cur)} ({dep_pct:.1f}%)", style="bold cyan")
        port_tbl.add_row("Total Deployed", dep_cell)
        port_tbl.add_row("Remaining", Text(_fmt_inr(remaining, cur), style="green" if remaining > 0 else "dim"))
        port_tbl.add_row(
            "Positions",
            Text.assemble((f"{long_n} Longs", "green"), (" | ", "dim"), (f"{short_n} Shorts", "red")),
        )

        portfolio_panel = Panel(
            port_tbl,
            title="[bold cyan]PORTFOLIO[/bold cyan]",
            box=panel_box,
            border_style="cyan",
            padding=(0, 1),
        )

        top_row = self._layout_row([market_panel, portfolio_panel], wide)

        # ---- c) TOP 10 TRADE RECOMMENDATIONS ----
        recs = data.get("recs", [])[:10]
        if recs:
            rec_body = _RecommendationsBody(recs, cur, table_box, tree_prefix, has_header_divider)
        else:
            rec_body = Text("No high-probability setups found. Capital protected.", style="yellow")

        recs_panel = Panel(
            rec_body,
            title="[bold cyan]TOP 10 TRADE RECOMMENDATIONS[/bold cyan]",
            box=panel_box,
            border_style="cyan",
            padding=(0, 1),
        )

        # ---- d) OPEN POSITIONS ----
        all_positions = (
            [dict(p, type="LONG") for p in data.get("positions", [])]
            + [dict(p, type="SHORT") for p in data.get("short_positions", [])]
        )
        all_positions.sort(key=lambda p: p.get("alloc", 0), reverse=True)
        total_positions = len(all_positions)
        shown_pos = all_positions[:10]

        if shown_pos:
            pos_tbl = Table(
                box=table_box,
                expand=True,
                show_edge=False,
                pad_edge=False,
                padding=(0, 1),
                header_style="bold cyan",
            )
            pos_tbl.add_column("Symbol", no_wrap=True)
            pos_tbl.add_column("Side", no_wrap=True)
            pos_tbl.add_column("Qty", justify="right", no_wrap=True)
            pos_tbl.add_column("CMP", justify="right", no_wrap=True)
            pos_tbl.add_column("Allocation", justify="right", no_wrap=True)
            pos_tbl.add_column("% of Capital", justify="right", no_wrap=True)

            for pos in shown_pos:
                side = pos.get("type", "LONG")
                side_style = "bold green" if side == "LONG" else "bold red"
                entry_p = float(pos.get("cmp", pos.get("entry", 0)) or 0)
                alloc_val = float(pos.get("alloc", 0) or 0)
                alloc_pct = (alloc_val / capital * 100.0) if capital > 0 else 0.0
                pos_tbl.add_row(
                    Text(str(pos.get("symbol", "")), style="bold white"),
                    Text(side, style=side_style),
                    f"{int(pos.get('qty', 0)):,}",
                    _fmt_inr(entry_p, cur),
                    _fmt_inr(alloc_val, cur),
                    f"{alloc_pct:.2f}%",
                )

            pos_parts = [pos_tbl]
            if total_positions > 10:
                pos_parts.append(
                    Text(
                        f"+{total_positions - 10} more ({long_n} long / {short_n} short)",
                        style="dim",
                    )
                )
            else:
                pos_parts.append(Text(f"{long_n} long / {short_n} short total", style="dim"))
            pos_body = Group(*pos_parts)
        else:
            pos_body = Text("No positions met strict risk thresholds.", style="yellow")

        positions_panel = Panel(
            pos_body,
            title=f"[bold cyan]OPEN POSITIONS[/bold cyan] [dim](top {min(10, total_positions)} of {total_positions})[/dim]",
            box=panel_box,
            border_style="cyan",
            padding=(0, 1),
        )

        # ---- e) THREE VALUATION BUCKETS ----
        wide_buckets = console.width >= 150

        def _bucket_panel(title, items, border_style):
            total_n = len(items)
            shown = items[:8]
            comp_cnt = sum(
                1 for s in items
                if s.get("dcf_state") in ("computed", "negative_equity")
                or ("dcf_state" not in s and (s.get("dcf_applicable") if "dcf_applicable" in s else (s.get("margin_of_safety") is not None)))
            )
            na_cnt = total_n - comp_cnt
            if not shown:
                body = Text("No setups currently active.", style="dim")
            else:
                tbl = Table(
                    box=table_box,
                    expand=True,
                    show_edge=False,
                    pad_edge=False,
                    padding=(0, 1, 0, 0),
                    header_style="bold cyan",
                )
                tbl.add_column("Symbol", min_width=13, no_wrap=True, overflow="ignore")
                tbl.add_column("Price", justify="right", no_wrap=True, overflow="ignore")
                tbl.add_column("Score", justify="right", min_width=5, no_wrap=True, overflow="ignore")
                tbl.add_column("DCF%", justify="right", no_wrap=True, overflow="ignore")
                tbl.add_column(funded_mark, justify="center", min_width=1, no_wrap=True)

                for sig in shown:
                    act = sig.get("action", "HOLD")
                    sym_style = "green" if act == "BUY" else "red" if act == "SELL" else "yellow"
                    raw_price = sig.get("price", sig.get("target"))
                    price_val = float(raw_price) if raw_price is not None else float("nan")
                    price_cell = Text("N/A", style="dim") if math.isnan(price_val) else _fmt_inr(price_val, cur)
                    score_val = float(sig.get("strength", sig.get("score", 0)) or 0)

                    d_state = sig.get("dcf_state")
                    dcf_ok = sig.get("dcf_applicable") if "dcf_applicable" in sig else (sig.get("margin_of_safety") is not None)
                    upside = sig.get("upside_to_dcf") if "upside_to_dcf" in sig else sig.get("margin_of_safety")
                    if d_state == "negative_equity":
                        dcf_cell = Text("neg. equity", style="dim red")
                    elif not dcf_ok or upside is None or (isinstance(upside, float) and math.isnan(upside)):
                        dcf_cell = Text("n/a", style="dim")
                    else:
                        dcf_pct = float(upside) * 100.0
                        dcf_style = "green" if dcf_pct > 0 else "red" if dcf_pct < 0 else "dim"
                        dcf_cell = Text(f"{dcf_pct:+.1f}%", style=dcf_style)

                    f_cell = Text(funded_mark, style="bold green") if sig.get("funded") else Text("")
                    tbl.add_row(
                        Text(str(sig.get("symbol", "")), style=sym_style),
                        price_cell,
                        f"{score_val * 100:.1f}%",
                        dcf_cell,
                        f_cell,
                    )
                body = tbl

            if title == "FAIR VALUE":
                meta_txt = f"showing {len(shown)} of {total_n}, DCF computed: {comp_cnt}, no DCF: {na_cnt}"
            elif na_cnt > 0:
                meta_txt = f"showing {len(shown)} of {total_n}, {na_cnt} DCF n/a"
            else:
                meta_txt = f"showing {len(shown)} of {total_n}"

            return Panel(
                body,
                title=f"[bold {border_style}]{title}[/bold {border_style}] [dim]({meta_txt})[/dim]",
                box=panel_box,
                border_style=border_style,
                padding=(0, 1),
            )

        undervalued_p = _bucket_panel("UNDERVALUED", data.get("undervalued_signals", []), "green")
        fair_p = _bucket_panel("FAIR VALUE", data.get("fair_value_signals", []), "yellow")
        overvalued_p = _bucket_panel("OVERVALUED", data.get("overvalued_signals", []), "red")
        buckets_legend = Text.assemble(
            (" ", ""),
            (funded_mark, "bold green"),
            (" = funded | unfunded = position cap or capital exhausted   ", "dim"),
            ("Symbol colour: ", "dim"),
            ("green=BUY", "green"),
            (" / ", "dim"),
            ("red=SELL", "red"),
        )
        buckets_row = Group(self._layout_row([undervalued_p, fair_p, overvalued_p], wide_buckets), buckets_legend)

        # ---- f) INDICATOR SNAPSHOT & VOLUME PULSE ----
        top_ind = sorted(data.get("indicators", []), key=lambda x: x.get("conf", 0), reverse=True)[:10]
        if top_ind:
            ind_tbl = Table(
                box=table_box,
                expand=True,
                show_edge=False,
                pad_edge=False,
                padding=(0, 1),
                header_style="bold cyan",
            )
            ind_tbl.add_column("Symbol", no_wrap=True)
            ind_tbl.add_column("RSI", justify="right", no_wrap=True)
            ind_tbl.add_column("ML", no_wrap=True)
            ind_tbl.add_column("Conf%", justify="right", no_wrap=True)
            ind_tbl.add_column("Smart Money", no_wrap=True)

            for ind in top_ind:
                rsi = float(ind.get("rsi", 50) or 50)
                rsi_style = "green" if rsi < 30 else "red" if rsi > 70 else "white"
                ml_dir = str(ind.get("dir", "NEUTRAL"))
                ml_style = "green" if ml_dir == "UP" else "red" if ml_dir == "DOWN" else "yellow"
                conf = float(ind.get("conf", 0) or 0) * 100.0
                sm = str(ind.get("sm", "Neutral"))
                sm_style = "green" if sm == "Accumulation" else "red" if sm == "Distribution" else "dim"
                ind_tbl.add_row(
                    str(ind.get("symbol", "")),
                    Text(f"{rsi:.1f}", style=rsi_style),
                    Text(ml_dir, style=ml_style),
                    f"{conf:.1f}%",
                    Text(sm, style=sm_style),
                )
            ind_body = ind_tbl
        else:
            ind_body = Text("No indicator data available.", style="dim")

        ind_panel = Panel(
            ind_body,
            title=f"[bold cyan]INDICATOR SNAPSHOT[/bold cyan] [dim](top {len(top_ind)} by ML conf)[/dim]",
            box=panel_box,
            border_style="cyan",
            padding=(0, 1),
        )

        top_vol = sorted(data.get("volume_pulse", []), key=lambda x: x.get("rvol") if x.get("rvol") is not None else -1, reverse=True)[:10]
        if top_vol:
            max_rvol = max((float(v["rvol"]) for v in top_vol if v.get("rvol") is not None), default=1.0)
            if max_rvol <= 0:
                max_rvol = 1.0

            vol_tbl = Table(
                box=table_box,
                expand=True,
                show_edge=False,
                pad_edge=False,
                padding=(0, 1),
                header_style="bold cyan",
            )
            vol_tbl.add_column("Symbol", no_wrap=True)
            vol_tbl.add_column("Volume", justify="right", no_wrap=True)
            vol_tbl.add_column("RVOL", justify="right", no_wrap=True)
            vol_tbl.add_column("Bar", no_wrap=True)
            vol_tbl.add_column("Status", no_wrap=True)

            for v in top_vol:
                rvol = float(v["rvol"]) if v.get("rvol") is not None else None
                status = str(v.get("status", "Unavailable"))
                price_up = v.get("price_up")
                pct_bar = min(100.0, max(10.0, (rvol / max_rvol) * 100.0)) if rvol is not None else 0

                if status == "High Volume" and price_up is True:
                    b_style = "green"
                    s_label = "High (UP)"
                elif status == "High Volume" and price_up is False:
                    b_style = "red"
                    s_label = "High (DOWN)"
                elif status == "High Volume":
                    b_style = "yellow"
                    s_label = "High"
                elif status == "Low Volume":
                    b_style = "dim"
                    s_label = "Low"
                else:
                    b_style = "dim"
                    s_label = "Normal"

                vol_tbl.add_row(
                    str(v.get("symbol", "")),
                    f"{v.get('volume'):,}" if v.get("volume") is not None else "N/A",
                    f"{rvol:.1f}x" if rvol is not None else "N/A",
                    _bar_text(pct_bar, 10, bar_on, bar_off, b_style),
                    Text(s_label, style=b_style),
                )
            vol_body = vol_tbl
        else:
            vol_body = Text("No volume pulse data available.", style="dim")

        vol_panel = Panel(
            vol_body,
            title=f"[bold cyan]VOLUME PULSE[/bold cyan] [dim](top {len(top_vol)} by RVOL)[/dim]",
            box=panel_box,
            border_style="cyan",
            padding=(0, 1),
        )

        analytics_row = self._layout_row([ind_panel, vol_panel], wide)

        # ---- g) RISK PANEL ----
        edge_score = float(data.get("edge_score", 0) or 0)
        max_risk = float(data.get("max_risk", 2.0) or 2.0)
        div_pct = float(data.get("diversification", 0) or 0)

        edge_txt = Text()
        edge_txt.append("Edge Score: ", style="dim")
        edge_txt.append_text(_bar_text(edge_score, 10, bar_on, bar_off, "magenta"))
        edge_txt.append(f" {edge_score:.0f}%", style="bold magenta")

        max_risk_txt = Text.assemble(("Max Risk/Trade: ", "dim"), (f"{max_risk:.1f}%", "bold white"))
        pos_cnt_txt = Text.assemble(("Positions: ", "dim"), (f"{long_n} Longs", "green"), (" | ", "dim"), (f"{short_n} Shorts", "red"))
        long_exp_pct = (long_dep / capital * 100.0) if capital > 0 else 0.0
        short_exp_pct = (short_dep / capital * 100.0) if capital > 0 else 0.0
        cash_exp_pct = (remaining / capital * 100.0) if capital > 0 else 0.0
        cov_txt = Text.assemble(
            ("Exposure: ", "dim"),
            (f"Long {long_exp_pct:.1f}%", "green"),
            (" | ", "dim"),
            (f"Short {short_exp_pct:.1f}%", "red"),
            (" | ", "dim"),
            (f"Cash {cash_exp_pct:.1f}%", "cyan"),
        )

        if console.width >= 133:
            risk_grid = Table.grid(expand=True, padding=(0, 2))
            risk_grid.add_column(no_wrap=True)
            risk_grid.add_column(no_wrap=True)
            risk_grid.add_column(no_wrap=True)
            risk_grid.add_column(justify="right", no_wrap=True)
            risk_grid.add_row(edge_txt, max_risk_txt, pos_cnt_txt, cov_txt)
        elif console.width >= 95:
            risk_grid = Table.grid(expand=True, padding=(0, 2))
            risk_grid.add_column(ratio=1, no_wrap=True)
            risk_grid.add_column(justify="right", ratio=1, no_wrap=True)
            risk_grid.add_row(edge_txt, max_risk_txt)
            risk_grid.add_row(pos_cnt_txt, cov_txt)
        else:
            risk_grid = Table.grid(expand=True)
            risk_grid.add_column(no_wrap=True)
            risk_grid.add_row(edge_txt)
            risk_grid.add_row(max_risk_txt)
            risk_grid.add_row(pos_cnt_txt)
            risk_grid.add_row(cov_txt)

        risk_panel = Panel(
            risk_grid,
            title="[bold cyan]RISK[/bold cyan]",
            box=panel_box,
            border_style="cyan",
            padding=(0, 1),
        )

        # ---- h) FOOTER ----
        scan_secs = data.get("scan_seconds")
        scan_str = f"{float(scan_secs):.2f}s" if scan_secs is not None else "N/A"
        footer = Text(
            f"Scan Time: {scan_str}  |  Generated: {now_str}  |  Educational project - not investment advice",
            style="dim",
            justify="center",
        )

        return Group(
            banner_panel,
            top_row,
            recs_panel,
            positions_panel,
            buckets_row,
            analytics_row,
            risk_panel,
            footer,
        )

    def render(self, data):
        self.clear()
        console = self._make_console()
        try:
            renderable = self._build_renderables(data, console, force_ascii=False)
            console.print(renderable)
        except UnicodeEncodeError:
            renderable = self._build_renderables(data, console, force_ascii=True)
            console.print(renderable)
