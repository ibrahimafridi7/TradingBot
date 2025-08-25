#!/usr/bin/env python3
"""
Crypto AI Trading Platform - Data Collector Service
Handles real-time data ingestion via WebSocket and REST APIs
"""

import asyncio
import logging
import os
import signal
import sys
from datetime import datetime
from typing import Dict, List

import structlog
from prometheus_client import Counter, Histogram, start_http_server

from ingest.binance_ws import BinanceWebSocketClient
from ingest.ohlcv_fetch import OHLCVFetcher
from ingest.orderbook_ws import OrderBookWebSocketClient
from shared.storage.db import DatabaseManager
from shared.utils.logging import setup_logging
from shared.utils.time import get_current_utc_timestamp

# Prometheus metrics
MESSAGES_RECEIVED = Counter('collector_messages_received_total', 'Total messages received', ['source', 'symbol'])
MESSAGES_PROCESSED = Counter('collector_messages_processed_total', 'Total messages processed', ['source', 'symbol'])
PROCESSING_TIME = Histogram('collector_processing_seconds', 'Time spent processing messages', ['source'])
CONNECTION_ERRORS = Counter('collector_connection_errors_total', 'Connection errors', ['source'])

logger = structlog.get_logger(__name__)


class DataCollectorService:
    """Main data collector service orchestrating all data ingestion"""
    
    def __init__(self):
        self.db_manager = DatabaseManager()
        self.binance_ws = None
        self.orderbook_ws = None
        self.ohlcv_fetcher = None
        self.running = False
        
        # Configuration
        self.symbols = os.getenv('SYMBOLS', 'BTC/USDT,ETH/USDT').split(',')
        self.timeframe = os.getenv('TIMEFRAME', '1m')
        self.exchange = os.getenv('EXCHANGE', 'binanceusdm')
        
        logger.info("Data collector initialized", 
                   symbols=self.symbols, 
                   timeframe=self.timeframe,
                   exchange=self.exchange)
    
    async def start(self):
        """Start all data collection services"""
        try:
            logger.info("Starting data collector service...")
            
            # Initialize database
            await self.db_manager.initialize()
            
            # Start WebSocket clients
            self.binance_ws = BinanceWebSocketClient(
                symbols=self.symbols,
                timeframe=self.timeframe,
                db_manager=self.db_manager
            )
            
            self.orderbook_ws = OrderBookWebSocketClient(
                symbols=self.symbols,
                db_manager=self.db_manager
            )
            
            # Start REST fetcher for historical data
            self.ohlcv_fetcher = OHLCVFetcher(
                symbols=self.symbols,
                timeframe=self.timeframe,
                db_manager=self.db_manager
            )
            
            # Start all services concurrently
            self.running = True
            
            tasks = [
                asyncio.create_task(self.binance_ws.start()),
                asyncio.create_task(self.orderbook_ws.start()),
                asyncio.create_task(self.ohlcv_fetcher.start()),
                asyncio.create_task(self._health_check_server()),
            ]
            
            logger.info("All data collection services started")
            
            # Wait for all tasks
            await asyncio.gather(*tasks, return_exceptions=True)
            
        except Exception as e:
            logger.error("Error starting data collector", error=str(e))
            raise
    
    async def stop(self):
        """Stop all data collection services"""
        logger.info("Stopping data collector service...")
        self.running = False
        
        if self.binance_ws:
            await self.binance_ws.stop()
        
        if self.orderbook_ws:
            await self.orderbook_ws.stop()
        
        if self.ohlcv_fetcher:
            await self.ohlcv_fetcher.stop()
        
        await self.db_manager.close()
        logger.info("Data collector service stopped")
    
    async def _health_check_server(self):
        """Simple health check HTTP server"""
        from aiohttp import web
        
        async def health_check(request):
            """Health check endpoint"""
            status = {
                'status': 'healthy' if self.running else 'unhealthy',
                'timestamp': get_current_utc_timestamp().isoformat(),
                'services': {
                    'binance_ws': self.binance_ws.is_connected() if self.binance_ws else False,
                    'orderbook_ws': self.orderbook_ws.is_connected() if self.orderbook_ws else False,
                    'ohlcv_fetcher': self.ohlcv_fetcher.is_running() if self.ohlcv_fetcher else False,
                    'database': await self.db_manager.is_healthy()
                }
            }
            return web.json_response(status)
        
        async def metrics(request):
            """Prometheus metrics endpoint"""
            from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
            return web.Response(
                text=generate_latest().decode('utf-8'),
                content_type=CONTENT_TYPE_LATEST
            )
        
        app = web.Application()
        app.router.add_get('/health', health_check)
        app.router.add_get('/metrics', metrics)
        
        runner = web.AppRunner(app)
        await runner.setup()
        
        site = web.TCPSite(runner, '0.0.0.0', 8001)
        await site.start()
        
        logger.info("Health check server started on port 8001")
        
        # Keep the server running
        while self.running:
            await asyncio.sleep(1)
        
        await runner.cleanup()


async def main():
    """Main entry point"""
    # Setup logging
    setup_logging()
    
    # Start Prometheus metrics server
    start_http_server(8001)
    
    # Create and start the collector service
    collector = DataCollectorService()
    
    # Setup signal handlers for graceful shutdown
    def signal_handler(signum, frame):
        logger.info("Received shutdown signal", signal=signum)
        asyncio.create_task(collector.stop())
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    try:
        await collector.start()
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt")
    except Exception as e:
        logger.error("Collector service failed", error=str(e))
        sys.exit(1)
    finally:
        await collector.stop()


if __name__ == "__main__":
    asyncio.run(main())