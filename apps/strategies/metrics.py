"""
Backtesting engine and performance metrics calculation
"""

import os
from datetime import datetime
from typing import Dict, List

import numpy as np
import pandas as pd
import structlog

from base import Signal

logger = structlog.get_logger(__name__)


class BacktestEngine:
    """Backtesting engine with realistic trading simulation"""
    
    def __init__(self):
        # Trading costs configuration
        self.maker_fee = float(os.getenv('MAKER_FEE', '0.0002'))  # 0.02%
        self.taker_fee = float(os.getenv('TAKER_FEE', '0.0006'))  # 0.06%
        self.slippage_bps = float(os.getenv('SLIPPAGE_BPS', '5'))  # 0.5 bps
        self.funding_rate_annual = float(os.getenv('FUNDING_RATE_ANNUAL', '0.0365'))  # 3.65%
        
        # Initial capital for backtesting
        self.initial_capital = float(os.getenv('BACKTEST_INITIAL_CAPITAL', '10000'))
        
        logger.info("Backtest engine initialized",
                   maker_fee=self.maker_fee,
                   taker_fee=self.taker_fee,
                   slippage_bps=self.slippage_bps,
                   initial_capital=self.initial_capital)
    
    def simulate_trades(self, signals: List[Signal], df: pd.DataFrame) -> List[Dict]:
        """Simulate trading based on signals"""
        
        if not signals:
            return []
        
        trades = []
        open_positions = {}
        
        # Sort signals by timestamp
        signals_sorted = sorted(signals, key=lambda x: x.timestamp)
        
        for signal in signals_sorted:
            try:
                if signal.signal_type in ['entry_long', 'entry_short']:
                    # Check if we already have a position for this symbol
                    if signal.symbol in open_positions:
                        logger.debug("Skipping signal - position already open", 
                                   symbol=signal.symbol, 
                                   signal_type=signal.signal_type)
                        continue
                    
                    # Open new position
                    trade = self._open_position(signal, df)
                    if trade:
                        open_positions[signal.symbol] = trade
                
                elif signal.signal_type == 'exit':
                    # Close existing position
                    if signal.symbol in open_positions:
                        trade = open_positions.pop(signal.symbol)
                        closed_trade = self._close_position(trade, signal, df)
                        if closed_trade:
                            trades.append(closed_trade)
            
            except Exception as e:
                logger.error("Error processing signal", signal=signal, error=str(e))
        
        # Close any remaining open positions at the end
        for symbol, trade in open_positions.items():
            try:
                # Create exit signal at last available price
                last_bar = df.iloc[-1]
                exit_signal = Signal(
                    timestamp=last_bar['timestamp'] if 'timestamp' in last_bar else datetime.utcnow(),
                    symbol=symbol,
                    signal_type='exit',
                    price=last_bar['close'],
                    confidence=0.5
                )
                
                closed_trade = self._close_position(trade, exit_signal, df)
                if closed_trade:
                    trades.append(closed_trade)
            
            except Exception as e:
                logger.error("Error closing final position", symbol=symbol, error=str(e))
        
        logger.info("Trade simulation completed", 
                   signals=len(signals_sorted), 
                   trades=len(trades))
        
        return trades
    
    def _open_position(self, signal: Signal, df: pd.DataFrame) -> Dict:
        """Open a new position"""
        
        # Find the bar corresponding to the signal
        signal_bar = self._find_signal_bar(signal, df)
        if signal_bar is None:
            return None
        
        # Calculate position size based on risk management
        position_size = self._calculate_position_size(signal, self.initial_capital)
        
        # Apply slippage
        entry_price = self._apply_slippage(signal.price, signal.signal_type)
        
        # Calculate fees
        entry_fee = entry_price * position_size * self.taker_fee
        
        trade = {
            'symbol': signal.symbol,
            'strategy': signal.metadata.get('strategy', 'unknown') if signal.metadata else 'unknown',
            'side': 'long' if signal.signal_type == 'entry_long' else 'short',
            'entry_timestamp': signal.timestamp,
            'entry_price': entry_price,
            'size': position_size,
            'stop_loss': signal.stop_loss,
            'take_profit': signal.take_profit,
            'entry_fee': entry_fee,
            'confidence': signal.confidence,
            'metadata': signal.metadata
        }
        
        return trade
    
    def _close_position(self, trade: Dict, exit_signal: Signal, df: pd.DataFrame) -> Dict:
        """Close an existing position"""
        
        # Determine exit reason and price
        exit_price, exit_reason = self._determine_exit_price_reason(trade, exit_signal, df)
        
        # Apply slippage
        exit_price = self._apply_slippage(exit_price, 'exit')
        
        # Calculate P&L
        if trade['side'] == 'long':
            pnl = (exit_price - trade['entry_price']) * trade['size']
        else:  # short
            pnl = (trade['entry_price'] - exit_price) * trade['size']
        
        # Calculate fees
        exit_fee = exit_price * trade['size'] * self.taker_fee
        total_fees = trade['entry_fee'] + exit_fee
        
        # Calculate funding costs (simplified)
        holding_hours = (exit_signal.timestamp - trade['entry_timestamp']).total_seconds() / 3600
        funding_cost = self._calculate_funding_cost(trade, holding_hours)
        
        # Net P&L
        net_pnl = pnl - total_fees - funding_cost
        
        # Calculate returns
        notional_value = trade['entry_price'] * trade['size']
        return_pct = net_pnl / notional_value if notional_value > 0 else 0
        
        # Calculate R:R ratio
        if trade['side'] == 'long':
            risk = trade['entry_price'] - trade['stop_loss']
            if exit_reason == 'take_profit':
                reward = exit_price - trade['entry_price']
            else:
                reward = net_pnl / trade['size']  # Actual reward
        else:  # short
            risk = trade['stop_loss'] - trade['entry_price']
            if exit_reason == 'take_profit':
                reward = trade['entry_price'] - exit_price
            else:
                reward = net_pnl / trade['size']  # Actual reward
        
        rr_ratio = reward / risk if risk > 0 else 0
        
        closed_trade = {
            **trade,
            'exit_timestamp': exit_signal.timestamp,
            'exit_price': exit_price,
            'exit_reason': exit_reason,
            'pnl': net_pnl,
            'pnl_pct': return_pct,
            'fees': total_fees,
            'funding_cost': funding_cost,
            'holding_hours': holding_hours,
            'rr_ratio': rr_ratio,
            'status': 'closed'
        }
        
        return closed_trade
    
    def _find_signal_bar(self, signal: Signal, df: pd.DataFrame) -> pd.Series:
        """Find the bar corresponding to the signal timestamp"""
        
        # Find the closest bar to the signal timestamp
        if 'timestamp' in df.columns:
            time_diffs = abs(df['timestamp'] - signal.timestamp)
            closest_idx = time_diffs.idxmin()
            return df.loc[closest_idx]
        else:
            # Fallback to last bar if no timestamp column
            return df.iloc[-1]
    
    def _calculate_position_size(self, signal: Signal, capital: float) -> float:
        """Calculate position size based on risk management"""
        
        # Fixed risk per trade (0.5% of capital)
        risk_per_trade = capital * 0.005
        
        # Calculate risk distance
        if signal.signal_type == 'entry_long':
            risk_distance = signal.price - signal.stop_loss
        else:  # entry_short
            risk_distance = signal.stop_loss - signal.price
        
        if risk_distance <= 0:
            logger.warning("Invalid risk distance", signal=signal)
            return 0
        
        # Position size = risk amount / risk distance
        position_size = risk_per_trade / risk_distance
        
        # Ensure position size is reasonable (max 10% of capital)
        max_position_value = capital * 0.1
        max_position_size = max_position_value / signal.price
        
        return min(position_size, max_position_size)
    
    def _apply_slippage(self, price: float, order_type: str) -> float:
        """Apply slippage to order price"""
        
        slippage_factor = self.slippage_bps / 10000
        
        if order_type in ['entry_long', 'exit_short']:
            # Buy orders - price goes up
            return price * (1 + slippage_factor)
        else:
            # Sell orders - price goes down
            return price * (1 - slippage_factor)
    
    def _determine_exit_price_reason(self, trade: Dict, exit_signal: Signal, df: pd.DataFrame) -> tuple:
        """Determine exit price and reason"""
        
        # Check if stop loss or take profit was hit
        signal_bar = self._find_signal_bar(exit_signal, df)
        
        if signal_bar is None:
            return exit_signal.price, 'manual_exit'
        
        # Check stop loss
        if trade['side'] == 'long':
            if signal_bar['low'] <= trade['stop_loss']:
                return trade['stop_loss'], 'stop_loss'
            elif signal_bar['high'] >= trade['take_profit']:
                return trade['take_profit'], 'take_profit'
        else:  # short
            if signal_bar['high'] >= trade['stop_loss']:
                return trade['stop_loss'], 'stop_loss'
            elif signal_bar['low'] <= trade['take_profit']:
                return trade['take_profit'], 'take_profit'
        
        # Default to signal price
        return exit_signal.price, 'manual_exit'
    
    def _calculate_funding_cost(self, trade: Dict, holding_hours: float) -> float:
        """Calculate funding cost for futures positions"""
        
        # Simplified funding calculation
        # Funding is typically charged every 8 hours
        funding_periods = holding_hours / 8
        funding_rate_per_period = self.funding_rate_annual / (365 * 3)  # Approximate
        
        notional_value = trade['entry_price'] * trade['size']
        funding_cost = notional_value * funding_rate_per_period * funding_periods
        
        # Funding cost is paid by longs in normal market conditions
        if trade['side'] == 'long':
            return funding_cost
        else:
            return -funding_cost  # Shorts receive funding