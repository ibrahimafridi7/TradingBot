"""
OrderBook WebSocket client for real-time bid/ask data and spread monitoring
"""

import asyncio
import json
import os
from datetime import datetime, timezone
from typing import Dict, List

import structlog
import websockets
from prometheus_client import Counter, Histogram

from shared.storage.db import DatabaseManager
from shared.utils.time import get_current_utc_timestamp

logger = structlog.get_logger(__name__)

# Prometheus metrics
OB_MESSAGES_RECEIVED = Counter('orderbook_ws_messages_received_total', 'OrderBook WebSocket messages', ['symbol'])
OB_PROCESSING_TIME = Histogram('orderbook_ws_processing_seconds', 'OrderBook processing time')
OB_SPREAD_GAUGE = Counter('orderbook_spread_bps', 'Current spread in basis points', ['symbol'])


class OrderBookWebSocketClient:
    """WebSocket client for orderbook data"""
    
    def __init__(self, symbols: List[str], db_manager: DatabaseManager):
        self.symbols = [s.replace('/', '').lower() for s in symbols]  # Convert BTC/USDT -> btcusdt
        self.db_manager = db_manager
        self.websocket = None
        self.running = False
        self.reconnect_delay = 1
        self.max_reconnect_delay = 60
        
        # Use testnet if configured
        self.use_testnet = os.getenv('USE_TESTNET', 'true').lower() == 'true'
        
        if self.use_testnet:
            self.base_url = "wss://stream.binancefuture.com/ws"
        else:
            self.base_url = "wss://fstream.binance.com/ws"
        
        logger.info("OrderBook WebSocket client initialized", 
                   symbols=self.symbols,
                   testnet=self.use_testnet)
    
    def _get_stream_names(self) -> List[str]:
        """Generate orderbook stream names"""
        streams = []
        
        for symbol in self.symbols:
            # Best bid/ask streams
            streams.append(f"{symbol}@bookTicker")
        
        return streams
    
    async def start(self):
        """Start WebSocket connection with auto-reconnect"""
        self.running = True
        
        while self.running:
            try:
                await self._connect_and_listen()
            except Exception as e:
                logger.error("OrderBook WebSocket connection failed", error=str(e))
                
                if self.running:
                    logger.info("Reconnecting in {} seconds".format(self.reconnect_delay))
                    await asyncio.sleep(self.reconnect_delay)
                    
                    # Exponential backoff
                    self.reconnect_delay = min(self.reconnect_delay * 2, self.max_reconnect_delay)
    
    async def _connect_and_listen(self):
        """Connect to WebSocket and listen for messages"""
        streams = self._get_stream_names()
        stream_path = "/".join(streams)
        url = f"{self.base_url}/{stream_path}"
        
        logger.info("Connecting to OrderBook WebSocket", url=url)
        
        async with websockets.connect(url, ping_interval=20, ping_timeout=10) as websocket:
            self.websocket = websocket
            self.reconnect_delay = 1  # Reset delay on successful connection
            
            logger.info("OrderBook WebSocket connected successfully")
            
            async for message in websocket:
                if not self.running:
                    break
                
                try:
                    await self._process_message(message)
                except Exception as e:
                    logger.error("Error processing OrderBook message", error=str(e))
    
    async def _process_message(self, message: str):
        """Process incoming WebSocket message"""
        with OB_PROCESSING_TIME.time():
            try:
                data = json.loads(message)
                
                if 'stream' in data and 'data' in data:
                    stream = data['stream']
                    payload = data['data']
                    
                    if '@bookTicker' in stream:
                        await self._process_book_ticker(payload)
                
            except json.JSONDecodeError as e:
                logger.error("Invalid JSON in OrderBook message", error=str(e))
    
    async def _process_book_ticker(self, ticker_data: Dict):
        """Process book ticker (best bid/ask) data"""
        try:
            symbol = ticker_data['s'].upper()
            symbol_formatted = f"{symbol[:3]}/{symbol[3:]}"  # BTCUSDT -> BTC/USDT
            
            best_bid = float(ticker_data['b'])
            best_ask = float(ticker_data['a'])
            bid_qty = float(ticker_data['B'])
            ask_qty = float(ticker_data['A'])
            
            # Calculate spread in basis points
            mid_price = (best_bid + best_ask) / 2
            spread_bps = ((best_ask - best_bid) / mid_price) * 10000
            
            orderbook_data = {
                'symbol': symbol_formatted,
                'timestamp': get_current_utc_timestamp(),
                'best_bid': best_bid,
                'best_ask': best_ask,
                'bid_quantity': bid_qty,
                'ask_quantity': ask_qty,
                'spread_bps': spread_bps
            }
            
            await self.db_manager.insert_orderbook(orderbook_data)
            
            OB_MESSAGES_RECEIVED.labels(symbol=symbol_formatted).inc()
            OB_SPREAD_GAUGE.labels(symbol=symbol_formatted).inc(spread_bps)
            
            logger.debug("Processed orderbook data", 
                        symbol=symbol_formatted,
                        best_bid=best_bid,
                        best_ask=best_ask,
                        spread_bps=round(spread_bps, 2))
        
        except Exception as e:
            logger.error("Error processing book ticker data", error=str(e))
    
    async def stop(self):
        """Stop WebSocket connection"""
        logger.info("Stopping OrderBook WebSocket client")
        self.running = False
        
        if self.websocket:
            await self.websocket.close()
    
    def is_connected(self) -> bool:
        """Check if WebSocket is connected"""
        return self.websocket is not None and not self.websocket.closed