"""
OHLCV data fetcher using REST API for historical data and gap filling
"""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import ccxt
import pandas as pd
import structlog
from prometheus_client import Counter, Histogram

from shared.storage.db import DatabaseManager
from shared.utils.time import get_current_utc_timestamp

logger = structlog.get_logger(__name__)

# Prometheus metrics
REST_REQUESTS = Counter('ohlcv_rest_requests_total', 'REST API requests', ['symbol', 'status'])
REST_PROCESSING_TIME = Histogram('ohlcv_rest_processing_seconds', 'REST API processing time')
DATA_GAPS_FILLED = Counter('ohlcv_gaps_filled_total', 'Data gaps filled', ['symbol'])


class OHLCVFetcher:
    """Fetches OHLCV data via REST API for historical data and gap filling"""
    
    def __init__(self, symbols: List[str], timeframe: str, db_manager: DatabaseManager):
        self.symbols = symbols
        self.timeframe = timeframe
        self.db_manager = db_manager
        self.running = False
        
        # Initialize exchange
        self.exchange = self._create_exchange()
        
        # Configuration
        self.fetch_interval = int(os.getenv('OHLCV_FETCH_INTERVAL', '300'))  # 5 minutes default
        self.lookback_hours = int(os.getenv('OHLCV_LOOKBACK_HOURS', '24'))  # 24 hours default
        
        logger.info("OHLCV fetcher initialized", 
                   symbols=symbols, 
                   timeframe=timeframe,
                   fetch_interval=self.fetch_interval)
    
    def _create_exchange(self) -> ccxt.Exchange:
        """Create CCXT exchange instance"""
        exchange_name = os.getenv('EXCHANGE', 'binanceusdm')
        use_testnet = os.getenv('USE_TESTNET', 'true').lower() == 'true'
        
        if exchange_name == 'binanceusdm':
            exchange = ccxt.binance({
                'apiKey': os.getenv('API_KEY'),
                'secret': os.getenv('API_SECRET'),
                'sandbox': use_testnet,
                'options': {
                    'defaultType': 'future',  # USD-M Futures
                },
                'rateLimit': 1200,  # Binance rate limit
                'enableRateLimit': True,
            })
        else:
            raise ValueError(f"Unsupported exchange: {exchange_name}")
        
        return exchange
    
    async def start(self):
        """Start the OHLCV fetcher"""
        self.running = True
        logger.info("Starting OHLCV fetcher")
        
        # Initial historical data fetch
        await self._fetch_initial_data()
        
        # Periodic gap filling
        while self.running:
            try:
                await self._check_and_fill_gaps()
                await asyncio.sleep(self.fetch_interval)
            except Exception as e:
                logger.error("Error in OHLCV fetcher loop", error=str(e))
                await asyncio.sleep(60)  # Wait before retrying
    
    async def _fetch_initial_data(self):
        """Fetch initial historical data for all symbols"""
        logger.info("Fetching initial historical data")
        
        for symbol in self.symbols:
            try:
                await self._fetch_symbol_history(symbol, hours=self.lookback_hours)
            except Exception as e:
                logger.error("Error fetching initial data", symbol=symbol, error=str(e))
    
    async def _fetch_symbol_history(self, symbol: str, hours: int = 24):
        """Fetch historical data for a specific symbol"""
        with REST_PROCESSING_TIME.time():
            try:
                # Calculate time range
                end_time = get_current_utc_timestamp()
                start_time = end_time - timedelta(hours=hours)
                
                # Convert timeframe to milliseconds
                timeframe_ms = self.exchange.parse_timeframe(self.timeframe) * 1000
                
                # Fetch data from exchange
                since = int(start_time.timestamp() * 1000)
                limit = min(1000, int(hours * 60 / self.exchange.parse_timeframe(self.timeframe)))
                
                ohlcv_data = await asyncio.get_event_loop().run_in_executor(
                    None, 
                    self.exchange.fetch_ohlcv,
                    symbol, 
                    self.timeframe, 
                    since, 
                    limit
                )
                
                if not ohlcv_data:
                    logger.warning("No OHLCV data received", symbol=symbol)
                    REST_REQUESTS.labels(symbol=symbol, status='empty').inc()
                    return
                
                # Convert to database format
                records = []
                for candle in ohlcv_data:
                    timestamp, open_price, high, low, close, volume = candle
                    
                    records.append({
                        'symbol': symbol,
                        'timeframe': self.timeframe,
                        'timestamp': datetime.fromtimestamp(timestamp / 1000, tz=timezone.utc),
                        'open': float(open_price),
                        'high': float(high),
                        'low': float(low),
                        'close': float(close),
                        'volume': float(volume)
                    })
                
                # Bulk insert to database
                if records:
                    await self.db_manager.bulk_insert_ohlcv(records)
                    
                    logger.info("Fetched historical OHLCV data", 
                              symbol=symbol, 
                              records=len(records),
                              start_time=start_time,
                              end_time=end_time)
                
                REST_REQUESTS.labels(symbol=symbol, status='success').inc()
                
            except Exception as e:
                logger.error("Error fetching OHLCV data", symbol=symbol, error=str(e))
                REST_REQUESTS.labels(symbol=symbol, status='error').inc()
                raise
    
    async def _check_and_fill_gaps(self):
        """Check for data gaps and fill them"""
        logger.debug("Checking for data gaps")
        
        for symbol in self.symbols:
            try:
                # Get latest timestamp from database
                latest_timestamp = await self.db_manager.get_latest_ohlcv_timestamp(symbol, self.timeframe)
                
                if latest_timestamp:
                    # Check if we have recent data
                    now = get_current_utc_timestamp()
                    time_diff = now - latest_timestamp
                    
                    # If gap is more than 2 timeframes, fill it
                    timeframe_seconds = self.exchange.parse_timeframe(self.timeframe)
                    gap_threshold = timedelta(seconds=timeframe_seconds * 2)
                    
                    if time_diff > gap_threshold:
                        logger.info("Data gap detected, filling", 
                                  symbol=symbol, 
                                  gap_duration=str(time_diff))
                        
                        # Calculate how many hours to fetch
                        hours_to_fetch = min(int(time_diff.total_seconds() / 3600) + 1, 24)
                        
                        await self._fetch_symbol_history(symbol, hours=hours_to_fetch)
                        DATA_GAPS_FILLED.labels(symbol=symbol).inc()
                
            except Exception as e:
                logger.error("Error checking data gaps", symbol=symbol, error=str(e))
    
    async def stop(self):
        """Stop the OHLCV fetcher"""
        logger.info("Stopping OHLCV fetcher")
        self.running = False
        
        if hasattr(self.exchange, 'close'):
            await asyncio.get_event_loop().run_in_executor(None, self.exchange.close)
    
    def is_running(self) -> bool:
        """Check if fetcher is running"""
        return self.running