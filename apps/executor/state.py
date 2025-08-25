"""
Trading State Management
"""

from datetime import datetime
from typing import Dict, List, Optional

import structlog

logger = structlog.get_logger(__name__)


class TradingState:
    """Manages trading state and positions"""
    
    def __init__(self):
        self.db_manager = None
        self.positions = {}  # symbol -> position dict
        
    async def initialize(self, db_manager):
        """Initialize trading state"""
        
        self.db_manager = db_manager
        
        # Load existing open positions
        await self._load_open_positions()
        
        logger.info("Trading state initialized", 
                   open_positions=len(self.positions))
    
    async def _load_open_positions(self):
        """Load open positions from database"""
        
        try:
            async with self.db_manager.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT * FROM positions 
                    WHERE status = 'open'
                    ORDER BY opened_at DESC
                """)
                
                for row in rows:
                    position = dict(row)
                    self.positions[position['symbol']] = position
                
                logger.info("Open positions loaded", count=len(rows))
        
        except Exception as e:
            logger.error("Error loading open positions", error=str(e))
    
    async def add_position(self, position: Dict):
        """Add new position"""
        
        try:
            # Store in database
            async with self.db_manager.pool.acquire() as conn:
                await conn.execute("""
                    INSERT INTO positions 
                    (symbol, side, size, entry_price, stop_loss, take_profit, 
                     leverage, strategy, opened_at, status)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                """,
                position['symbol'],
                position['side'],
                position['size'],
                position['entry_price'],
                position['stop_loss'],
                position['take_profit'],
                position.get('leverage', 1.0),
                position['strategy'],
                position['opened_at'],
                'open'
                )
            
            # Store in memory
            self.positions[position['symbol']] = position
            
            logger.info("Position added", symbol=position['symbol'])
        
        except Exception as e:
            logger.error("Error adding position", error=str(e))
    
    async def close_position(self, position: Dict):
        """Close existing position"""
        
        try:
            # Update database
            async with self.db_manager.pool.acquire() as conn:
                await conn.execute("""
                    UPDATE positions 
                    SET exit_price = $1, closed_at = $2, pnl = $3, 
                        status = $4, updated_at = NOW()
                    WHERE symbol = $5 AND status = 'open'
                """,
                position['exit_price'],
                position['closed_at'],
                position['pnl'],
                'closed',
                position['symbol']
                )
            
            # Remove from memory
            if position['symbol'] in self.positions:
                del self.positions[position['symbol']]
            
            logger.info("Position closed", 
                       symbol=position['symbol'],
                       pnl=position['pnl'])
        
        except Exception as e:
            logger.error("Error closing position", error=str(e))
    
    async def get_position(self, symbol: str) -> Optional[Dict]:
        """Get position for symbol"""
        return self.positions.get(symbol)
    
    async def get_all_positions(self) -> List[Dict]:
        """Get all open positions"""
        return list(self.positions.values())
    
    async def update_state(self):
        """Update trading state (called periodically)"""
        
        try:
            # Update unrealized P&L for open positions
            for symbol, position in self.positions.items():
                # In a real implementation, fetch current price and calculate unrealized P&L
                pass
        
        except Exception as e:
            logger.error("Error updating trading state", error=str(e))