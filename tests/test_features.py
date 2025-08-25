"""
Test feature engineering functionality
"""

import pandas as pd
import pytest
from datetime import datetime, timedelta

from apps.features.indicators import TechnicalIndicators
from apps.features.datasets import DatasetBuilder


def create_test_ohlcv_data(length=100):
    """Create test OHLCV data"""
    
    dates = [datetime.utcnow() - timedelta(minutes=i) for i in range(length, 0, -1)]
    
    data = []
    base_price = 50000.0
    
    for i, date in enumerate(dates):
        price = base_price + (i % 20 - 10) * 100  # Oscillating pattern
        high = price * 1.01
        low = price * 0.99
        volume = 100 + (i % 30)
        
        data.append({
            'timestamp': date,
            'open': price,
            'high': high,
            'low': low,
            'close': price,
            'volume': volume
        })
    
    return pd.DataFrame(data)


def test_technical_indicators():
    """Test technical indicators calculation"""
    
    indicators = TechnicalIndicators()
    test_df = create_test_ohlcv_data(100)
    
    # Add indicators
    result_df = indicators.add_all_indicators(test_df)
    
    # Check that indicators were added
    expected_indicators = [
        'ema_9', 'ema_21', 'rsi', 'macd', 'macd_signal', 
        'atr', 'bb_upper', 'bb_lower', 'bb_middle'
    ]
    
    for indicator in expected_indicators:
        assert indicator in result_df.columns
    
    # Check that indicators have reasonable values
    assert result_df['rsi'].max() <= 100
    assert result_df['rsi'].min() >= 0
    assert result_df['atr'].min() >= 0
    assert (result_df['bb_upper'] >= result_df['bb_middle']).all()
    assert (result_df['bb_middle'] >= result_df['bb_lower']).all()


def test_dataset_builder():
    """Test dataset building functionality"""
    
    builder = DatasetBuilder()
    test_df = create_test_ohlcv_data(1000)  # Need more data for splits
    
    # Test time-aware splits
    train_data, val_data, test_data = builder.create_time_splits(test_df)
    
    # Check split sizes
    total_records = len(test_df)
    assert len(train_data) == int(total_records * 0.7)
    assert len(val_data) == int(total_records * 0.15)
    assert len(test_data) > 0
    
    # Check chronological order
    assert train_data['timestamp'].max() <= val_data['timestamp'].min()
    assert val_data['timestamp'].max() <= test_data['timestamp'].min()


def test_ml_feature_preparation():
    """Test ML feature preparation"""
    
    builder = DatasetBuilder()
    test_df = create_test_ohlcv_data(100)
    
    # Add some mock features
    test_df['rsi'] = 50.0
    test_df['ema_9'] = test_df['close']
    test_df['future_direction_5'] = [1, 0] * (len(test_df) // 2)
    
    # Prepare ML features
    X, y = builder.prepare_ml_features(test_df, target_column='future_direction_5')
    
    # Check output
    assert len(X) == len(y)
    assert len(X) > 0
    assert 'close' not in X.columns  # Should be excluded
    assert 'timestamp' not in X.columns  # Should be excluded


def test_sequence_creation():
    """Test sequence creation for LSTM"""
    
    builder = DatasetBuilder()
    test_df = create_test_ohlcv_data(200)
    
    # Add mock features and target
    test_df['feature1'] = range(len(test_df))
    test_df['feature2'] = range(len(test_df))
    test_df['future_direction_5'] = [1, 0] * (len(test_df) // 2)
    
    # Create sequences
    X_sequences, y_sequences = builder.create_sequences(
        test_df, sequence_length=60, target_column='future_direction_5'
    )
    
    # Check output shapes
    assert len(X_sequences) == len(y_sequences)
    assert X_sequences.shape[1] == 60  # Sequence length
    assert X_sequences.shape[2] > 0   # Number of features