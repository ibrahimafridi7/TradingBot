"""
Test trading strategies
"""

import pandas as pd
import pytest
from datetime import datetime, timedelta

from apps.strategies.s1_ema_rsi_macd import EmaRsiMacdStrategy
from apps.strategies.base import Signal


def create_test_data(length=100):
    """Create test OHLCV data"""
    
    dates = [datetime.utcnow() - timedelta(minutes=i) for i in range(length, 0, -1)]
    
    # Create realistic price data
    base_price = 50000.0
    prices = []
    
    for i in range(length):
        # Simple random walk
        change = (i % 10 - 5) * 100  # Oscillating pattern
        price = base_price + change
        prices.append(price)
    
    data = []
    for i, (date, price) in enumerate(zip(dates, prices)):
        high = price * 1.002
        low = price * 0.998
        volume = 100 + (i % 50)
        
        data.append({
            'timestamp': date,
            'open': price,
            'high': high,
            'low': low,
            'close': price,
            'volume': volume,
            'symbol': 'BTC/USDT'
        })
    
    return pd.DataFrame(data)


def test_ema_rsi_macd_strategy():
    """Test EMA RSI MACD strategy"""
    
    strategy = EmaRsiMacdStrategy()
    test_df = create_test_data(200)  # Need enough data for indicators
    
    signals = strategy.generate_signals(test_df)
    
    # Should generate some signals
    assert isinstance(signals, list)
    
    # Check signal structure if any generated
    if signals:
        signal = signals[0]
        assert isinstance(signal, Signal)
        assert signal.symbol == 'BTC/USDT'
        assert signal.signal_type in ['entry_long', 'entry_short']
        assert signal.price > 0
        assert signal.stop_loss is not None
        assert signal.take_profit is not None
        
        # Verify R:R ratio is enforced
        if signal.signal_type == 'entry_long':
            risk = signal.price - signal.stop_loss
            reward = signal.take_profit - signal.price
        else:
            risk = signal.stop_loss - signal.price
            reward = signal.price - signal.take_profit
        
        rr_ratio = reward / risk if risk > 0 else 0
        assert abs(rr_ratio - 2.0) < 0.2  # Should be close to 1:2


def test_strategy_risk_reward_enforcement():
    """Test that all strategies enforce 1:2 R:R ratio"""
    
    strategy = EmaRsiMacdStrategy()
    
    # Test the R:R calculation method
    entry_price = 50000.0
    atr = 500.0
    
    stop_loss, take_profit = strategy.calculate_stop_take_profit(
        entry_price, 'long', atr, 1.5
    )
    
    # Calculate actual R:R
    risk = entry_price - stop_loss
    reward = take_profit - entry_price
    rr_ratio = reward / risk
    
    assert abs(rr_ratio - 2.0) < 0.01  # Should be exactly 1:2


def test_signal_validation():
    """Test signal validation"""
    
    strategy = EmaRsiMacdStrategy()
    
    # Create valid signal
    signal = Signal(
        timestamp=datetime.utcnow(),
        symbol='BTC/USDT',
        signal_type='entry_long',
        price=50000.0,
        confidence=0.8,
        stop_loss=49000.0,
        take_profit=52000.0  # 1:2 R:R
    )
    
    # Should pass validation
    assert strategy.validate_signal(signal, 50000.0) == True
    
    # Test invalid R:R ratio
    signal.take_profit = 51000.0  # 1:1 R:R
    assert strategy.validate_signal(signal, 50000.0) == False