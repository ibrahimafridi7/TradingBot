"""
Binance WebSocket client for real-time kline and trade data
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Dict, List, Optional

import structlog
import websockets
from prometheus_client import Counter, Histogram

from shared.storage.db import DatabaseManager
from shared.utils.time import get_current_utc_timestamp

logger = structlog.get_logger(__name__)

# Prometheus metrics
WS_MESSAGES_RECEIVED = Counter('binance_ws_messages_received_total', 'WebSocket messages received', ['symbol', 'type'])
WS_PROCESSING_TIME = Histogram('binance_ws_processing_seconds', 'WebSocket message processing time')
WS_RECONNECTIONS = Counter('binance_ws_reconnections_total', 'WebSocket reconnection attempts')
WS_ERRORS = Counter('binance_ws_errors_total', 'WebSocket errors', ['error_type'])


class BinanceWebSocketClient:
    """Binance WebSocket client for real-time data"""
    
    def __init__(self, symbols: List[str], timeframe: str, db_manager: DatabaseManager):
        self.symbols = [s.replace('/', '').lower() for s in symbols]  # Convert BTC/USDT -> btcusdt
        self.timeframe = timeframe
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
        
        logger.info("Binance WebSocket client initialized", 
                   symbols=self.symbols, 
                   timeframe=timeframe,
                   testnet=self.use_testnet)
    
    def _get_stream_names(self) -> List[str]:
        """Generate stream names for subscription"""
        streams = []
        
        for symbol in self.symbols:
            # Kline streams for OHLCV data
            streams.append(f"{symbol}@kline_{self.timeframe}")
            # Trade streams for individual trades
            streams.append(f"{symbol}@trade")
        
        return streams
    
    async def start(self):
        """Start WebSocket connection with auto-reconnect"""
        self.running = True
        
        while self.running:
            try:
                await self._connect_and_listen()
            except Exception as e:
                logger.error("WebSocket connection failed", error=str(e))
                WS_ERRORS.labels(error_type="connection_failed").inc()
                
                if self.running:
                    logger.info("Reconnecting in {} seconds".format(self.reconnect_delay))
                    await asyncio.sleep(self.reconnect_delay)
                    
                    # Exponential backoff
                    self.reconnect_delay = min(self.reconnect_delay * 2, self.max_reconnect_delay)
                    WS_RECONNECTIONS.inc()
    
    async def _connect_and_listen(self):
        """Connect to WebSocket and listen for messages"""
        streams = self._get_stream_names()
        stream_path = "/".join(streams)
        url = f"{self.base_url}/{stream_path}"
        
        logger.info("Connecting to Binance WebSocket", url=url)
        
        async with websockets.connect(url, ping_interval=20, ping_timeout=10) as websocket:
            self.websocket = websocket
            self.reconnect_delay = 1  # Reset delay on successful connection
            
            logger.info("WebSocket connected successfully")
            
            async for message in websocket:
                if not self.running:
                    break
                
                try:
                    await self._process_message(message)
                except Exception as e:
                    logger.error("Error processing WebSocket message", error=str(e))
                    WS_ERRORS.labels(error_type="message_processing").inc()
    
    async def _process_message(self, message: str):
        """Process incoming WebSocket message"""
        with WS_PROCESSING_TIME.time():
            try:
                data = json.loads(message)
                
                if 'stream' in data and 'data' in data:
                    stream = data['stream']
                    payload = data['data']
                    
                    if '@kline_' in stream:
                        await self._process_kline(payload)
                    elif '@trade' in stream:
                        await self._process_trade(payload)
                
            except json.JSONDecodeError as e:
                logger.error("Invalid JSON in WebSocket message", error=str(e))
                WS_ERRORS.labels(error_type="json_decode").inc()
    
    async def _process_kline(self, kline_data: Dict):
        """Process kline (candlestick) data"""
        try:
            kline = kline_data['k']
            symbol = kline['s'].upper()
            
            # Convert to standard format
            symbol_formatted = f"{symbol[:3]}/{symbol[3:]}"  # BTCUSDT -> BTC/USDT
            
            # Only process closed candles for accuracy
            if kline['x']:  # x indicates if kline is closed
                ohlcv_data = {
                    'symbol': symbol_formatted,
                    'timeframe': self.timeframe,
                    'timestamp': datetime.fromtimestamp(kline['t'] / 1000, tz=timezone.utc),
                    'open': float(kline['o']),
                    'high': float(kline['h']),
                    'low': float(kline['l']),
                    'close': float(kline['c']),
                    'volume': float(kline['v'])
                }
                
                await self.db_manager.insert_ohlcv(ohlcv_data)
                
                WS_MESSAGES_RECEIVED.labels(symbol=symbol_formatted, type='kline').inc()
                
                logger.debug("Processed kline data", 
                           symbol=symbol_formatted, 
                           timestamp=ohlcv_data['timestamp'],
                           close=ohlcv_data['close'])
        
        except Exception as e:
            logger.error("Error processing kline data", error=str(e))
            WS_ERRORS.labels(error_type="kline_processing").inc()
    
    async def _process_trade(self, trade_data: Dict):
        """Process individual trade data"""
        try:
            symbol = trade_data['s'].upper()
            symbol_formatted = f"{symbol[:3]}/{symbol[3:]}"  # BTCUSDT -> BTC/USDT
            
            trade = {
                'symbol': symbol_formatted,
                'timestamp': datetime.fromtimestamp(trade_data['T'] / 1000, tz=timezone.utc),
                'price': float(trade_data['p']),
                'quantity': float(trade_data['q']),
                'side': 'buy' if trade_data['m'] else 'sell',  # m indicates if buyer is market maker
                'trade_id': str(trade_data['t'])
            }
            
            await self.db_manager.insert_trade(trade)
            
            WS_MESSAGES_RECEIVED.labels(symbol=symbol_formatted, type='trade').inc()
            
            logger.debug("Processed trade data", 
                        symbol=symbol_formatted, 
                        price=trade['price'],
                        quantity=trade['quantity'],
                        side=trade['side'])
        
        except Exception as e:
            logger.error("Error processing trade data", error=str(e))
            WS_ERRORS.labels(error_type="trade_processing").inc()
    
    async def stop(self):
        """Stop WebSocket connection"""
        logger.info("Stopping Binance WebSocket client")
        self.running = False
        
        if self.websocket:
            await self.websocket.close()
    
    def is_connected(self) -> bool:
        """Check if WebSocket is connected"""
        return self.websocket is not None and not self.websocket.closed