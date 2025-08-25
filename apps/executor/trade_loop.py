#!/usr/bin/env python3
"""
Trading Executor - Main trading loop with risk management
"""

import asyncio
import json
import os
import signal
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional

import structlog
from prometheus_client import Counter, Gauge, Histogram, start_http_server

from exchange import ExchangeManager
from guards import TradingGuards
from risk import RiskManager
from state import TradingState
from shared.storage.db import DatabaseManager
from shared.utils.logging import setup_logging

logger = structlog.get_logger(__name__)

# Prometheus metrics
TRADES_EXECUTED = Counter('trades_executed_total', 'Trades executed', ['symbol', 'side', 'status'])
CURRENT_PNL = Gauge('current_pnl_usd', 'Current P&L in USD')
CURRENT_POSITIONS = Gauge('current_positions', 'Number of open positions')
RISK_EVENTS = Counter('risk_events_total', 'Risk management events', ['event_type'])
EXECUTION_TIME = Histogram('trade_execution_seconds', 'Trade execution time')


class TradingExecutor:
    """Main trading executor with comprehensive risk management"""
    
    def __init__(self):
        self.db_manager = DatabaseManager()
        self.exchange_manager = ExchangeManager()
        self.risk_manager = RiskManager()
        self.trading_guards = TradingGuards()
        self.trading_state = TradingState()
        
        # Configuration
        self.mode = os.getenv('MODE', 'paper')  # paper|live
        self.symbols = os.getenv('SYMBOLS', 'BTC/USDT,ETH/USDT').split(',')
        self.loop_interval = int(os.getenv('EXECUTOR_LOOP_INTERVAL', '60'))  # seconds
        
        # Paths
        self.artifacts_dir = Path('/app/artifacts')
        self.strategy_selection_file = self.artifacts_dir / 'selected_strategy.json'
        
        # State
        self.running = False
        self.selected_strategy = None
        self.last_strategy_check = None
        
        logger.info("Trading executor initialized",
                   mode=self.mode,
                   symbols=self.symbols,
                   loop_interval=self.loop_interval)
    
    async def start(self):
        """Start the trading executor"""
        
        logger.info("Starting trading executor", mode=self.mode)
        
        try:
            # Initialize components
            await self.db_manager.initialize()
            await self.exchange_manager.initialize()
            await self.trading_state.initialize(self.db_manager)
            
            # Load strategy selection
            await self._load_strategy_selection()
            
            # Start main trading loop
            self.running = True
            
            tasks = [
                asyncio.create_task(self._main_trading_loop()),
                asyncio.create_task(self._health_check_server()),
                asyncio.create_task(self._metrics_update_loop()),
            ]
            
            logger.info("Trading executor started successfully")
            
            # Wait for all tasks
            await asyncio.gather(*tasks, return_exceptions=True)
        
        except Exception as e:
            logger.error("Error starting trading executor", error=str(e))
            raise
    
    async def stop(self):
        """Stop the trading executor"""
        
        logger.info("Stopping trading executor")
        self.running = False
        
        # Close all open positions if in live mode
        if self.mode == 'live':
            await self._emergency_close_all_positions()
        
        # Cleanup
        await self.exchange_manager.close()
        await self.db_manager.close()
        
        logger.info("Trading executor stopped")
    
    async def _main_trading_loop(self):
        """Main trading loop"""
        
        while self.running:
            try:
                loop_start = datetime.utcnow()
                
                # Check strategy selection (reload if needed)
                await self._check_strategy_selection()
                
                # Skip trading if no strategy selected or paper_only flag
                if not self.selected_strategy or self.selected_strategy.get('paper_only', True):
                    if self.mode == 'live':
                        logger.warning("No strategy selected or paper_only flag set - skipping live trading")
                    await asyncio.sleep(self.loop_interval)
                    continue
                
                # Pre-trading safety checks
                if not await self.trading_guards.pre_trade_checks():
                    logger.warning("Pre-trade checks failed - skipping this cycle")
                    await asyncio.sleep(self.loop_interval)
                    continue
                
                # Check risk limits
                if not await self.risk_manager.check_risk_limits():
                    logger.warning("Risk limits exceeded - skipping trading")
                    RISK_EVENTS.labels(event_type='risk_limit_exceeded').inc()
                    await asyncio.sleep(self.loop_interval)
                    continue
                
                # Process each symbol
                for symbol in self.symbols:
                    try:
                        await self._process_symbol(symbol)
                    except Exception as e:
                        logger.error("Error processing symbol", symbol=symbol, error=str(e))
                
                # Update trading state
                await self.trading_state.update_state()
                
                # Calculate sleep time to maintain consistent loop timing
                loop_duration = (datetime.utcnow() - loop_start).total_seconds()
                sleep_time = max(0, self.loop_interval - loop_duration)
                
                if sleep_time > 0:
                    await asyncio.sleep(sleep_time)
            
            except Exception as e:
                logger.error("Error in main trading loop", error=str(e))
                await asyncio.sleep(60)  # Wait before retrying
    
    async def _process_symbol(self, symbol: str):
        """Process trading signals for a specific symbol"""
        
        try:
            # Check if we already have a position for this symbol
            current_position = await self.trading_state.get_position(symbol)
            
            if current_position:
                # Manage existing position
                await self._manage_existing_position(current_position)
            else:
                # Look for new entry signals
                await self._check_entry_signals(symbol)
        
        except Exception as e:
            logger.error("Error processing symbol", symbol=symbol, error=str(e))
    
    async def _check_entry_signals(self, symbol: str):
        """Check for new entry signals"""
        
        try:
            # Get recent market data
            market_data = await self._get_recent_market_data(symbol)
            
            if market_data is None or len(market_data) < 50:
                logger.debug("Insufficient market data", symbol=symbol)
                return
            
            # Generate signals using selected strategy
            # Note: In a real implementation, you would load and run the actual strategy
            # For now, we'll simulate signal generation
            
            signals = await self._generate_signals(symbol, market_data)
            
            for signal in signals:
                if signal['type'] in ['entry_long', 'entry_short']:
                    # Validate signal
                    if await self._validate_signal(signal):
                        # Execute trade
                        await self._execute_entry_trade(signal)
        
        except Exception as e:
            logger.error("Error checking entry signals", symbol=symbol, error=str(e))
    
    async def _manage_existing_position(self, position: Dict):
        """Manage existing position (check SL/TP, trailing stops, etc.)"""
        
        try:
            symbol = position['symbol']
            
            # Get current market price
            current_price = await self.exchange_manager.get_current_price(symbol)
            
            if current_price is None:
                logger.warning("Could not get current price", symbol=symbol)
                return
            
            # Check stop loss and take profit
            should_close, reason = self._should_close_position(position, current_price)
            
            if should_close:
                await self._execute_exit_trade(position, current_price, reason)
        
        except Exception as e:
            logger.error("Error managing position", position=position, error=str(e))
    
    def _should_close_position(self, position: Dict, current_price: float) -> tuple:
        """Check if position should be closed"""
        
        side = position['side']
        entry_price = position['entry_price']
        stop_loss = position['stop_loss']
        take_profit = position['take_profit']
        
        if side == 'long':
            if current_price <= stop_loss:
                return True, 'stop_loss'
            elif current_price >= take_profit:
                return True, 'take_profit'
        else:  # short
            if current_price >= stop_loss:
                return True, 'stop_loss'
            elif current_price <= take_profit:
                return True, 'take_profit'
        
        # Check position timeout (24 hours default)
        position_age = datetime.utcnow() - position['opened_at']
        if position_age > timedelta(hours=24):
            return True, 'timeout'
        
        return False, None
    
    async def _execute_entry_trade(self, signal: Dict):
        """Execute entry trade with full risk management"""
        
        with EXECUTION_TIME.time():
            try:
                symbol = signal['symbol']
                side = signal['side']
                entry_price = signal['price']
                
                # Calculate position size
                position_size = await self.risk_manager.calculate_position_size(
                    symbol, entry_price, signal['stop_loss']
                )
                
                if position_size <= 0:
                    logger.warning("Invalid position size calculated", signal=signal)
                    return
                
                # Execute trade
                if self.mode == 'paper':
                    order_result = await self._execute_paper_trade(signal, position_size)
                else:
                    order_result = await self.exchange_manager.place_market_order(
                        symbol, side, position_size
                    )
                
                if order_result and order_result.get('status') == 'filled':
                    # Record position
                    position = {
                        'symbol': symbol,
                        'side': side,
                        'size': position_size,
                        'entry_price': order_result['average_price'],
                        'stop_loss': signal['stop_loss'],
                        'take_profit': signal['take_profit'],
                        'strategy': self.selected_strategy.get('name', 'unknown'),
                        'opened_at': datetime.utcnow(),
                        'order_id': order_result.get('id'),
                        'mode': self.mode
                    }
                    
                    await self.trading_state.add_position(position)
                    
                    # Place OCO orders for SL/TP
                    await self._place_oco_orders(position)
                    
                    TRADES_EXECUTED.labels(symbol=symbol, side=side, status='success').inc()
                    
                    logger.info("Entry trade executed successfully",
                              symbol=symbol,
                              side=side,
                              size=position_size,
                              price=order_result['average_price'],
                              mode=self.mode)
                else:
                    TRADES_EXECUTED.labels(symbol=symbol, side=side, status='failed').inc()
                    logger.error("Entry trade failed", signal=signal, result=order_result)
            
            except Exception as e:
                logger.error("Error executing entry trade", signal=signal, error=str(e))
                TRADES_EXECUTED.labels(symbol=signal['symbol'], side=signal['side'], status='error').inc()
    
    async def _execute_exit_trade(self, position: Dict, exit_price: float, reason: str):
        """Execute exit trade"""
        
        with EXECUTION_TIME.time():
            try:
                symbol = position['symbol']
                side = 'sell' if position['side'] == 'long' else 'buy'
                size = position['size']
                
                # Execute trade
                if self.mode == 'paper':
                    order_result = await self._execute_paper_exit(position, exit_price, reason)
                else:
                    order_result = await self.exchange_manager.place_market_order(
                        symbol, side, size
                    )
                
                if order_result and order_result.get('status') == 'filled':
                    # Calculate P&L
                    pnl = self._calculate_pnl(position, order_result['average_price'])
                    
                    # Update position
                    position.update({
                        'exit_price': order_result['average_price'],
                        'exit_reason': reason,
                        'closed_at': datetime.utcnow(),
                        'pnl': pnl,
                        'status': 'closed'
                    })
                    
                    await self.trading_state.close_position(position)
                    
                    TRADES_EXECUTED.labels(symbol=symbol, side=side, status='success').inc()
                    
                    logger.info("Exit trade executed successfully",
                              symbol=symbol,
                              reason=reason,
                              pnl=pnl,
                              mode=self.mode)
                else:
                    logger.error("Exit trade failed", position=position, result=order_result)
            
            except Exception as e:
                logger.error("Error executing exit trade", position=position, error=str(e))
    
    async def _load_strategy_selection(self):
        """Load strategy selection from artifacts"""
        
        try:
            if self.strategy_selection_file.exists():
                with open(self.strategy_selection_file, 'r') as f:
                    self.selected_strategy = json.load(f)
                
                logger.info("Strategy selection loaded",
                          strategy=self.selected_strategy.get('selected_strategy'),
                          paper_only=self.selected_strategy.get('paper_only', True))
            else:
                logger.warning("No strategy selection file found")
                self.selected_strategy = {'paper_only': True}
        
        except Exception as e:
            logger.error("Error loading strategy selection", error=str(e))
            self.selected_strategy = {'paper_only': True}
    
    async def _check_strategy_selection(self):
        """Check if strategy selection needs to be reloaded"""
        
        try:
            if (self.last_strategy_check is None or 
                datetime.utcnow() - self.last_strategy_check > timedelta(minutes=5)):
                
                await self._load_strategy_selection()
                self.last_strategy_check = datetime.utcnow()
        
        except Exception as e:
            logger.error("Error checking strategy selection", error=str(e))
    
    async def _health_check_server(self):
        """Health check HTTP server"""
        
        from aiohttp import web
        
        async def health_check(request):
            """Health check endpoint"""
            status = {
                'status': 'healthy' if self.running else 'unhealthy',
                'timestamp': datetime.utcnow().isoformat(),
                'mode': self.mode,
                'selected_strategy': self.selected_strategy.get('selected_strategy') if self.selected_strategy else None,
                'open_positions': len(await self.trading_state.get_all_positions()),
                'services': {
                    'exchange': await self.exchange_manager.is_healthy(),
                    'database': await self.db_manager.is_healthy(),
                    'risk_manager': self.risk_manager.is_healthy()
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
        
        site = web.TCPSite(runner, '0.0.0.0', 8002)
        await site.start()
        
        logger.info("Health check server started on port 8002")
        
        # Keep the server running
        while self.running:
            await asyncio.sleep(1)
        
        await runner.cleanup()
    
    async def _metrics_update_loop(self):
        """Update Prometheus metrics periodically"""
        
        while self.running:
            try:
                # Update position count
                positions = await self.trading_state.get_all_positions()
                CURRENT_POSITIONS.set(len(positions))
                
                # Update current P&L
                total_pnl = sum(pos.get('unrealized_pnl', 0) for pos in positions)
                CURRENT_PNL.set(total_pnl)
                
                await asyncio.sleep(30)  # Update every 30 seconds
            
            except Exception as e:
                logger.error("Error updating metrics", error=str(e))
                await asyncio.sleep(60)


async def main():
    """Main entry point"""
    setup_logging()
    
    # Start Prometheus metrics server
    start_http_server(8002)
    
    executor = TradingExecutor()
    
    # Setup signal handlers for graceful shutdown
    def signal_handler(signum, frame):
        logger.info("Received shutdown signal", signal=signum)
        asyncio.create_task(executor.stop())
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    try:
        await executor.start()
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt")
    except Exception as e:
        logger.error("Trading executor failed", error=str(e))
        sys.exit(1)
    finally:
        await executor.stop()


if __name__ == "__main__":
    asyncio.run(main())