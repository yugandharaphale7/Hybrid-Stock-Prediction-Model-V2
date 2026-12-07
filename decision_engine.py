class DecisionEngine:
    # Added sector_bias=0 as an OPTIONAL parameter. Defaults to 0 so main.py doesn't crash.
    # Added volume_output=None (M8) as OPTIONAL too, so any older caller that
    # doesn't pass it still works exactly as before.
    def generate_signal(self, ml_output, dcf_output, market_regime, smart_money_output, sector_bias=0, volume_output=None):
        score = 0.0
        reasons = []
        
        # 1. ML Score (Max 35 points)
        ml_dir = ml_output['direction']
        ml_conf = ml_output['confidence']
        ml_pts = 0.0
        if ml_dir == "UP": 
            ml_pts = 35 * ml_conf
            score += ml_pts
            reasons.append(f"ML:UP({int(ml_conf*100)}%)")
        elif ml_dir == "DOWN": 
            ml_pts = -35 * ml_conf
            score += ml_pts
            reasons.append(f"ML:DOWN({int(ml_conf*100)}%)")
        else:
            reasons.append("ML:NEUTRAL")
        
        # 2. DCF Score (Max 25 points)
        dcf_pts = 0.0
        if dcf_output:
            if dcf_output['status'] == "Undervalued": 
                dcf_pts = 25.0; score += dcf_pts; reasons.append("DCF:Under")
            elif dcf_output['status'] == "Fair Value": 
                dcf_pts = 12.0; score += dcf_pts; reasons.append("DCF:Fair")
            elif dcf_output['status'] == "Overvalued": 
                dcf_pts = -25.0; score += dcf_pts; reasons.append("DCF:Over")
        else:
            reasons.append("DCF:N/A")
            
        # 3. Regime Score (Max 25 points)
        trend = market_regime['trend']
        vol = market_regime['volatility']
        breadth = market_regime['breadth']
        
        regime_pts = 0.0
        if trend == "TRENDING": regime_pts += 12; score += 12
        else: regime_pts -= 8; score -= 8 
        
        if vol == "HIGH VOL": regime_pts -= 15; score -= 15 
        else: regime_pts += 8; score += 8
        
        if breadth > 60: regime_pts += 13; score += 13 
        elif breadth < 40: regime_pts -= 13; score -= 13
        reasons.append(f"Breadth:{int(breadth)}%")

        # 4. Smart Money Score (Max 15 points)
        sm_pts = 0.0
        if smart_money_output == "Accumulation":
            sm_pts = 15.0
            score += sm_pts
            reasons.append("SM:Accum")
        elif smart_money_output == "Distribution":
            sm_pts = -15.0
            score += sm_pts
            reasons.append("SM:Distr")
        else:
            reasons.append("SM:Neutral")

        # 5. Sector Rotation (Max ±5 points) - Only triggers if passed
        sector_pts = 0.0
        if sector_bias > 0:
            sector_pts = 5.0
            score += sector_pts
            reasons.append("Sec:Strong")
        elif sector_bias < 0:
            sector_pts = -5.0
            score += sector_pts
            reasons.append("Sec:Weak")

        # 6. Volume Confirmation (M8, Max ±10 points) -- distinct from Smart
        # Money's slow 20-day OBV trend. This checks whether TODAY's volume
        # is unusual and whether it CONFIRMS or REJECTS today's price move.
        volume_pts = 0.0
        if volume_output:
            vscore = volume_output.get('volume_score', 0)
            volume_pts = float(vscore)
            score += vscore
            if vscore > 0:
                reasons.append(f"Vol:Confirm({volume_output.get('rvol', 1.0)}x)")
            elif vscore < 0:
                reasons.append(f"Vol:Reject({volume_output.get('rvol', 1.0)}x)")
            else:
                reasons.append(f"Vol:{volume_output.get('status', 'N/A')}")
        else:
            reasons.append("Vol:N/A")

        strength = min(abs(score) / 100, 1.0)
        
        if score > 30: action = "BUY"
        elif score < -30: action = "SELL"
        else: action = "HOLD"
            
        rsi = ml_output.get('rsi', 50)
        if action == "BUY":
            if rsi < 30: timing = "OVERSOLD BUY"
            elif rsi > 65: timing = "WAIT FOR DIP"
            else: timing = "BUY NOW"
        elif action == "SELL":
            if rsi > 70: timing = "OVERBOUGHT SELL"
            elif rsi < 35: timing = "WAIT FOR BOUNCE"
            else: timing = "SELL NOW"
        else:
            timing = "HOLD"
            
        return {
            'action': action,
            'strength': strength,
            'timing': timing,
            'reason': " | ".join(reasons),
            'raw_score': score,
            'components': {
                'ml': ml_pts,
                'dcf': dcf_pts,
                'regime': regime_pts,
                'smart_money': sm_pts,
                'volume': volume_pts,
                'sector': sector_pts,
            },
        }
