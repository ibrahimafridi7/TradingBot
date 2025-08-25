"""
Strategy 2: ATR Breakout + Volatility Filter
Entry: Close > Previous High + ATR_multiplier (configurable)
Filter: Only trade in high volatility regimes
Stop Loss: 1x ATR below entry
Take Profit: 2x ATR above entry
"""

from datetime import datetime
from typing import Dict, List

import numpy as np
import pandas as pd

from base import BaseStrategy, Signal


class AtrBreakoutStrategy(BaseStrategy):
    """ATR breakout strategy with volatility filter"""
    
    def __init__(self, config: Dict = None):
        default_config = {
            'atr_period': 14,
            'breakout_multiplier': 1.5,
            'volatility_threshold': 0.02,
            'volatility_lookback': 20,
            'min_confidence': 0.6
        }
        
        if config:
            default_config.update(config)
        
        super().__init__("ATR_BREAKOUT", default_config)
    
    def generate_signals(self, df: pd.DataFrame) -> List[Signal]:
        """Generate breakout signals"""
        
        if len(df) < 50:
            return []
        
        df = self._add_required_indicators(df)
        signals = []
        
        for i in range(len(df) - 10, len(df)):
            if i < self.config['volatility_lookback']:
                continue
            
            current_bar = df.iloc[i]
            
            if pd.isna([current_bar['atr'], current_bar['volatility_regime']]).any():
                continue
            
            # Only trade in high volatility regimes
            if current_bar['volatility_regime'] == 0:
                continue
            
            # Check for breakout
            lookback_high = df.iloc[i-20:i]['high'].max()
            breakout_level = lookback_high + (current_bar['atr'] * self.config['breakout_multiplier'])
            
            if current_bar['close'] > breakout_level:
                signal = self._create_breakout_signal(current_bar, 'long', 
                                                    df.iloc[i]['symbol'] if 'symbol' in df.columns else 'BTC/USDT')
                if signal:
                    signals.append(signal)
        
        return signals
    
    def _add_required_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add ATR and volatility indicators"""
        
        # ATR
        if 'atr' not in df.columns:
            high_low = df['high'] - df['low']
            high_close = np.abs(df['high'] - df['close'].shift())
            low_close = np.abs(df['low'] - df['close'].shift())
            ranges = pd.concat([high_low, high_close, low_close], axis=1)
            true_range = ranges.max(axis=1)
            df['atr'] = true_range.rolling(self.config['atr_period']).mean()
        
        # Volatility regime
        returns = df['close'].pct_change()
        volatility = returns.rolling(self.config['volatility_lookback']).std()
        volatility_ma = volatility.rolling(50).mean()
        df['volatility_regime'] = (volatility > volatility_ma * (1 + self.config['volatility_threshold'])).astype(int)
        
        return df
    
    def _create_breakout_signal(self, bar: pd.Series, side: str, symbol: str) -> Signal:
        """Create breakout signal"""
        
        entry_price = bar['close']
        atr = bar['atr']
        
        stop_loss, take_profit = self.calculate_stop_take_profit(entry_price, side, atr, 1.0)
        
        confidence = min(bar['volatility_regime'] * 0.8 + 0.2, 1.0)
        
        if confidence < self.config['min_confidence']:
            return None
        
        return Signal(
            timestamp=bar['timestamp'] if 'timestamp' in bar else datetime.utcnow(),
            symbol=symbol,
            signal_type=f'entry_{side}',
            price=entry_price,
            confidence=confidence,
            stop_loss=stop_loss,
            take_profit=take_profit,
            metadata={
                'strategy': self.name,
                'atr': atr,
                'volatility_regime': bar['volatility_regime']
            }
        )