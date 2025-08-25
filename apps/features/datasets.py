"""
Dataset creation and splitting utilities
"""

from datetime import datetime, timedelta
from typing import Tuple

import numpy as np
import pandas as pd
import structlog

logger = structlog.get_logger(__name__)


class DatasetBuilder:
    """Builds training datasets with proper time-aware splits"""
    
    def __init__(self):
        logger.info("Dataset builder initialized")
    
    def create_time_splits(self, df: pd.DataFrame, 
                          train_ratio: float = 0.7, 
                          val_ratio: float = 0.15) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """Create time-aware train/validation/test splits"""
        logger.info("Creating time-aware dataset splits", 
                   total_records=len(df),
                   train_ratio=train_ratio,
                   val_ratio=val_ratio)
        
        # Sort by timestamp to ensure chronological order
        df_sorted = df.sort_values('timestamp').reset_index(drop=True)
        
        # Calculate split indices
        n_total = len(df_sorted)
        n_train = int(n_total * train_ratio)
        n_val = int(n_total * val_ratio)
        
        # Create splits (no shuffling to maintain temporal order)
        train_data = df_sorted.iloc[:n_train].copy()
        val_data = df_sorted.iloc[n_train:n_train + n_val].copy()
        test_data = df_sorted.iloc[n_train + n_val:].copy()
        
        logger.info("Dataset splits created",
                   train_records=len(train_data),
                   val_records=len(val_data),
                   test_records=len(test_data),
                   train_start=train_data['timestamp'].min(),
                   train_end=train_data['timestamp'].max(),
                   val_start=val_data['timestamp'].min(),
                   val_end=val_data['timestamp'].max(),
                   test_start=test_data['timestamp'].min(),
                   test_end=test_data['timestamp'].max())
        
        return train_data, val_data, test_data
    
    def create_walk_forward_splits(self, df: pd.DataFrame, 
                                  train_window_days: int = 30,
                                  test_window_days: int = 7,
                                  step_days: int = 1) -> list:
        """Create walk-forward analysis splits"""
        logger.info("Creating walk-forward splits",
                   train_window_days=train_window_days,
                   test_window_days=test_window_days,
                   step_days=step_days)
        
        df_sorted = df.sort_values('timestamp').reset_index(drop=True)
        
        splits = []
        start_date = df_sorted['timestamp'].min()
        end_date = df_sorted['timestamp'].max()
        
        current_date = start_date + timedelta(days=train_window_days)
        
        while current_date + timedelta(days=test_window_days) <= end_date:
            # Define train period
            train_start = current_date - timedelta(days=train_window_days)
            train_end = current_date
            
            # Define test period
            test_start = current_date
            test_end = current_date + timedelta(days=test_window_days)
            
            # Extract data
            train_mask = (df_sorted['timestamp'] >= train_start) & (df_sorted['timestamp'] < train_end)
            test_mask = (df_sorted['timestamp'] >= test_start) & (df_sorted['timestamp'] < test_end)
            
            train_split = df_sorted[train_mask].copy()
            test_split = df_sorted[test_mask].copy()
            
            if len(train_split) > 0 and len(test_split) > 0:
                splits.append({
                    'train': train_split,
                    'test': test_split,
                    'train_start': train_start,
                    'train_end': train_end,
                    'test_start': test_start,
                    'test_end': test_end
                })
            
            current_date += timedelta(days=step_days)
        
        logger.info("Walk-forward splits created", total_splits=len(splits))
        return splits
    
    def prepare_ml_features(self, df: pd.DataFrame, 
                           target_column: str = 'future_direction_5',
                           feature_columns: list = None) -> Tuple[pd.DataFrame, pd.Series]:
        """Prepare features and targets for machine learning"""
        logger.info("Preparing ML features", target=target_column)
        
        # Remove rows with NaN targets
        df_clean = df.dropna(subset=[target_column]).copy()
        
        if feature_columns is None:
            # Auto-select feature columns (exclude metadata and target columns)
            exclude_columns = [
                'timestamp', 'symbol', 'open', 'high', 'low', 'close', 'volume',
                'future_return_1', 'future_return_3', 'future_return_5', 'future_return_10',
                'future_direction_1', 'future_direction_3', 'future_direction_5',
                'future_volatility_5', 'strong_up', 'strong_down', 'sideways'
            ]
            
            feature_columns = [col for col in df_clean.columns if col not in exclude_columns]
        
        # Extract features and target
        X = df_clean[feature_columns].copy()
        y = df_clean[target_column].copy()
        
        # Handle remaining NaN values in features
        X = X.fillna(method='ffill').fillna(0)
        
        logger.info("ML features prepared",
                   features=len(feature_columns),
                   samples=len(X),
                   target_distribution=y.value_counts().to_dict())
        
        return X, y
    
    def create_sequences(self, df: pd.DataFrame, 
                        sequence_length: int = 60,
                        target_column: str = 'future_direction_5') -> Tuple[np.ndarray, np.ndarray]:
        """Create sequences for LSTM/RNN models"""
        logger.info("Creating sequences for time series models",
                   sequence_length=sequence_length,
                   target=target_column)
        
        # Prepare features
        X, y = self.prepare_ml_features(df, target_column)
        
        # Create sequences
        sequences = []
        targets = []
        
        for i in range(sequence_length, len(X)):
            # Get sequence of features
            sequence = X.iloc[i-sequence_length:i].values
            target = y.iloc[i]
            
            sequences.append(sequence)
            targets.append(target)
        
        X_sequences = np.array(sequences)
        y_sequences = np.array(targets)
        
        logger.info("Sequences created",
                   sequences=len(X_sequences),
                   sequence_shape=X_sequences.shape,
                   target_shape=y_sequences.shape)
        
        return X_sequences, y_sequences
    
    def balance_dataset(self, X: pd.DataFrame, y: pd.Series, 
                       method: str = 'undersample') -> Tuple[pd.DataFrame, pd.Series]:
        """Balance dataset for classification"""
        logger.info("Balancing dataset", method=method, original_distribution=y.value_counts().to_dict())
        
        if method == 'undersample':
            # Undersample majority class
            min_class_size = y.value_counts().min()
            
            balanced_indices = []
            for class_label in y.unique():
                class_indices = y[y == class_label].index
                sampled_indices = np.random.choice(class_indices, min_class_size, replace=False)
                balanced_indices.extend(sampled_indices)
            
            balanced_indices = sorted(balanced_indices)
            X_balanced = X.loc[balanced_indices]
            y_balanced = y.loc[balanced_indices]
        
        elif method == 'oversample':
            # Simple random oversampling
            max_class_size = y.value_counts().max()
            
            balanced_indices = []
            for class_label in y.unique():
                class_indices = y[y == class_label].index
                sampled_indices = np.random.choice(class_indices, max_class_size, replace=True)
                balanced_indices.extend(sampled_indices)
            
            X_balanced = X.loc[balanced_indices]
            y_balanced = y.loc[balanced_indices]
        
        else:
            raise ValueError(f"Unknown balancing method: {method}")
        
        logger.info("Dataset balanced", 
                   new_distribution=y_balanced.value_counts().to_dict(),
                   total_samples=len(y_balanced))
        
        return X_balanced, y_balanced