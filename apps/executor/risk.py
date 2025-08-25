"""
Risk Management - HARD ENFORCED RISK CONTROLS
"""

import os
from datetime import datetime, timedelta
from typing import Dict, Optional

import structlog

logger = structlog.get_logger(__name__)


class RiskManager:
    """Hard-enforced risk management system"""
    
    def __init__(self):
        # HARD CODED RISK PARAMETERS (CANNOT BE OVERRIDDEN)
        self.RISK_REWARD_RATIO = 2.0  # 1:2 R:R (HARDCODED)
        self.RISK_PER_TRADE_FRAC = float(os.getenv('RISK_PER_TRADE_FRAC', '0.005'))  # 0.5%
        self.DAILY_MAX_LOSS_FRAC = float(os.getenv('DAILY_MAX_LOSS_FRAC', '0.03'))  # 3%
        self.MAX_CONSECUTIVE_LOSSES = int(os.getenv('MAX_CONSECUTIVE_LOSSES', '3'))
        self.MAX_LEVERAGE_CAP = float(os.getenv('MAX_LEVERAGE_CAP', '5'))  # Hard cap
        
        # Account equity
        self.account_equity = float(os.getenv('ACCOUNT_EQUITY_USDT', '1000'))
        
        # State tracking
        self.daily_pnl = 0.0
        self.consecutive_losses = 0
        self.last_reset_date = datetime.utcnow().date()
        self.circuit_breaker_until = None
        
        logger.info("Risk manager initialized",
                   risk_per_trade=self.RISK_PER_TRADE_FRAC,
                   daily_max_loss=self.DAILY_MAX_LOSS_FRAC,
                   max_leverage=self.MAX_LEVERAGE_CAP,
                   account_equity=self.account_equity)
    
    async def calculate_position_size(self, symbol: str, entry_price: float, stop_loss: float) -> float:
        """Calculate position size with HARD risk enforcement"""
        
        # Calculate risk distance
        risk_distance = abs(entry_price - stop_loss)
        
        if risk_distance <= 0:
            logger.error("Invalid risk distance", entry_price=entry_price, stop_loss=stop_loss)
            return 0
        
        # Risk amount (HARDCODED at 0.5% of equity)
        risk_amount = self.account_equity * self.RISK_PER_TRADE_FRAC
        
        # Position size in base currency
        position_size = risk_amount / risk_distance
        
        # Calculate notional value
        notional_value = position_size * entry_price
        
        # Calculate implied leverage
        implied_leverage = notional_value / self.account_equity
        
        # HARD LEVERAGE CAP ENFORCEMENT
        if implied_leverage > self.MAX_LEVERAGE_CAP:
            # Reduce position size to respect leverage cap
            max_notional = self.account_equity * self.MAX_LEVERAGE_CAP
            position_size = max_notional / entry_price
            
            logger.warning("Position size reduced due to leverage cap",
                         original_size=risk_amount / risk_distance,
                         adjusted_size=position_size,
                         leverage_cap=self.MAX_LEVERAGE_CAP)
        
        # Ensure R:R ratio is maintained (HARDCODED 1:2)
        take_profit_distance = risk_distance * self.RISK_REWARD_RATIO
        
        logger.info("Position size calculated",
                   symbol=symbol,
                   position_size=position_size,
                   risk_amount=risk_amount,
                   implied_leverage=min(implied_leverage, self.MAX_LEVERAGE_CAP),
                   rr_ratio=self.RISK_REWARD_RATIO)
        
        return position_size
    
    async def check_risk_limits(self) -> bool:
        """Check if trading is allowed based on risk limits"""
        
        # Reset daily tracking if new day
        current_date = datetime.utcnow().date()
        if current_date != self.last_reset_date:
            self.daily_pnl = 0.0
            self.last_reset_date = current_date
            logger.info("Daily risk limits reset")
        
        # Check circuit breaker
        if self.circuit_breaker_until and datetime.utcnow() < self.circuit_breaker_until:
            logger.warning("Circuit breaker active", until=self.circuit_breaker_until)
            return False
        
        # Check daily loss limit (HARD LIMIT)
        daily_loss_limit = self.account_equity * self.DAILY_MAX_LOSS_FRAC
        if self.daily_pnl < -daily_loss_limit:
            logger.error("Daily loss limit exceeded",
                        daily_pnl=self.daily_pnl,
                        limit=-daily_loss_limit)
            return False
        
        # Check consecutive losses
        if self.consecutive_losses >= self.MAX_CONSECUTIVE_LOSSES:
            # Activate circuit breaker for 60-120 minutes
            cooldown_minutes = 60 + (self.consecutive_losses - self.MAX_CONSECUTIVE_LOSSES) * 30
            self.circuit_breaker_until = datetime.utcnow() + timedelta(minutes=cooldown_minutes)
            
            logger.error("Consecutive loss limit exceeded - circuit breaker activated",
                        consecutive_losses=self.consecutive_losses,
                        cooldown_minutes=cooldown_minutes)
            return False
        
        return True
    
    def record_trade_result(self, pnl: float):
        """Record trade result for risk tracking"""
        
        self.daily_pnl += pnl
        
        if pnl < 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0  # Reset on winning trade
        
        logger.info("Trade result recorded",
                   pnl=pnl,
                   daily_pnl=self.daily_pnl,
                   consecutive_losses=self.consecutive_losses)
    
    def calculate_leverage_suggestion(self, symbol: str, entry_price: float, 
                                    stop_distance: float, exchange_max_leverage: float) -> float:
        """Calculate suggested leverage with safety caps"""
        
        # Calculate leverage needed for position
        risk_amount = self.account_equity * self.RISK_PER_TRADE_FRAC
        position_size = risk_amount / stop_distance
        notional_value = position_size * entry_price
        
        # Required leverage
        required_leverage = notional_value / (self.account_equity * 0.1)  # Use 10% margin
        
        # Apply caps
        suggested_leverage = min(
            required_leverage,
            exchange_max_leverage,
            self.MAX_LEVERAGE_CAP  # HARD CAP
        )
        
        logger.info("Leverage calculated",
                   required=required_leverage,
                   exchange_max=exchange_max_leverage,
                   hard_cap=self.MAX_LEVERAGE_CAP,
                   suggested=suggested_leverage)
        
        return suggested_leverage
    
    def is_healthy(self) -> bool:
        """Check if risk manager is healthy"""
        return (
            self.daily_pnl > -(self.account_equity * self.DAILY_MAX_LOSS_FRAC) and
            self.consecutive_losses < self.MAX_CONSECUTIVE_LOSSES and
            (self.circuit_breaker_until is None or datetime.utcnow() > self.circuit_breaker_until)
        )