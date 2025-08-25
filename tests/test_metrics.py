"""
Test metrics and backtesting functionality
"""

import pytest
from datetime import datetime, timedelta

from apps.strategies.metrics import BacktestEngine
from apps.strategies.base import Signal, StrategyMetrics


def test_backtest_engine():
    """Test backtest engine basic functionality"""
    
    engine = BacktestEngine()
    
    # Test position size calculation
    signal = Signal(
        timestamp=datetime.utcnow(),
        symbol='BTC/USDT',
        signal_type='entry_long',
        price=50000.0,
        confidence=0.8,
        stop_loss=49000.0,
        take_profit=52000.0
    )
    
    position_size = engine._calculate_position_size(signal, 10000.0)
    
    # Should calculate based on 0.5% risk
    # Risk = $1000, Capital = $10000, Risk% = 0.5% = $50
    # Position size = $50 / $1000 = 0.05 BTC
    expected_size = 0.05
    assert abs(position_size - expected_size) < 0.001


def test_strategy_metrics():
    """Test strategy metrics calculation"""
    
    # Create sample trades
    trades = [
        {'pnl': 100, 'entry_price': 50000, 'side': 'long'},
        {'pnl': -50, 'entry_price': 50000, 'side': 'long'},
        {'pnl': 200, 'entry_price': 50000, 'side': 'short'},
        {'pnl': -25, 'entry_price': 50000, 'side': 'short'},
    ]
    
    metrics = StrategyMetrics.calculate_metrics(trades)
    
    assert metrics['total_trades'] == 4
    assert metrics['winning_trades'] == 2
    assert metrics['losing_trades'] == 2
    assert metrics['win_rate'] == 0.5
    assert metrics['total_pnl'] == 225  # 100 - 50 + 200 - 25


def test_slippage_application():
    """Test slippage application"""
    
    engine = BacktestEngine()
    
    # Test buy order slippage (price goes up)
    original_price = 50000.0
    slipped_price = engine._apply_slippage(original_price, 'entry_long')
    
    assert slipped_price > original_price
    
    # Test sell order slippage (price goes down)
    slipped_price = engine._apply_slippage(original_price, 'entry_short')
    
    assert slipped_price < original_price