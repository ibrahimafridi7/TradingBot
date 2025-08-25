"""
Strategy 1: EMA Cross + RSI + MACD (Trend Following)
Entry conditions:
- Long: EMA9 > EMA21 AND RSI > 55 AND MACD > Signal
- Short: EMA9 < EMA21 AND RSI < 45 AND MACD < Signal
Stop Loss: 1.5x ATR from entry
Take Profit: 3x ATR from entry (maintains 1:2 R:R)
"""

from datetime import datetime
from typing import Dict, List

import numpy as np
import pandas as pd
import structlog

from base import BaseStrategy, Signal

logger = structlog.get_logger(__name__)


class EmaRsiMacdStrategy(BaseStrategy):
    """EMA Cross + RSI + MACD trend following strategy"""
    
    def __init__(self, config: Dict = None):
        default_config = {
            'ema_fast': 9,
            'ema_slow': 21,
            'rsi_period': 14,
            'rsi_entry_long': 55,
            'rsi_entry_short': 45,
            'macd_fast': 12,
            'macd_slow': 26,
            'macd_signal': 9,
            'atr_stop_multiplier': 1.5,
            'min_confidence': 0.6
        }
        
        if config:
            default_config.update(config)
        
        super().__init__("EMA_RSI_MACD", default_config)
    
    def generate_signals(self, df: pd.DataFrame) -> List[Signal]:
        """Generate trading signals based on EMA, RSI, and MACD"""
        
        if len(df) < 50:  # Need sufficient data
            self.logger.warning("Insufficient data for signal generation", records=len(df))
            return []
        
        # Ensure we have required indicators
        df = self._add_required_indicators(df)
        
        signals = []
        
        # Look for signals in the last few bars (avoid look-ahead bias)
        for i in range(len(df) - 10, len(df)):
            if i < 1:  # Need previous bar for comparison
                continue
            
            current_bar = df.iloc[i]
            prev_bar = df.iloc[i-1]
            
            # Skip if any required data is missing
            if pd.isna([current_bar['ema_9'], current_bar['ema_21'], 
                       current_bar['rsi'], current_bar['macd'], 
                       current_bar['macd_signal'], current_bar['atr']]).any():
                continue
            
            # Long signal conditions
            long_conditions = [
                current_bar['ema_9'] > current_bar['ema_21'],  # Uptrend
                current_bar['rsi'] > self.config['rsi_entry_long'],  # Not oversold
                current_bar['macd'] > current_bar['macd_signal'],  # MACD bullish
                prev_bar['macd'] <= prev_bar['macd_signal'],  # MACD just crossed
            ]
            
            # Short signal conditions
            short_conditions = [
                current_bar['ema_9'] < current_bar['ema_21'],  # Downtrend
                current_bar['rsi'] < self.config['rsi_entry_short'],  # Not overbought
                current_bar['macd'] < current_bar['macd_signal'],  # MACD bearish
                prev_bar['macd'] >= prev_bar['macd_signal'],  # MACD just crossed
            ]
            
            # Generate long signal
            if all(long_conditions):
                signal = self._create_long_signal(current_bar, df.iloc[i]['symbol'] if 'symbol' in df.columns else 'BTC/USDT')
                if signal:
                    signals.append(signal)
                    self.logger.info("Long signal generated", 
                                   timestamp=signal.timestamp,
                                   price=signal.price,
                                   confidence=signal.confidence)
            
            # Generate short signal
            elif all(short_conditions):
                signal = self._create_short_signal(current_bar, df.iloc[i]['symbol'] if 'symbol' in df.columns else 'BTC/USDT')
                if signal:
                    signals.append(signal)
                    self.logger.info("Short signal generated", 
                                   timestamp=signal.timestamp,
                                   price=signal.price,
                                   confidence=signal.confidence)
        
        self.logger.info("Signal generation completed", 
                        total_signals=len(signals),
                        strategy=self.name)
        
        return signals
    
    def _add_required_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add required technical indicators"""
        
        # EMA
        if 'ema_9' not in df.columns:
            df['ema_9'] = df['close'].ewm(span=self.config['ema_fast']).mean()
        if 'ema_21' not in df.columns:
            df['ema_21'] = df['close'].ewm(span=self.config['ema_slow']).mean()
        
        # RSI
        if 'rsi' not in df.columns:
            delta = df['close'].diff()
            gain = (delta.where(delta > 0, 0)).rolling(window=self.config['rsi_period']).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(window=self.config['rsi_period']).mean()
            rs = gain / loss
            df['rsi'] = 100 - (100 / (1 + rs))
        
        # MACD
        if 'macd' not in df.columns:
            ema_fast = df['close'].ewm(span=self.config['macd_fast']).mean()
            ema_slow = df['close'].ewm(span=self.config['macd_slow']).mean()
            df['macd'] = ema_fast - ema_slow
            df['macd_signal'] = df['macd'].ewm(span=self.config['macd_signal']).mean()
        
        # ATR
        if 'atr' not in df.columns:
            high_low = df['high'] - df['low']
            high_close = np.abs(df['high'] - df['close'].shift())
            low_close = np.abs(df['low'] - df['close'].shift())
            ranges = pd.concat([high_low, high_close, low_close], axis=1)
            true_range = ranges.max(axis=1)
            df['atr'] = true_range.rolling(14).mean()
        
        return df
    
    def _create_long_signal(self, bar: pd.Series, symbol: str) -> Signal:
        """Create a long entry signal"""
        
        entry_price = bar['close']
        atr = bar['atr']
        
        # Calculate stop loss and take profit (enforces 1:2 R:R)
        stop_loss, take_profit = self.calculate_stop_take_profit(
            entry_price, 'long', atr, self.config['atr_stop_multiplier']
        )
        
        # Calculate confidence based on signal strength
        confidence = self._calculate_confidence(bar, 'long')
        
        if confidence < self.config['min_confidence']:
            return None
        
        return Signal(
            timestamp=bar['timestamp'] if 'timestamp' in bar else datetime.utcnow(),
            symbol=symbol,
            signal_type='entry_long',
            price=entry_price,
            confidence=confidence,
            stop_loss=stop_loss,
            take_profit=take_profit,
            metadata={
                'strategy': self.name,
                'ema_9': bar['ema_9'],
                'ema_21': bar['ema_21'],
                'rsi': bar['rsi'],
                'macd': bar['macd'],
                'macd_signal': bar['macd_signal'],
                'atr': atr,
                'atr_multiplier': self.config['atr_stop_multiplier']
            }
        )
    
    def _create_short_signal(self, bar: pd.Series, symbol: str) -> Signal:
        """Create a short entry signal"""
        
        entry_price = bar['close']
        atr = bar['atr']
        
        # Calculate stop loss and take profit (enforces 1:2 R:R)
        stop_loss, take_profit = self.calculate_stop_take_profit(
            entry_price, 'short', atr, self.config['atr_stop_multiplier']
        )
        
        # Calculate confidence based on signal strength
        confidence = self._calculate_confidence(bar, 'short')
        
        if confidence < self.config['min_confidence']:
            return None
        
        return Signal(
            timestamp=bar['timestamp'] if 'timestamp' in bar else datetime.utcnow(),
            symbol=symbol,
            signal_type='entry_short',
            price=entry_price,
            confidence=confidence,
            stop_loss=stop_loss,
            take_profit=take_profit,
            metadata={
                'strategy': self.name,
                'ema_9': bar['ema_9'],
                'ema_21': bar['ema_21'],
                'rsi': bar['rsi'],
                'macd': bar['macd'],
                'macd_signal': bar['macd_signal'],
                'atr': atr,
                'atr_multiplier': self.config['atr_stop_multiplier']
            }
        )
    
    def _calculate_confidence(self, bar: pd.Series, side: str) -> float:
        """Calculate signal confidence based on indicator alignment"""
        
        confidence_factors = []
        
        # EMA trend strength
        ema_diff = abs(bar['ema_9'] - bar['ema_21']) / bar['close']
        confidence_factors.append(min(ema_diff * 100, 1.0))  # Normalize to 0-1
        
        # RSI position
        if side == 'long':
            rsi_strength = (bar['rsi'] - 50) / 50  # 0-1 for RSI 50-100
        else:
            rsi_strength = (50 - bar['rsi']) / 50  # 0-1 for RSI 0-50
        
        confidence_factors.append(max(0, rsi_strength))
        
        # MACD histogram strength
        macd_histogram = bar['macd'] - bar['macd_signal']
        macd_strength = abs(macd_histogram) / bar['close'] * 1000  # Scale up
        confidence_factors.append(min(macd_strength, 1.0))
        
        # Average confidence
        confidence = np.mean(confidence_factors)
        
        return min(max(confidence, 0.0), 1.0)  # Clamp to 0-1 range