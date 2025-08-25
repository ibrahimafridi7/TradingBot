"""
Test risk management functionality
"""

import pytest
from apps.executor.risk import RiskManager


def test_risk_manager_initialization():
    """Test risk manager initializes with correct parameters"""
    
    risk_manager = RiskManager()
    
    assert risk_manager.RISK_REWARD_RATIO == 2.0  # Hardcoded 1:2
    assert risk_manager.RISK_PER_TRADE_FRAC == 0.005  # 0.5%
    assert risk_manager.MAX_LEVERAGE_CAP == 5.0  # Hard cap


@pytest.mark.asyncio
async def test_position_size_calculation():
    """Test position size calculation enforces risk limits"""
    
    risk_manager = RiskManager()
    
    # Test normal position sizing
    position_size = await risk_manager.calculate_position_size(
        symbol="BTC/USDT",
        entry_price=50000.0,
        stop_loss=49000.0  # $1000 risk distance
    )
    
    # Expected: $1000 equity * 0.005 risk = $5 risk / $1000 distance = 0.005 BTC
    expected_size = 0.005
    assert abs(position_size - expected_size) < 0.0001


def test_leverage_cap_enforcement():
    """Test that leverage cap is enforced"""
    
    risk_manager = RiskManager()
    
    # Test leverage calculation
    leverage = risk_manager.calculate_leverage_suggestion(
        symbol="BTC/USDT",
        entry_price=50000.0,
        stop_distance=1000.0,
        exchange_max_leverage=20.0  # Exchange allows 20x
    )
    
    # Should be capped at MAX_LEVERAGE_CAP (5x)
    assert leverage <= risk_manager.MAX_LEVERAGE_CAP


@pytest.mark.asyncio
async def test_risk_limits_check():
    """Test risk limits checking"""
    
    risk_manager = RiskManager()
    
    # Should pass initially
    assert await risk_manager.check_risk_limits() == True
    
    # Simulate daily loss limit breach
    risk_manager.daily_pnl = -50.0  # Exceeds 3% of $1000
    assert await risk_manager.check_risk_limits() == False


def test_consecutive_losses_tracking():
    """Test consecutive losses tracking"""
    
    risk_manager = RiskManager()
    
    # Record losing trades
    risk_manager.record_trade_result(-10.0)
    risk_manager.record_trade_result(-15.0)
    risk_manager.record_trade_result(-5.0)
    
    assert risk_manager.consecutive_losses == 3
    
    # Winning trade should reset
    risk_manager.record_trade_result(20.0)
    assert risk_manager.consecutive_losses == 0