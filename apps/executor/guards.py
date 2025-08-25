"""
Trading Guards - Pre-trade safety checks
"""

import os
from datetime import datetime, timedelta
from typing import Dict

import structlog

logger = structlog.get_logger(__name__)


class TradingGuards:
    """Pre-trade safety checks and guards"""
    
    def __init__(self):
        self.max_spread_bps = float(os.getenv('MAX_SPREAD_BPS', '10'))  # 1 bps
        self.min_book_depth = float(os.getenv('MIN_BOOK_DEPTH', '10000'))  # $10k
        self.max_data_age_minutes = int(os.getenv('MAX_DATA_AGE_MINUTES', '2'))
        
        logger.info("Trading guards initialized",
                   max_spread_bps=self.max_spread_bps,
                   min_book_depth=self.min_book_depth,
                   max_data_age=self.max_data_age_minutes)
    
    async def pre_trade_checks(self) -> bool:
        """Run all pre-trade safety checks"""
        
        checks = [
            await self._check_market_hours(),
            await self._check_data_freshness(),
            await self._check_system_health(),
            await self._check_rate_limits(),
        ]
        
        all_passed = all(checks)
        
        if not all_passed:
            logger.warning("Pre-trade checks failed", 
                         passed=sum(checks), 
                         total=len(checks))
        
        return all_passed
    
    async def _check_market_hours(self) -> bool:
        """Check if markets are open (crypto is 24/7)"""
        return True  # Crypto markets never close
    
    async def _check_data_freshness(self) -> bool:
        """Check if market data is fresh"""
        
        # In a real implementation, check timestamp of latest OHLCV data
        # For now, assume data is fresh
        return True
    
    async def _check_system_health(self) -> bool:
        """Check overall system health"""
        
        # Check critical components
        checks = {
            'database': True,  # Would check DB connection
            'exchange': True,  # Would check exchange connection
            'memory': True,    # Would check memory usage
            'disk': True,      # Would check disk space
        }
        
        all_healthy = all(checks.values())
        
        if not all_healthy:
            logger.error("System health check failed", checks=checks)
        
        return all_healthy
    
    async def _check_rate_limits(self) -> bool:
        """Check if we're within rate limits"""
        
        # In a real implementation, track API call rates
        # For now, assume we're within limits
        return True
    
    def validate_signal(self, signal: Dict, current_price: float) -> bool:
        """Validate individual trading signal"""
        
        # Check signal price vs current price
        price_diff_pct = abs(signal['price'] - current_price) / current_price
        
        if price_diff_pct > 0.01:  # 1% tolerance
            logger.warning("Signal price too far from current",
                         signal_price=signal['price'],
                         current_price=current_price,
                         diff_pct=price_diff_pct)
            return False
        
        # Check stop loss and take profit are set
        if not signal.get('stop_loss') or not signal.get('take_profit'):
            logger.warning("Signal missing SL/TP", signal=signal)
            return False
        
        # Validate R:R ratio (should be 1:2)
        if signal['side'] == 'long':
            risk = signal['price'] - signal['stop_loss']
            reward = signal['take_profit'] - signal['price']
        else:
            risk = signal['stop_loss'] - signal['price']
            reward = signal['price'] - signal['take_profit']
        
        if risk <= 0 or reward <= 0:
            logger.warning("Invalid risk/reward", signal=signal)
            return False
        
        rr_ratio = reward / risk
        if abs(rr_ratio - 2.0) > 0.2:  # 10% tolerance for 1:2 ratio
            logger.warning("R:R ratio not 1:2", expected=2.0, actual=rr_ratio)
            return False
        
        return True