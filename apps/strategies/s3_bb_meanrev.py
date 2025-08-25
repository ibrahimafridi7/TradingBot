"""
Strategy 3: Bollinger Mean Reversion + RSI Divergence
Entry Long: Price < Lower Band AND RSI < 30
Entry Short: Price > Upper Band AND RSI > 70
Stop Loss: Beyond band + 0.5x ATR
Take Profit: Middle band or 2x risk distance
"""

from datetime import datetime
from typing import Dict, List

import numpy as np
import pandas as pd

from base import BaseStrategy, Signal


class BollingerMeanRevStrategy(BaseStrategy):
    """Bollinger Bands mean reversion strategy"""
    
    def __init__(self, config: Dict = None):
        default_config = {
            'bb_period': 20,
            'bb_std': 2.0,
            'rsi_period': 14,
            'rsi_oversold': 30,
            'rsi_overbought': 70,
            'atr_stop_multiplier': 0.5,
            'min_confidence': 0.6
        }
        
        if config:
            default_config.update(config)
        
        super().__init__("BB_MEANREV", default_config)
    
    def generate_signals(self, df: pd.DataFrame) -> List[Signal]:
        """Generate mean reversion signals"""
        
        if len(df) < 50:
            return []
        
        df = self._add_required_indicators(df)
        signals = []
        
        for i in range(len(df) - 10, len(df)):
            if i < 1:
                continue
            
            current_bar = df.iloc[i]
            
            if pd.isna([current_bar['bb_upper'], current_bar['bb_lower'], 
                       current_bar['rsi'], current_bar['atr']]).any():
                continue
            
            # Long signal (oversold)
            if (current_bar['close'] < current_bar['bb_lower'] and 
                current_bar['rsi'] < self.config['rsi_oversold']):
                
                signal = self._create_meanrev_signal(current_bar, 'long',
                                                   df.iloc[i]['symbol'] if 'symbol' in df.columns else 'BTC/USDT')
                if signal:
                    signals.append(signal)
            
            # Short signal (overbought)
            elif (current_bar['close'] > current_bar['bb_upper'] and 
                  current_bar['rsi'] > self.config['rsi_overbought']):
                
                signal = self._create_meanrev_signal(current_bar, 'short',
                                                   df.iloc[i]['symbol'] if 'symbol' in df.columns else 'BTC/USDT')
                if signal:
                    signals.append(signal)
        
        return signals
    
    def _add_required_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add Bollinger Bands and RSI"""
        
        # Bollinger Bands
        if 'bb_upper' not in df.columns:
            sma = df['close'].rolling(self.config['bb_period']).mean()
            std = df['close'].rolling(self.config['bb_period']).std()
            df['bb_upper'] = sma + (std * self.config['bb_std'])
            df['bb_middle'] = sma
            df['bb_lower'] = sma - (std * self.config['bb_std'])
        
        # RSI
        if 'rsi' not in df.columns:
            delta = df['close'].diff()
            gain = (delta.where(delta > 0, 0)).rolling(window=self.config['rsi_period']).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(window=self.config['rsi_period']).mean()
            rs = gain / loss
            df['rsi'] = 100 - (100 / (1 + rs))
        
        # ATR
        if 'atr' not in df.columns:
            high_low = df['high'] - df['low']
            high_close = np.abs(df['high'] - df['close'].shift())
            low_close = np.abs(df['low'] - df['close'].shift())
            ranges = pd.concat([high_low, high_close, low_close], axis=1)
            true_range = ranges.max(axis=1)
            df['atr'] = true_range.rolling(14).mean()
        
        return df
    
    def _create_meanrev_signal(self, bar: pd.Series, side: str, symbol: str) -> Signal:
        """Create mean reversion signal"""
        
        entry_price = bar['close']
        atr = bar['atr']
        
        if side == 'long':
            stop_loss = bar['bb_lower'] - (atr * self.config['atr_stop_multiplier'])
            take_profit = bar['bb_middle']  # Target middle band
        else:
            stop_loss = bar['bb_upper'] + (atr * self.config['atr_stop_multiplier'])
            take_profit = bar['bb_middle']  # Target middle band
        
        # Ensure 1:2 R:R ratio
        if side == 'long':
            risk = entry_price - stop_loss
            if (take_profit - entry_price) < (risk * self.RISK_REWARD_RATIO):
                take_profit = entry_price + (risk * self.RISK_REWARD_RATIO)
        else:
            risk = stop_loss - entry_price
            if (entry_price - take_profit) < (risk * self.RISK_REWARD_RATIO):
                take_profit = entry_price - (risk * self.RISK_REWARD_RATIO)
        
        # Calculate confidence
        if side == 'long':
            bb_position = (bar['close'] - bar['bb_lower']) / (bar['bb_upper'] - bar['bb_lower'])
            rsi_strength = (30 - bar['rsi']) / 30
        else:
            bb_position = (bar['bb_upper'] - bar['close']) / (bar['bb_upper'] - bar['bb_lower'])
            rsi_strength = (bar['rsi'] - 70) / 30
        
        confidence = (bb_position + max(0, rsi_strength)) / 2
        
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
                'bb_upper': bar['bb_upper'],
                'bb_middle': bar['bb_middle'],
                'bb_lower': bar['bb_lower'],
                'rsi': bar['rsi'],
                'atr': atr
            }
        )