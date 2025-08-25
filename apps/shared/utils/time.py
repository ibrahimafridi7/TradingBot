"""
Shared time utilities for all services
"""

from datetime import datetime, timezone
from typing import Optional


def get_current_utc_timestamp() -> datetime:
    """Get current UTC timestamp"""
    return datetime.now(timezone.utc)


def timestamp_to_datetime(timestamp: float) -> datetime:
    """Convert Unix timestamp to datetime"""
    return datetime.fromtimestamp(timestamp, tz=timezone.utc)


def datetime_to_timestamp(dt: datetime) -> float:
    """Convert datetime to Unix timestamp"""
    return dt.timestamp()


def format_timestamp(dt: datetime, format_str: str = "%Y-%m-%d %H:%M:%S UTC") -> str:
    """Format datetime as string"""
    return dt.strftime(format_str)


def parse_timestamp(timestamp_str: str, format_str: str = "%Y-%m-%d %H:%M:%S") -> datetime:
    """Parse timestamp string to datetime"""
    dt = datetime.strptime(timestamp_str, format_str)
    return dt.replace(tzinfo=timezone.utc)


def is_market_hours() -> bool:
    """Check if it's market hours (crypto markets are 24/7)"""
    return True  # Crypto markets never close


def get_market_open_time() -> Optional[datetime]:
    """Get next market open time (not applicable for crypto)"""
    return None  # Crypto markets are always open