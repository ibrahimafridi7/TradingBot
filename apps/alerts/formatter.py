"""
Alert message formatter for Telegram
"""

from datetime import datetime
from typing import Dict, Optional

import structlog

logger = structlog.get_logger(__name__)


class AlertFormatter:
    """Formats trading alerts for Telegram"""
    
    def __init__(self):
        self.emojis = {
            'long': '🟢',
            'short': '🔴',
            'profit': '💰',
            'loss': '📉',
            'warning': '⚠️',
            'error': '❌',
            'info': 'ℹ️',
            'success': '✅',
            'robot': '🤖',
            'chart': '📊',
            'money': '💵',
            'stop': '🛑',
            'target': '🎯'
        }
    
    def format_alert(self, alert_data: Dict) -> Optional[str]:
        """Format alert based on type"""
        
        alert_type = alert_data.get('type')
        
        if alert_type == 'trade':
            return self._format_trade_alert(alert_data)
        elif alert_type == 'risk':
            return self._format_risk_alert(alert_data)
        elif alert_type == 'system':
            return self._format_system_alert(alert_data)
        elif alert_type == 'daily_summary':
            return self._format_daily_summary(alert_data)
        else:
            logger.warning("Unknown alert type", alert_type=alert_type)
            return None
    
    def _format_trade_alert(self, alert_data: Dict) -> str:
        """Format trade entry/exit alert"""
        
        trade = alert_data.get('trade_data', {})
        
        symbol = trade.get('symbol', 'Unknown')
        side = trade.get('side', 'unknown')
        action = trade.get('action', 'entry')  # entry, exit, stop_loss, take_profit
        
        if action == 'entry':
            emoji = self.emojis['long'] if side == 'long' else self.emojis['short']
            title = f"{emoji} <b>ENTRY {side.upper()}</b>"
        elif action == 'exit':
            emoji = self.emojis['profit'] if trade.get('pnl', 0) > 0 else self.emojis['loss']
            title = f"{emoji} <b>EXIT {side.upper()}</b>"
        elif action == 'stop_loss':
            emoji = self.emojis['stop']
            title = f"{emoji} <b>STOP LOSS</b>"
        elif action == 'take_profit':
            emoji = self.emojis['target']
            title = f"{emoji} <b>TAKE PROFIT</b>"
        else:
            emoji = self.emojis['info']
            title = f"{emoji} <b>TRADE UPDATE</b>"
        
        message = f"{title}\n\n"
        message += f"<b>Symbol:</b> {symbol}\n"
        
        if 'price' in trade:
            message += f"<b>Price:</b> ${trade['price']:,.4f}\n"
        
        if 'size' in trade:
            message += f"<b>Size:</b> {trade['size']:,.4f}\n"
        
        if 'stop_loss' in trade and trade['stop_loss']:
            message += f"<b>Stop Loss:</b> ${trade['stop_loss']:,.4f}\n"
        
        if 'take_profit' in trade and trade['take_profit']:
            message += f"<b>Take Profit:</b> ${trade['take_profit']:,.4f}\n"
        
        if 'pnl' in trade:
            pnl = trade['pnl']
            pnl_emoji = self.emojis['profit'] if pnl > 0 else self.emojis['loss']
            message += f"<b>P&L:</b> {pnl_emoji} ${pnl:,.2f}\n"
        
        if 'strategy' in trade:
            message += f"<b>Strategy:</b> {trade['strategy']}\n"
        
        if 'rr_ratio' in trade:
            message += f"<b>R:R Ratio:</b> 1:{trade['rr_ratio']:.1f}\n"
        
        # Add timestamp
        timestamp = datetime.fromisoformat(alert_data.get('timestamp', datetime.utcnow().isoformat()))
        message += f"\n<i>{timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')}</i>"
        
        return message
    
    def _format_risk_alert(self, alert_data: Dict) -> str:
        """Format risk management alert"""
        
        risk_event = alert_data.get('risk_event', {})
        event_type = risk_event.get('type', 'unknown')
        
        if event_type == 'daily_loss_limit':
            emoji = self.emojis['error']
            title = f"{emoji} <b>DAILY LOSS LIMIT REACHED</b>"
        elif event_type == 'consecutive_losses':
            emoji = self.emojis['warning']
            title = f"{emoji} <b>CONSECUTIVE LOSSES LIMIT</b>"
        elif event_type == 'circuit_breaker':
            emoji = self.emojis['stop']
            title = f"{emoji} <b>CIRCUIT BREAKER ACTIVATED</b>"
        else:
            emoji = self.emojis['warning']
            title = f"{emoji} <b>RISK EVENT</b>"
        
        message = f"{title}\n\n"
        
        if 'description' in risk_event:
            message += f"{risk_event['description']}\n\n"
        
        if 'daily_pnl' in risk_event:
            message += f"<b>Daily P&L:</b> ${risk_event['daily_pnl']:,.2f}\n"
        
        if 'consecutive_losses' in risk_event:
            message += f"<b>Consecutive Losses:</b> {risk_event['consecutive_losses']}\n"
        
        if 'cooldown_minutes' in risk_event:
            message += f"<b>Cooldown:</b> {risk_event['cooldown_minutes']} minutes\n"
        
        message += f"\n{self.emojis['robot']} <i>Trading temporarily suspended for safety</i>"
        
        # Add timestamp
        timestamp = datetime.fromisoformat(alert_data.get('timestamp', datetime.utcnow().isoformat()))
        message += f"\n\n<i>{timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')}</i>"
        
        return message
    
    def _format_system_alert(self, alert_data: Dict) -> str:
        """Format system alert"""
        
        level = alert_data.get('level', 'info')
        message_text = alert_data.get('message', 'System notification')
        
        if level == 'error':
            emoji = self.emojis['error']
        elif level == 'warning':
            emoji = self.emojis['warning']
        elif level == 'success':
            emoji = self.emojis['success']
        else:
            emoji = self.emojis['info']
        
        message = f"{emoji} <b>SYSTEM ALERT</b>\n\n"
        message += f"{message_text}\n"
        
        # Add timestamp
        timestamp = datetime.fromisoformat(alert_data.get('timestamp', datetime.utcnow().isoformat()))
        message += f"\n<i>{timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')}</i>"
        
        return message
    
    def _format_daily_summary(self, alert_data: Dict) -> str:
        """Format daily trading summary"""
        
        summary = alert_data.get('summary_data', {})
        
        message = f"{self.emojis['chart']} <b>DAILY TRADING SUMMARY</b>\n\n"
        
        if 'total_trades' in summary:
            message += f"<b>Total Trades:</b> {summary['total_trades']}\n"
        
        if 'winning_trades' in summary and 'losing_trades' in summary:
            winning = summary['winning_trades']
            losing = summary['losing_trades']
            total = winning + losing
            win_rate = (winning / total * 100) if total > 0 else 0
            message += f"<b>Win Rate:</b> {win_rate:.1f}% ({winning}W/{losing}L)\n"
        
        if 'daily_pnl' in summary:
            pnl = summary['daily_pnl']
            pnl_emoji = self.emojis['profit'] if pnl > 0 else self.emojis['loss']
            message += f"<b>Daily P&L:</b> {pnl_emoji} ${pnl:,.2f}\n"
        
        if 'total_fees' in summary:
            message += f"<b>Total Fees:</b> ${summary['total_fees']:,.2f}\n"
        
        if 'max_drawdown' in summary:
            message += f"<b>Max Drawdown:</b> {summary['max_drawdown']*100:.1f}%\n"
        
        if 'active_strategy' in summary:
            message += f"<b>Active Strategy:</b> {summary['active_strategy']}\n"
        
        # Add timestamp
        timestamp = datetime.fromisoformat(alert_data.get('timestamp', datetime.utcnow().isoformat()))
        message += f"\n<i>{timestamp.strftime('%Y-%m-%d %H:%M:%S UTC')}</i>"
        
        return message