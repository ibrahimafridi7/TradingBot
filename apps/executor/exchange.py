"""
Exchange Manager - CCXT wrapper with safety features
"""

import asyncio
import os
from typing import Dict, Optional

import ccxt
import structlog

logger = structlog.get_logger(__name__)


class ExchangeManager:
    """Exchange manager with safety features"""
    
    def __init__(self):
        self.exchange = None
        self.exchange_name = os.getenv('EXCHANGE', 'binanceusdm')
        self.use_testnet = os.getenv('USE_TESTNET', 'true').lower() == 'true'
        self.mode = os.getenv('MODE', 'paper')
        
        logger.info("Exchange manager initialized",
                   exchange=self.exchange_name,
                   testnet=self.use_testnet,
                   mode=self.mode)
    
    async def initialize(self):
        """Initialize exchange connection"""
        
        if self.mode == 'paper':
            logger.info("Paper trading mode - no real exchange connection")
            return
        
        try:
            self.exchange = self._create_exchange()
            
            # Test connection
            await asyncio.get_event_loop().run_in_executor(
                None, self.exchange.load_markets
            )
            
            logger.info("Exchange connection established successfully")
        
        except Exception as e:
            logger.error("Failed to initialize exchange", error=str(e))
            raise
    
    def _create_exchange(self) -> ccxt.Exchange:
        """Create CCXT exchange instance"""
        
        if self.exchange_name == 'binanceusdm':
            return ccxt.binance({
                'apiKey': os.getenv('API_KEY'),
                'secret': os.getenv('API_SECRET'),
                'sandbox': self.use_testnet,
                'options': {'defaultType': 'future'},
                'rateLimit': 1200,
                'enableRateLimit': True,
            })
        else:
            raise ValueError(f"Unsupported exchange: {self.exchange_name}")
    
    async def place_market_order(self, symbol: str, side: str, amount: float) -> Optional[Dict]:
        """Place market order with safety checks"""
        
        if self.mode == 'paper':
            return self._simulate_order(symbol, side, amount)
        
        try:
            # Safety checks
            if amount <= 0:
                logger.error("Invalid order amount", amount=amount)
                return None
            
            # Place order
            order = await asyncio.get_event_loop().run_in_executor(
                None,
                self.exchange.create_market_order,
                symbol, side, amount
            )
            
            logger.info("Market order placed",
                       symbol=symbol,
                       side=side,
                       amount=amount,
                       order_id=order.get('id'))
            
            return order
        
        except Exception as e:
            logger.error("Error placing market order", error=str(e))
            return None
    
    async def get_current_price(self, symbol: str) -> Optional[float]:
        """Get current market price"""
        
        try:
            if self.mode == 'paper':
                # Return simulated price
                return 50000.0 if 'BTC' in symbol else 3000.0
            
            ticker = await asyncio.get_event_loop().run_in_executor(
                None, self.exchange.fetch_ticker, symbol
            )
            
            return ticker['last']
        
        except Exception as e:
            logger.error("Error getting current price", symbol=symbol, error=str(e))
            return None
    
    def _simulate_order(self, symbol: str, side: str, amount: float) -> Dict:
        """Simulate order for paper trading"""
        
        # Simulate realistic order result
        price = 50000.0 if 'BTC' in symbol else 3000.0
        
        return {
            'id': f'paper_{symbol}_{side}_{int(asyncio.get_event_loop().time())}',
            'symbol': symbol,
            'side': side,
            'amount': amount,
            'price': price,
            'average_price': price,
            'status': 'filled',
            'timestamp': asyncio.get_event_loop().time() * 1000,
            'fee': {'cost': amount * price * 0.0006, 'currency': 'USDT'}
        }
    
    async def is_healthy(self) -> bool:
        """Check exchange health"""
        
        if self.mode == 'paper':
            return True
        
        try:
            if not self.exchange:
                return False
            
            # Test with a simple API call
            await asyncio.get_event_loop().run_in_executor(
                None, self.exchange.fetch_status
            )
            
            return True
        
        except Exception:
            return False
    
    async def close(self):
        """Close exchange connection"""
        
        if self.exchange and hasattr(self.exchange, 'close'):
            await asyncio.get_event_loop().run_in_executor(
                None, self.exchange.close
            )