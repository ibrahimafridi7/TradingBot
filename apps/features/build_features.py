#!/usr/bin/env python3
"""
Feature Engineering Pipeline
Builds technical indicators and custom features from OHLCV data
"""

import asyncio
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd
import structlog
from prometheus_client import Counter, Histogram, start_http_server

from indicators import TechnicalIndicators
from datasets import DatasetBuilder
from shared.storage.db import DatabaseManager
from shared.utils.logging import setup_logging

logger = structlog.get_logger(__name__)

# Prometheus metrics
FEATURES_BUILT = Counter('features_built_total', 'Features built', ['symbol', 'status'])
FEATURE_BUILD_TIME = Histogram('feature_build_seconds', 'Feature building time', ['symbol'])


class FeatureBuilder:
    """Main feature building pipeline"""
    
    def __init__(self):
        self.db_manager = DatabaseManager()
        self.indicators = TechnicalIndicators()
        self.dataset_builder = DatasetBuilder()
        
        # Configuration
        self.symbols = os.getenv('SYMBOLS', 'BTC/USDT,ETH/USDT').split(',')
        self.timeframe = os.getenv('TIMEFRAME', '1m')
        self.lookback_days = int(os.getenv('FEATURE_LOOKBACK_DAYS', '30'))
        
        # Output paths
        self.data_dir = Path('/app/data')
        self.artifacts_dir = Path('/app/artifacts')
        
        # Create directories
        self.data_dir.mkdir(exist_ok=True)
        self.artifacts_dir.mkdir(exist_ok=True)
        
        logger.info("Feature builder initialized", 
                   symbols=self.symbols,
                   timeframe=self.timeframe,
                   lookback_days=self.lookback_days)
    
    async def build_all_features(self):
        """Build features for all symbols"""
        logger.info("Starting feature building pipeline")
        
        await self.db_manager.initialize()
        
        try:
            for symbol in self.symbols:
                await self._build_symbol_features(symbol)
            
            # Build combined dataset
            await self._build_combined_dataset()
            
            logger.info("Feature building pipeline completed successfully")
            
        except Exception as e:
            logger.error("Feature building pipeline failed", error=str(e))
            raise
        finally:
            await self.db_manager.close()
    
    async def _build_symbol_features(self, symbol: str):
        """Build features for a specific symbol"""
        with FEATURE_BUILD_TIME.labels(symbol=symbol).time():
            try:
                logger.info("Building features for symbol", symbol=symbol)
                
                # Fetch OHLCV data
                ohlcv_data = await self._fetch_ohlcv_data(symbol)
                
                if len(ohlcv_data) < 100:
                    logger.warning("Insufficient data for feature building", 
                                 symbol=symbol, 
                                 records=len(ohlcv_data))
                    FEATURES_BUILT.labels(symbol=symbol, status='insufficient_data').inc()
                    return
                
                # Convert to DataFrame
                df = pd.DataFrame(ohlcv_data)
                df = df.sort_values('timestamp').reset_index(drop=True)
                
                # Build technical indicators
                df = self.indicators.add_all_indicators(df)
                
                # Add custom features
                df = self._add_custom_features(df)
                
                # Add target variables for ML
                df = self._add_target_variables(df)
                
                # Save processed data
                output_file = self.data_dir / f"{symbol.replace('/', '_')}_{self.timeframe}_features.parquet"
                df.to_parquet(output_file, index=False)
                
                logger.info("Features built successfully", 
                          symbol=symbol, 
                          features=len(df.columns),
                          records=len(df),
                          output_file=str(output_file))
                
                FEATURES_BUILT.labels(symbol=symbol, status='success').inc()
                
            except Exception as e:
                logger.error("Error building features", symbol=symbol, error=str(e))
                FEATURES_BUILT.labels(symbol=symbol, status='error').inc()
                raise
    
    async def _fetch_ohlcv_data(self, symbol: str) -> List[Dict]:
        """Fetch OHLCV data from database"""
        # Calculate lookback period
        end_date = datetime.utcnow()
        start_date = end_date - timedelta(days=self.lookback_days)
        
        async with self.db_manager.pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT symbol, timestamp, open, high, low, close, volume
                FROM ohlcv 
                WHERE symbol = $1 AND timeframe = $2 
                AND timestamp >= $3 AND timestamp <= $4
                ORDER BY timestamp ASC
            """, symbol, self.timeframe, start_date, end_date)
            
            return [dict(row) for row in rows]
    
    def _add_custom_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add custom engineered features"""
        logger.debug("Adding custom features")
        
        # Price momentum features
        df['price_momentum_5'] = df['close'].pct_change(5)
        df['price_momentum_10'] = df['close'].pct_change(10)
        df['price_momentum_20'] = df['close'].pct_change(20)
        
        # Volume features
        df['volume_sma_20'] = df['volume'].rolling(20).mean()
        df['volume_ratio'] = df['volume'] / df['volume_sma_20']
        df['volume_momentum'] = df['volume'].pct_change(5)
        
        # Volatility features
        df['returns'] = df['close'].pct_change()
        df['volatility_5'] = df['returns'].rolling(5).std()
        df['volatility_20'] = df['returns'].rolling(20).std()
        df['volatility_ratio'] = df['volatility_5'] / df['volatility_20']
        
        # Price position features
        df['high_low_ratio'] = (df['high'] - df['low']) / df['close']
        df['close_position'] = (df['close'] - df['low']) / (df['high'] - df['low'])
        
        # Trend strength
        df['trend_strength'] = abs(df['ema_9'] - df['ema_21']) / df['close']
        
        # Support/Resistance levels (simplified)
        df['resistance_20'] = df['high'].rolling(20).max()
        df['support_20'] = df['low'].rolling(20).min()
        df['price_to_resistance'] = (df['resistance_20'] - df['close']) / df['close']
        df['price_to_support'] = (df['close'] - df['support_20']) / df['close']
        
        # Market regime indicators
        df['regime_trend'] = np.where(df['ema_9'] > df['ema_21'], 1, -1)
        df['regime_volatility'] = np.where(df['volatility_20'] > df['volatility_20'].rolling(50).mean(), 1, 0)
        
        # Time-based features
        df['hour'] = df['timestamp'].dt.hour
        df['day_of_week'] = df['timestamp'].dt.dayofweek
        df['is_weekend'] = (df['day_of_week'] >= 5).astype(int)
        
        logger.debug("Custom features added", new_features=20)
        return df
    
    def _add_target_variables(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add target variables for machine learning"""
        logger.debug("Adding target variables")
        
        # Future returns (for regression)
        for horizon in [1, 3, 5, 10]:
            df[f'future_return_{horizon}'] = df['close'].pct_change(horizon).shift(-horizon)
        
        # Direction prediction (for classification)
        df['future_direction_1'] = np.where(df['future_return_1'] > 0, 1, 0)
        df['future_direction_3'] = np.where(df['future_return_3'] > 0, 1, 0)
        df['future_direction_5'] = np.where(df['future_return_5'] > 0, 1, 0)
        
        # Volatility prediction
        df['future_volatility_5'] = df['returns'].rolling(5).std().shift(-5)
        
        # Threshold-based targets (for more robust classification)
        threshold = 0.002  # 0.2% threshold
        df['strong_up'] = (df['future_return_5'] > threshold).astype(int)
        df['strong_down'] = (df['future_return_5'] < -threshold).astype(int)
        df['sideways'] = ((df['future_return_5'] >= -threshold) & 
                         (df['future_return_5'] <= threshold)).astype(int)
        
        logger.debug("Target variables added")
        return df
    
    async def _build_combined_dataset(self):
        """Build combined dataset from all symbols"""
        logger.info("Building combined dataset")
        
        combined_data = []
        
        for symbol in self.symbols:
            file_path = self.data_dir / f"{symbol.replace('/', '_')}_{self.timeframe}_features.parquet"
            
            if file_path.exists():
                df = pd.read_parquet(file_path)
                df['symbol'] = symbol
                combined_data.append(df)
                logger.debug("Loaded symbol data", symbol=symbol, records=len(df))
        
        if combined_data:
            combined_df = pd.concat(combined_data, ignore_index=True)
            
            # Save combined dataset
            combined_file = self.data_dir / f"combined_{self.timeframe}_features.parquet"
            combined_df.to_parquet(combined_file, index=False)
            
            # Generate dataset splits
            train_data, val_data, test_data = self.dataset_builder.create_time_splits(combined_df)
            
            # Save splits
            train_data.to_parquet(self.data_dir / f"train_{self.timeframe}.parquet", index=False)
            val_data.to_parquet(self.data_dir / f"val_{self.timeframe}.parquet", index=False)
            test_data.to_parquet(self.data_dir / f"test_{self.timeframe}.parquet", index=False)
            
            # Save feature metadata
            feature_info = {
                'total_features': len(combined_df.columns),
                'total_records': len(combined_df),
                'symbols': self.symbols,
                'timeframe': self.timeframe,
                'train_records': len(train_data),
                'val_records': len(val_data),
                'test_records': len(test_data),
                'feature_columns': list(combined_df.columns),
                'created_at': datetime.utcnow().isoformat()
            }
            
            import json
            with open(self.artifacts_dir / 'feature_metadata.json', 'w') as f:
                json.dump(feature_info, f, indent=2)
            
            logger.info("Combined dataset created", 
                       total_records=len(combined_df),
                       features=len(combined_df.columns),
                       train_records=len(train_data),
                       val_records=len(val_data),
                       test_records=len(test_data))


async def main():
    """Main entry point"""
    setup_logging()
    
    # Start Prometheus metrics server
    start_http_server(8003)
    
    builder = FeatureBuilder()
    
    try:
        await builder.build_all_features()
        logger.info("Feature building completed successfully")
    except Exception as e:
        logger.error("Feature building failed", error=str(e))
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())