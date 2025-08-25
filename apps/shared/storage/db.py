"""
Shared database manager for all services
"""

import asyncio
import os
from datetime import datetime
from typing import Dict, List, Optional

import asyncpg
import structlog
from prometheus_client import Counter, Histogram

logger = structlog.get_logger(__name__)

# Prometheus metrics
DB_OPERATIONS = Counter('db_operations_total', 'Database operations', ['operation', 'table', 'status'])
DB_OPERATION_TIME = Histogram('db_operation_seconds', 'Database operation time', ['operation', 'table'])


class DatabaseManager:
    """Manages database connections and operations"""
    
    def __init__(self):
        self.pool = None
        
        # Database configuration
        self.host = os.getenv('POSTGRES_HOST', 'postgres')
        self.port = int(os.getenv('POSTGRES_PORT', '5432'))
        self.database = os.getenv('POSTGRES_DB', 'trader')
        self.user = os.getenv('POSTGRES_USER', 'trader')
        self.password = os.getenv('POSTGRES_PASSWORD', 'traderpass')
        
        logger.info("Database manager initialized", 
                   host=self.host, 
                   port=self.port, 
                   database=self.database)
    
    async def initialize(self):
        """Initialize database connection pool"""
        try:
            self.pool = await asyncpg.create_pool(
                host=self.host,
                port=self.port,
                database=self.database,
                user=self.user,
                password=self.password,
                min_size=2,
                max_size=10,
                command_timeout=60
            )
            
            logger.info("Database connection pool created successfully")
            
            # Test connection
            async with self.pool.acquire() as conn:
                result = await conn.fetchval("SELECT 1")
                if result == 1:
                    logger.info("Database connection test successful")
                else:
                    raise Exception("Database connection test failed")
        
        except Exception as e:
            logger.error("Failed to initialize database", error=str(e))
            raise
    
    async def close(self):
        """Close database connection pool"""
        if self.pool:
            await self.pool.close()
            logger.info("Database connection pool closed")
    
    async def is_healthy(self) -> bool:
        """Check database health"""
        try:
            if not self.pool:
                return False
            
            async with self.pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
                return True
        except Exception:
            return False
    
    async def insert_ohlcv(self, data: Dict):
        """Insert OHLCV data"""
        with DB_OPERATION_TIME.labels(operation='insert', table='ohlcv').time():
            try:
                async with self.pool.acquire() as conn:
                    await conn.execute("""
                        INSERT INTO ohlcv (symbol, timeframe, timestamp, open, high, low, close, volume)
                        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                        ON CONFLICT (symbol, timeframe, timestamp) DO UPDATE SET
                            open = EXCLUDED.open,
                            high = EXCLUDED.high,
                            low = EXCLUDED.low,
                            close = EXCLUDED.close,
                            volume = EXCLUDED.volume,
                            created_at = NOW()
                    """, 
                    data['symbol'], 
                    data['timeframe'], 
                    data['timestamp'],
                    data['open'], 
                    data['high'], 
                    data['low'], 
                    data['close'], 
                    data['volume']
                    )
                
                DB_OPERATIONS.labels(operation='insert', table='ohlcv', status='success').inc()
                
            except Exception as e:
                logger.error("Error inserting OHLCV data", error=str(e), data=data)
                DB_OPERATIONS.labels(operation='insert', table='ohlcv', status='error').inc()
                raise
    
    async def bulk_insert_ohlcv(self, records: List[Dict]):
        """Bulk insert OHLCV data"""
        with DB_OPERATION_TIME.labels(operation='bulk_insert', table='ohlcv').time():
            try:
                async with self.pool.acquire() as conn:
                    # Prepare data for bulk insert
                    values = [
                        (
                            record['symbol'],
                            record['timeframe'],
                            record['timestamp'],
                            record['open'],
                            record['high'],
                            record['low'],
                            record['close'],
                            record['volume']
                        )
                        for record in records
                    ]
                    
                    await conn.executemany("""
                        INSERT INTO ohlcv (symbol, timeframe, timestamp, open, high, low, close, volume)
                        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                        ON CONFLICT (symbol, timeframe, timestamp) DO UPDATE SET
                            open = EXCLUDED.open,
                            high = EXCLUDED.high,
                            low = EXCLUDED.low,
                            close = EXCLUDED.close,
                            volume = EXCLUDED.volume,
                            created_at = NOW()
                    """, values)
                
                DB_OPERATIONS.labels(operation='bulk_insert', table='ohlcv', status='success').inc()
                logger.debug("Bulk inserted OHLCV data", records=len(records))
                
            except Exception as e:
                logger.error("Error bulk inserting OHLCV data", error=str(e), records=len(records))
                DB_OPERATIONS.labels(operation='bulk_insert', table='ohlcv', status='error').inc()
                raise
    
    async def insert_trade(self, data: Dict):
        """Insert trade data"""
        with DB_OPERATION_TIME.labels(operation='insert', table='trades').time():
            try:
                async with self.pool.acquire() as conn:
                    await conn.execute("""
                        INSERT INTO trades (symbol, timestamp, price, quantity, side, trade_id)
                        VALUES ($1, $2, $3, $4, $5, $6)
                        ON CONFLICT DO NOTHING
                    """, 
                    data['symbol'], 
                    data['timestamp'], 
                    data['price'], 
                    data['quantity'], 
                    data['side'], 
                    data['trade_id']
                    )
                
                DB_OPERATIONS.labels(operation='insert', table='trades', status='success').inc()
                
            except Exception as e:
                logger.error("Error inserting trade data", error=str(e), data=data)
                DB_OPERATIONS.labels(operation='insert', table='trades', status='error').inc()
                raise
    
    async def insert_orderbook(self, data: Dict):
        """Insert orderbook data"""
        with DB_OPERATION_TIME.labels(operation='insert', table='orderbook').time():
            try:
                async with self.pool.acquire() as conn:
                    await conn.execute("""
                        INSERT INTO orderbook (symbol, timestamp, best_bid, best_ask, bid_quantity, ask_quantity, spread_bps)
                        VALUES ($1, $2, $3, $4, $5, $6, $7)
                    """, 
                    data['symbol'], 
                    data['timestamp'], 
                    data['best_bid'], 
                    data['best_ask'], 
                    data['bid_quantity'], 
                    data['ask_quantity'], 
                    data['spread_bps']
                    )
                
                DB_OPERATIONS.labels(operation='insert', table='orderbook', status='success').inc()
                
            except Exception as e:
                logger.error("Error inserting orderbook data", error=str(e), data=data)
                DB_OPERATIONS.labels(operation='insert', table='orderbook', status='error').inc()
                raise
    
    async def get_latest_ohlcv_timestamp(self, symbol: str, timeframe: str) -> Optional[datetime]:
        """Get the latest OHLCV timestamp for a symbol"""
        try:
            async with self.pool.acquire() as conn:
                result = await conn.fetchval("""
                    SELECT MAX(timestamp) FROM ohlcv 
                    WHERE symbol = $1 AND timeframe = $2
                """, symbol, timeframe)
                
                return result
        
        except Exception as e:
            logger.error("Error getting latest OHLCV timestamp", error=str(e))
            return None
    
    async def get_ohlcv_data(self, symbol: str, timeframe: str, limit: int = 1000) -> List[Dict]:
        """Get recent OHLCV data"""
        try:
            async with self.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT symbol, timeframe, timestamp, open, high, low, close, volume
                    FROM ohlcv 
                    WHERE symbol = $1 AND timeframe = $2
                    ORDER BY timestamp DESC
                    LIMIT $3
                """, symbol, timeframe, limit)
                
                return [dict(row) for row in rows]
        
        except Exception as e:
            logger.error("Error getting OHLCV data", error=str(e))
            return []