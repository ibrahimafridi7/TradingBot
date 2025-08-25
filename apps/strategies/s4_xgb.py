"""
Strategy 4: XGBoost Classification
Features: 20+ engineered features (momentum, volatility, regime indicators)
Model: Lightweight XGBoost (max_depth=3, n_estimators=100)
Entry: Probability > 0.55 (configurable threshold)
Retraining: Weekly on rolling 3-month window
"""

import pickle
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.model_selection import TimeSeriesSplit
from sklearn.preprocessing import StandardScaler

from base import BaseStrategy, Signal


class XGBoostStrategy(BaseStrategy):
    """XGBoost classification strategy"""
    
    def __init__(self, config: Dict = None):
        default_config = {
            'lookback_periods': 60,
            'prediction_threshold': 0.55,
            'retrain_frequency_days': 7,
            'max_depth': 3,
            'n_estimators': 100,
            'learning_rate': 0.1,
            'min_confidence': 0.55,
            'atr_stop_multiplier': 1.5
        }
        
        if config:
            default_config.update(config)
        
        super().__init__("XGB_CLASSIFIER", default_config)
        
        self.model = None
        self.scaler = StandardScaler()
        self.feature_columns = None
        self.last_training_date = None
        self.model_path = Path('/app/artifacts/xgb_model.pkl')
        self.scaler_path = Path('/app/artifacts/xgb_scaler.pkl')
        
        # Load existing model if available
        self._load_model()
    
    def generate_signals(self, df: pd.DataFrame) -> List[Signal]:
        """Generate ML-based trading signals"""
        
        if len(df) < self.config['lookback_periods'] + 50:
            self.logger.warning("Insufficient data for XGBoost", records=len(df))
            return []
        
        # Check if model needs retraining
        if self._needs_retraining():
            self.logger.info("Retraining XGBoost model")
            self._train_model(df)
        
        if self.model is None:
            self.logger.warning("No trained model available")
            return []
        
        # Prepare features for prediction
        features_df = self._prepare_features(df)
        
        if features_df.empty or self.feature_columns is None:
            return []
        
        signals = []
        
        # Generate predictions for recent data
        for i in range(len(features_df) - 10, len(features_df)):
            if i < self.config['lookback_periods']:
                continue
            
            current_bar = df.iloc[i]
            feature_row = features_df.iloc[i:i+1][self.feature_columns]
            
            if feature_row.isna().any().any():
                continue
            
            # Scale features
            try:
                features_scaled = self.scaler.transform(feature_row)
                
                # Make prediction
                prediction_proba = self.model.predict_proba(features_scaled)[0]
                
                # Get probability of upward movement (class 1)
                up_probability = prediction_proba[1] if len(prediction_proba) > 1 else 0.5
                
                # Generate signal if probability exceeds threshold
                if up_probability > self.config['prediction_threshold']:
                    signal = self._create_ml_signal(current_bar, 'long', up_probability,
                                                  df.iloc[i]['symbol'] if 'symbol' in df.columns else 'BTC/USDT')
                    if signal:
                        signals.append(signal)
                
                elif up_probability < (1 - self.config['prediction_threshold']):
                    signal = self._create_ml_signal(current_bar, 'short', 1 - up_probability,
                                                  df.iloc[i]['symbol'] if 'symbol' in df.columns else 'BTC/USDT')
                    if signal:
                        signals.append(signal)
            
            except Exception as e:
                self.logger.error("Error making prediction", error=str(e))
                continue
        
        return signals
    
    def _prepare_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Prepare features for ML model"""
        
        features_df = df.copy()
        
        # Price momentum features
        for period in [5, 10, 20]:
            features_df[f'momentum_{period}'] = features_df['close'].pct_change(period)
        
        # Volatility features
        returns = features_df['close'].pct_change()
        for period in [5, 10, 20]:
            features_df[f'volatility_{period}'] = returns.rolling(period).std()
        
        # Technical indicators (ensure they exist)
        if 'rsi' not in features_df.columns:
            delta = features_df['close'].diff()
            gain = (delta.where(delta > 0, 0)).rolling(14).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
            rs = gain / loss
            features_df['rsi'] = 100 - (100 / (1 + rs))
        
        # Moving averages
        for period in [9, 21, 50]:
            features_df[f'sma_{period}'] = features_df['close'].rolling(period).mean()
            features_df[f'price_to_sma_{period}'] = features_df['close'] / features_df[f'sma_{period}']
        
        # Volume features
        features_df['volume_sma_20'] = features_df['volume'].rolling(20).mean()
        features_df['volume_ratio'] = features_df['volume'] / features_df['volume_sma_20']
        
        # ATR
        if 'atr' not in features_df.columns:
            high_low = features_df['high'] - features_df['low']
            high_close = np.abs(features_df['high'] - features_df['close'].shift())
            low_close = np.abs(features_df['low'] - features_df['close'].shift())
            ranges = pd.concat([high_low, high_close, low_close], axis=1)
            true_range = ranges.max(axis=1)
            features_df['atr'] = true_range.rolling(14).mean()
        
        # Price position features
        features_df['high_low_ratio'] = (features_df['high'] - features_df['low']) / features_df['close']
        features_df['close_position'] = (features_df['close'] - features_df['low']) / (features_df['high'] - features_df['low'])
        
        # Regime indicators
        features_df['trend_up'] = (features_df['close'] > features_df['sma_20']).astype(int)
        features_df['vol_regime'] = (features_df['volatility_20'] > features_df['volatility_20'].rolling(50).mean()).astype(int)
        
        return features_df
    
    def _train_model(self, df: pd.DataFrame):
        """Train XGBoost model"""
        
        try:
            # Prepare features and targets
            features_df = self._prepare_features(df)
            
            # Create target variable (next 5-period return direction)
            features_df['target'] = (features_df['close'].pct_change(5).shift(-5) > 0).astype(int)
            
            # Select feature columns
            exclude_cols = ['timestamp', 'symbol', 'open', 'high', 'low', 'close', 'volume', 'target']
            self.feature_columns = [col for col in features_df.columns if col not in exclude_cols]
            
            # Prepare training data
            X = features_df[self.feature_columns].fillna(0)
            y = features_df['target'].fillna(0)
            
            # Remove rows with NaN targets
            valid_mask = ~y.isna()
            X = X[valid_mask]
            y = y[valid_mask]
            
            if len(X) < 100:
                self.logger.warning("Insufficient training data", samples=len(X))
                return
            
            # Time series split for validation
            tscv = TimeSeriesSplit(n_splits=3)
            
            # Scale features
            X_scaled = self.scaler.fit_transform(X)
            
            # Train XGBoost model
            self.model = xgb.XGBClassifier(
                max_depth=self.config['max_depth'],
                n_estimators=self.config['n_estimators'],
                learning_rate=self.config['learning_rate'],
                random_state=42,
                n_jobs=-1
            )
            
            self.model.fit(X_scaled, y)
            
            # Save model and scaler
            self._save_model()
            
            self.last_training_date = datetime.utcnow()
            
            self.logger.info("XGBoost model trained successfully",
                           features=len(self.feature_columns),
                           samples=len(X),
                           feature_importance=dict(zip(self.feature_columns, 
                                                     self.model.feature_importances_[:5])))
        
        except Exception as e:
            self.logger.error("Error training XGBoost model", error=str(e))
    
    def _create_ml_signal(self, bar: pd.Series, side: str, confidence: float, symbol: str) -> Optional[Signal]:
        """Create ML-based signal"""
        
        if confidence < self.config['min_confidence']:
            return None
        
        entry_price = bar['close']
        atr = bar.get('atr', entry_price * 0.02)  # Fallback to 2% if ATR not available
        
        # Calculate stop loss and take profit
        stop_loss, take_profit = self.calculate_stop_take_profit(
            entry_price, side, atr, self.config['atr_stop_multiplier']
        )
        
        return Signal(
            timestamp=bar['timestamp'] if 'timestamp' in bar else datetime.utcnow(),
            symbol=symbol,
            signal_type=f'entry_{side}',
            price=entry_price,
            confidence=confidence,
            stop_loss=stop_loss,
            take_profit=take_profit,
            metadata={
                'strategy': self.name,
                'ml_confidence': confidence,
                'atr': atr,
                'model_features': len(self.feature_columns) if self.feature_columns else 0
            }
        )
    
    def _needs_retraining(self) -> bool:
        """Check if model needs retraining"""
        
        if self.model is None or self.last_training_date is None:
            return True
        
        days_since_training = (datetime.utcnow() - self.last_training_date).days
        return days_since_training >= self.config['retrain_frequency_days']
    
    def _save_model(self):
        """Save trained model and scaler"""
        
        try:
            self.model_path.parent.mkdir(exist_ok=True)
            
            with open(self.model_path, 'wb') as f:
                pickle.dump({
                    'model': self.model,
                    'feature_columns': self.feature_columns,
                    'last_training_date': self.last_training_date,
                    'config': self.config
                }, f)
            
            with open(self.scaler_path, 'wb') as f:
                pickle.dump(self.scaler, f)
            
            self.logger.info("Model saved successfully")
        
        except Exception as e:
            self.logger.error("Error saving model", error=str(e))
    
    def _load_model(self):
        """Load existing model and scaler"""
        
        try:
            if self.model_path.exists() and self.scaler_path.exists():
                with open(self.model_path, 'rb') as f:
                    model_data = pickle.load(f)
                
                self.model = model_data['model']
                self.feature_columns = model_data['feature_columns']
                self.last_training_date = model_data.get('last_training_date')
                
                with open(self.scaler_path, 'rb') as f:
                    self.scaler = pickle.load(f)
                
                self.logger.info("Model loaded successfully",
                               features=len(self.feature_columns) if self.feature_columns else 0)
        
        except Exception as e:
            self.logger.warning("Could not load existing model", error=str(e))
            self.model = None