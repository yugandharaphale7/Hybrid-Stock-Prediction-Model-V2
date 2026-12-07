class DecisionEngine:
    def generate_signal(self, ml_output, dcf_output, market_regime, smart_money_output, sector_bias=0, volume_output=None):
        score = 0.0
        reasons = []

        ml_dir = ml_output.get("direction", "HOLD")
        ml_conf = float(ml_output.get("confidence", 0) or 0)
        ml_pts = 35 * ml_conf if ml_dir == "UP" else -35 * ml_conf if ml_dir == "DOWN" else 0.0
        score += ml_pts
        reasons.append(f"ML:{ml_dir}({int(ml_conf * 100)}%)")

        dcf_pts = 0.0
        if dcf_output and dcf_output.get("dcf_applicable") and dcf_output.get("status") in {"Undervalued", "Fair Value", "Overvalued"}:
            status = dcf_output["status"]
            dcf_pts = {"Undervalued": 25.0, "Fair Value": 0.0, "Overvalued": -25.0}[status]
            reasons.append(f"DCF:{'Under' if status == 'Undervalued' else 'Over' if status == 'Overvalued' else 'Fair (neutral)'}")
        else:
            reasons.append(f"DCF:{dcf_output.get('status', 'N/A') if dcf_output else 'N/A'}")
        score += dcf_pts

        regime_pts = 0.0
        trend = market_regime.get("trend", "UNAVAILABLE")
        vol = market_regime.get("volatility", "UNAVAILABLE")
        breadth = market_regime.get("breadth")
        if trend == "TRENDING":
            regime_pts += 12
        elif trend == "RANGING":
            regime_pts -= 8
        if vol == "HIGH VOL":
            regime_pts -= 15
        elif vol == "LOW VOL":
            regime_pts += 8
        if isinstance(breadth, (int, float)):
            if breadth > 60:
                regime_pts += 13
            elif breadth < 40:
                regime_pts -= 13
            reasons.append(f"Breadth:{breadth:.0f}%")
        else:
            reasons.append("Breadth:N/A")
        if trend == "UNAVAILABLE" or vol == "UNAVAILABLE":
            reasons.append("Regime:partial")
        score += regime_pts

        sm_pts = 15.0 if smart_money_output == "Accumulation" else -15.0 if smart_money_output == "Distribution" else 0.0
        score += sm_pts
        reasons.append(f"SM:{'Accum' if sm_pts > 0 else 'Distr' if sm_pts < 0 else 'Neutral'}")

        sector_pts = 5.0 if sector_bias > 0 else -5.0 if sector_bias < 0 else 0.0
        score += sector_pts
        if sector_pts:
            reasons.append("Sec:Strong" if sector_pts > 0 else "Sec:Weak")

        volume_pts = float((volume_output or {}).get("volume_score", 0) or 0)
        score += volume_pts
        if volume_output:
            reasons.append(f"Vol:{'Confirm' if volume_pts > 0 else 'Reject' if volume_pts < 0 else volume_output.get('status', 'N/A')}")
        else:
            reasons.append("Vol:N/A")

        strength = min(abs(score) / 100.0, 1.0)
        action = "BUY" if score > 30 else "SELL" if score < -30 else "HOLD"
        rsi = float(ml_output.get("rsi", 50) or 50)
        if action == "BUY":
            timing = "OVERSOLD BUY" if rsi < 30 else "WAIT FOR DIP" if rsi > 65 else "BUY NOW"
        elif action == "SELL":
            timing = "OVERBOUGHT SELL" if rsi > 70 else "WAIT FOR BOUNCE" if rsi < 35 else "SELL NOW"
        else:
            timing = "HOLD"
        return {
            "action": action, "strength": strength, "timing": timing,
            "reason": " | ".join(reasons), "raw_score": score,
            "components": {"ml": ml_pts, "dcf": dcf_pts, "regime": regime_pts, "smart_money": sm_pts, "volume": volume_pts, "sector": sector_pts},
        }
