"""
Base strategy interface and common utilities
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import structlog

logger = structlog.get_logger(__name__)


@dataclass
class Signal:
    """Trading signal data structure"""
    timestamp: datetime
    symbol: str
    signal_type: str  # 'entry_long', 'entry_short', 'exit'
    price: float
    confidence: float
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    metadata: Optional[Dict] = None


@dataclass
class Position:
    """Position data structure"""
    symbol: str
    side: str  # 'long' or 'short'
    entry_price: float
    size: float
    stop_loss: float
    take_profit: float
    timestamp: datetime
    strategy: str


class BaseStrategy(ABC):
    """Base class for all trading strategies"""
    
    def __init__(self, name: str, config: Dict = None):
        self.name = name
        self.config = config or {}
        self.logger = structlog.get_logger(f"strategy.{name}")
        
        # Risk management parameters (HARDCODED - CANNOT BE OVERRIDDEN)
        self.RISK_REWARD_RATIO = 2.0  # 1:2 R:R ratio
        self.MAX_RISK_PER_TRADE = 0.005  # 0.5% per trade
        
        self.logger.info("Strategy initialized", 
                        name=name, 
                        config=config,
                        risk_reward_ratio=self.RISK_REWARD_RATIO)
    
    @abstractmethod
    def generate_signals(self, df: pd.DataFrame) -> List[Signal]:
        """Generate trading signals from OHLCV data"""
        pass
    
    def calculate_stop_take_profit(self, entry_price: float, side: str, 
                                  atr: float, atr_multiplier: float = 1.5) -> Tuple[float, float]:
        """Calculate stop loss and take profit levels (ENFORCES 1:2 R:R)"""
        
        if side == 'long':
            stop_loss = entry_price - (atr * atr_multiplier)
            risk_distance = entry_price - stop_loss
            take_profit = entry_price + (risk_distance * self.RISK_REWARD_RATIO)
        else:  # short
            stop_loss = entry_price + (atr * atr_multiplier)
            risk_distance = stop_loss - entry_price
            take_profit = entry_price - (risk_distance * self.RISK_REWARD_RATIO)
        
        return stop_loss, take_profit
    
    def validate_signal(self, signal: Signal, current_price: float, 
                       spread_bps: float = 5.0) -> bool:
        """Validate signal meets basic criteria"""
        
        # Check if signal price is reasonable (within spread tolerance)
        price_diff_pct = abs(signal.price - current_price) / current_price
        if price_diff_pct > (spread_bps / 10000):
            self.logger.warning("Signal price too far from current price",
                              signal_price=signal.price,
                              current_price=current_price,
                              diff_pct=price_diff_pct)
            return False
        
        # Check if stop loss and take profit are set
        if signal.signal_type in ['entry_long', 'entry_short']:
            if not signal.stop_loss or not signal.take_profit:
                self.logger.warning("Signal missing stop loss or take profit")
                return False
            
            # Validate R:R ratio
            if signal.signal_type == 'entry_long':
                risk = signal.price - signal.stop_loss
                reward = signal.take_profit - signal.price
            else:
                risk = signal.stop_loss - signal.price
                reward = signal.price - signal.take_profit
            
            if risk <= 0 or reward <= 0:
                self.logger.warning("Invalid risk/reward calculation")
                return False
            
            actual_rr = reward / risk
            if abs(actual_rr - self.RISK_REWARD_RATIO) > 0.1:  # 10% tolerance
                self.logger.warning("Signal R:R ratio not enforced",
                                  expected=self.RISK_REWARD_RATIO,
                                  actual=actual_rr)
                return False
        
        return True
    
    def add_technical_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add common technical indicators if not present"""
        
        # EMA
        if 'ema_9' not in df.columns:
            df['ema_9'] = df['close'].ewm(span=9).mean()
        if 'ema_21' not in df.columns:
            df['ema_21'] = df['close'].ewm(span=21).mean()
        
        # RSI
        if 'rsi' not in df.columns:
            delta = df['close'].diff()
            gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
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
    
    def get_strategy_params(self) -> Dict:
        """Get strategy parameters for logging/reporting"""
        return {
            'name': self.name,
            'risk_reward_ratio': self.RISK_REWARD_RATIO,
            'max_risk_per_trade': self.MAX_RISK_PER_TRADE,
            'config': self.config
        }


class StrategyMetrics:
    """Calculate strategy performance metrics"""
    
    @staticmethod
    def calculate_metrics(trades: List[Dict]) -> Dict:
        """Calculate comprehensive strategy metrics"""
        if not trades:
            return {}
        
        df = pd.DataFrame(trades)
        
        # Basic metrics
        total_trades = len(df)
        winning_trades = len(df[df['pnl'] > 0])
        losing_trades = len(df[df['pnl'] < 0])
        win_rate = winning_trades / total_trades if total_trades > 0 else 0
        
        # P&L metrics
        total_pnl = df['pnl'].sum()
        avg_win = df[df['pnl'] > 0]['pnl'].mean() if winning_trades > 0 else 0
        avg_loss = df[df['pnl'] < 0]['pnl'].mean() if losing_trades > 0 else 0
        
        # Risk metrics
        profit_factor = abs(avg_win * winning_trades / (avg_loss * losing_trades)) if avg_loss != 0 and losing_trades > 0 else 0
        
        # Drawdown calculation
        cumulative_pnl = df['pnl'].cumsum()
        running_max = cumulative_pnl.expanding().max()
        drawdown = (cumulative_pnl - running_max) / running_max.abs()
        max_drawdown = drawdown.min()
        
        # Sharpe ratio (simplified)
        returns = df['pnl'] / df['entry_price']  # Assuming entry_price column exists
        sharpe_ratio = returns.mean() / returns.std() * np.sqrt(252) if returns.std() > 0 else 0
        
        # R:R metrics
        avg_rr = []
        for _, trade in df.iterrows():
            if 'stop_loss' in trade and 'take_profit' in trade:
                if trade['side'] == 'long':
                    risk = trade['entry_price'] - trade['stop_loss']
                    if trade['pnl'] > 0:  # Winning trade
                        reward = trade['exit_price'] - trade['entry_price']
                    else:  # Losing trade
                        reward = trade['pnl']
                else:  # short
                    risk = trade['stop_loss'] - trade['entry_price']
                    if trade['pnl'] > 0:  # Winning trade
                        reward = trade['entry_price'] - trade['exit_price']
                    else:  # Losing trade
                        reward = abs(trade['pnl'])
                
                if risk > 0:
                    avg_rr.append(reward / risk)
        
        avg_risk_reward = np.mean(avg_rr) if avg_rr else 0
        
        return {
            'total_trades': total_trades,
            'winning_trades': winning_trades,
            'losing_trades': losing_trades,
            'win_rate': win_rate,
            'total_pnl': total_pnl,
            'avg_win': avg_win,
            'avg_loss': avg_loss,
            'profit_factor': profit_factor,
            'max_drawdown': max_drawdown,
            'sharpe_ratio': sharpe_ratio,
            'avg_risk_reward': avg_risk_reward
        }