"""
API Services for data retrieval
"""

import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import structlog

logger = structlog.get_logger(__name__)


class TradingService:
    """Service layer for trading data"""
    
    def __init__(self, db_manager):
        self.db_manager = db_manager
    
    async def get_open_positions(self) -> List[Dict]:
        """Get all open positions"""
        
        try:
            async with self.db_manager.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT * FROM positions 
                    WHERE status = 'open'
                    ORDER BY opened_at DESC
                """)
                
                return [dict(row) for row in rows]
        
        except Exception as e:
            logger.error("Error getting open positions", error=str(e))
            return []
    
    async def get_position(self, symbol: str) -> Optional[Dict]:
        """Get position for specific symbol"""
        
        try:
            async with self.db_manager.pool.acquire() as conn:
                row = await conn.fetchrow("""
                    SELECT * FROM positions 
                    WHERE symbol = $1 AND status = 'open'
                    ORDER BY opened_at DESC
                    LIMIT 1
                """, symbol)
                
                return dict(row) if row else None
        
        except Exception as e:
            logger.error("Error getting position", symbol=symbol, error=str(e))
            return None
    
    async def get_recent_orders(self, limit: int = 100) -> List[Dict]:
        """Get recent orders"""
        
        try:
            async with self.db_manager.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT * FROM orders 
                    ORDER BY created_at DESC
                    LIMIT $1
                """, limit)
                
                return [dict(row) for row in rows]
        
        except Exception as e:
            logger.error("Error getting recent orders", error=str(e))
            return []
    
    async def get_pnl_summary(self) -> Dict:
        """Get P&L summary"""
        
        try:
            async with self.db_manager.pool.acquire() as conn:
                # Get realized P&L
                realized_pnl_row = await conn.fetchrow("""
                    SELECT COALESCE(SUM(pnl), 0) as total_pnl,
                           COALESCE(SUM(fees), 0) as total_fees
                    FROM positions 
                    WHERE status = 'closed'
                """)
                
                # Get daily P&L
                today = datetime.utcnow().date()
                daily_pnl_row = await conn.fetchrow("""
                    SELECT COALESCE(SUM(pnl), 0) as daily_pnl
                    FROM positions 
                    WHERE status = 'closed' 
                    AND DATE(closed_at) = $1
                """, today)
                
                # Get unrealized P&L (simplified - would need current prices)
                unrealized_pnl = 0.0  # Would calculate from open positions
                
                account_equity = float(os.getenv('ACCOUNT_EQUITY_USDT', '1000'))
                
                return {
                    'total_pnl': float(realized_pnl_row['total_pnl']),
                    'realized_pnl': float(realized_pnl_row['total_pnl']),
                    'unrealized_pnl': unrealized_pnl,
                    'daily_pnl': float(daily_pnl_row['daily_pnl']),
                    'total_fees': float(realized_pnl_row['total_fees']),
                    'equity': account_equity,
                    'margin_used': 0.0,  # Would calculate from open positions
                    'free_margin': account_equity
                }
        
        except Exception as e:
            logger.error("Error getting P&L summary", error=str(e))
            return {
                'total_pnl': 0.0,
                'realized_pnl': 0.0,
                'unrealized_pnl': 0.0,
                'daily_pnl': 0.0,
                'total_fees': 0.0,
                'equity': float(os.getenv('ACCOUNT_EQUITY_USDT', '1000')),
                'margin_used': 0.0,
                'free_margin': float(os.getenv('ACCOUNT_EQUITY_USDT', '1000'))
            }
    
    async def get_trading_metrics(self) -> Dict:
        """Get trading performance metrics"""
        
        try:
            async with self.db_manager.pool.acquire() as conn:
                # Get basic trade statistics
                stats_row = await conn.fetchrow("""
                    SELECT 
                        COUNT(*) as total_trades,
                        COUNT(CASE WHEN pnl > 0 THEN 1 END) as winning_trades,
                        COUNT(CASE WHEN pnl < 0 THEN 1 END) as losing_trades,
                        COALESCE(AVG(CASE WHEN pnl > 0 THEN pnl END), 0) as avg_win,
                        COALESCE(AVG(CASE WHEN pnl < 0 THEN pnl END), 0) as avg_loss,
                        COALESCE(SUM(pnl), 0) as total_pnl
                    FROM positions 
                    WHERE status = 'closed'
                """)
                
                if stats_row['total_trades'] == 0:
                    return {
                        'total_trades': 0,
                        'winning_trades': 0,
                        'losing_trades': 0,
                        'win_rate': 0.0,
                        'profit_factor': 0.0,
                        'max_drawdown': 0.0,
                        'sharpe_ratio': 0.0,
                        'avg_win': 0.0,
                        'avg_loss': 0.0,
                        'avg_risk_reward': 0.0,
                        'total_pnl': 0.0
                    }
                
                # Calculate derived metrics
                win_rate = stats_row['winning_trades'] / stats_row['total_trades']
                
                profit_factor = 0.0
                if stats_row['avg_loss'] != 0 and stats_row['losing_trades'] > 0:
                    total_wins = stats_row['avg_win'] * stats_row['winning_trades']
                    total_losses = abs(stats_row['avg_loss'] * stats_row['losing_trades'])
                    profit_factor = total_wins / total_losses if total_losses > 0 else 0
                
                # Simplified calculations (would need more data for accurate metrics)
                max_drawdown = 0.0  # Would calculate from equity curve
                sharpe_ratio = 0.0  # Would calculate from returns
                avg_risk_reward = 2.0  # Hardcoded since we enforce 1:2 R:R
                
                return {
                    'total_trades': int(stats_row['total_trades']),
                    'winning_trades': int(stats_row['winning_trades']),
                    'losing_trades': int(stats_row['losing_trades']),
                    'win_rate': float(win_rate),
                    'profit_factor': float(profit_factor),
                    'max_drawdown': float(max_drawdown),
                    'sharpe_ratio': float(sharpe_ratio),
                    'avg_win': float(stats_row['avg_win']),
                    'avg_loss': float(stats_row['avg_loss']),
                    'avg_risk_reward': float(avg_risk_reward),
                    'total_pnl': float(stats_row['total_pnl'])
                }
        
        except Exception as e:
            logger.error("Error getting trading metrics", error=str(e))
            return {}
    
    async def get_recent_signals(self, symbol: str, limit: int = 10) -> List[Dict]:
        """Get recent trading signals"""
        
        try:
            async with self.db_manager.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT * FROM signals 
                    WHERE symbol = $1
                    ORDER BY timestamp DESC
                    LIMIT $2
                """, symbol, limit)
                
                return [dict(row) for row in rows]
        
        except Exception as e:
            logger.error("Error getting recent signals", symbol=symbol, error=str(e))
            return []
    
    async def get_market_data(self, symbol: str, timeframe: str, limit: int) -> List[Dict]:
        """Get recent market data"""
        
        try:
            async with self.db_manager.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT timestamp, open, high, low, close, volume
                    FROM ohlcv 
                    WHERE symbol = $1 AND timeframe = $2
                    ORDER BY timestamp DESC
                    LIMIT $3
                """, symbol, timeframe, limit)
                
                return [dict(row) for row in rows]
        
        except Exception as e:
            logger.error("Error getting market data", symbol=symbol, error=str(e))
            return []
    
    async def get_risk_status(self) -> Dict:
        """Get current risk management status"""
        
        # In a real implementation, this would query the risk manager
        # For now, return default values
        
        account_equity = float(os.getenv('ACCOUNT_EQUITY_USDT', '1000'))
        risk_per_trade = float(os.getenv('RISK_PER_TRADE_FRAC', '0.005'))
        daily_max_loss = float(os.getenv('DAILY_MAX_LOSS_FRAC', '0.03'))
        max_consecutive_losses = int(os.getenv('MAX_CONSECUTIVE_LOSSES', '3'))
        max_leverage_cap = float(os.getenv('MAX_LEVERAGE_CAP', '5'))
        
        return {
            'daily_pnl': 0.0,  # Would get from risk manager
            'daily_loss_limit': account_equity * daily_max_loss,
            'consecutive_losses': 0,  # Would get from risk manager
            'max_consecutive_losses': max_consecutive_losses,
            'circuit_breaker_active': False,  # Would get from risk manager
            'circuit_breaker_until': None,
            'risk_per_trade': risk_per_trade,
            'max_leverage_cap': max_leverage_cap,
            'account_equity': account_equity
        }