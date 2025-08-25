#!/usr/bin/env python3
"""
Telegram Bot for Trading Alerts
"""

import asyncio
import json
import os
import sys
from datetime import datetime
from typing import Dict, Optional

import redis
import structlog
from telegram import Bot
from telegram.error import TelegramError

from formatter import AlertFormatter
from shared.utils.logging import setup_logging

logger = structlog.get_logger(__name__)


class TelegramAlertsBot:
    """Telegram bot for trading alerts"""
    
    def __init__(self):
        self.bot_token = os.getenv('TELEGRAM_BOT_TOKEN')
        self.chat_id = os.getenv('TELEGRAM_CHAT_ID')
        self.enabled = os.getenv('TELEGRAM_ENABLED', 'false').lower() == 'true'
        
        if not self.bot_token or not self.chat_id:
            logger.warning("Telegram bot not configured - alerts disabled")
            self.enabled = False
        
        self.bot = None
        self.redis_client = None
        self.formatter = AlertFormatter()
        
        # Rate limiting
        self.max_alerts_per_hour = int(os.getenv('MAX_ALERTS_PER_HOUR', '10'))
        self.alert_count = 0
        self.last_reset = datetime.utcnow()
        
        logger.info("Telegram alerts bot initialized", 
                   enabled=self.enabled,
                   max_alerts_per_hour=self.max_alerts_per_hour)
    
    async def start(self):
        """Start the alerts bot"""
        
        if not self.enabled:
            logger.info("Telegram alerts disabled")
            return
        
        try:
            # Initialize bot
            self.bot = Bot(token=self.bot_token)
            
            # Initialize Redis connection
            redis_url = os.getenv('REDIS_URL', 'redis://redis:6379/0')
            self.redis_client = redis.from_url(redis_url, decode_responses=True)
            
            # Test connections
            await self._test_connections()
            
            # Start listening for alerts
            await self._listen_for_alerts()
        
        except Exception as e:
            logger.error("Error starting Telegram bot", error=str(e))
            raise
    
    async def _test_connections(self):
        """Test bot and Redis connections"""
        
        try:
            # Test Telegram bot
            bot_info = await self.bot.get_me()
            logger.info("Telegram bot connected", bot_name=bot_info.first_name)
            
            # Test Redis
            self.redis_client.ping()
            logger.info("Redis connection established")
            
            # Send startup message
            await self.send_alert({
                'type': 'system',
                'message': '🤖 Trading bot started successfully',
                'timestamp': datetime.utcnow().isoformat()
            })
        
        except Exception as e:
            logger.error("Connection test failed", error=str(e))
            raise
    
    async def _listen_for_alerts(self):
        """Listen for alerts from Redis queue"""
        
        logger.info("Starting alert listener")
        
        while True:
            try:
                # Check rate limiting
                await self._check_rate_limit()
                
                # Listen for alerts on Redis
                # In a real implementation, use Redis pub/sub or queue
                # For now, simulate periodic checking
                
                await asyncio.sleep(10)  # Check every 10 seconds
                
            except Exception as e:
                logger.error("Error in alert listener", error=str(e))
                await asyncio.sleep(60)  # Wait before retrying
    
    async def send_alert(self, alert_data: Dict) -> bool:
        """Send alert via Telegram"""
        
        if not self.enabled:
            return False
        
        try:
            # Check rate limiting
            if not await self._check_rate_limit():
                logger.warning("Rate limit exceeded - skipping alert")
                return False
            
            # Format message
            message = self.formatter.format_alert(alert_data)
            
            if not message:
                logger.warning("Empty message - skipping alert")
                return False
            
            # Send message
            await self.bot.send_message(
                chat_id=self.chat_id,
                text=message,
                parse_mode='HTML'
            )
            
            self.alert_count += 1
            
            logger.info("Alert sent successfully", 
                       alert_type=alert_data.get('type'),
                       message_length=len(message))
            
            return True
        
        except TelegramError as e:
            logger.error("Telegram error sending alert", error=str(e))
            return False
        
        except Exception as e:
            logger.error("Error sending alert", error=str(e))
            return False
    
    async def _check_rate_limit(self) -> bool:
        """Check if we're within rate limits"""
        
        now = datetime.utcnow()
        
        # Reset counter every hour
        if (now - self.last_reset).total_seconds() >= 3600:
            self.alert_count = 0
            self.last_reset = now
        
        return self.alert_count < self.max_alerts_per_hour
    
    async def send_trade_alert(self, trade_data: Dict):
        """Send trade-specific alert"""
        
        alert = {
            'type': 'trade',
            'trade_data': trade_data,
            'timestamp': datetime.utcnow().isoformat()
        }
        
        await self.send_alert(alert)
    
    async def send_risk_alert(self, risk_event: Dict):
        """Send risk management alert"""
        
        alert = {
            'type': 'risk',
            'risk_event': risk_event,
            'timestamp': datetime.utcnow().isoformat()
        }
        
        await self.send_alert(alert)
    
    async def send_system_alert(self, message: str, level: str = 'info'):
        """Send system alert"""
        
        alert = {
            'type': 'system',
            'message': message,
            'level': level,
            'timestamp': datetime.utcnow().isoformat()
        }
        
        await self.send_alert(alert)
    
    async def send_daily_summary(self, summary_data: Dict):
        """Send daily trading summary"""
        
        alert = {
            'type': 'daily_summary',
            'summary_data': summary_data,
            'timestamp': datetime.utcnow().isoformat()
        }
        
        await self.send_alert(alert)


async def main():
    """Main entry point"""
    
    setup_logging()
    
    bot = TelegramAlertsBot()
    
    try:
        await bot.start()
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt")
    except Exception as e:
        logger.error("Telegram bot failed", error=str(e))
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())