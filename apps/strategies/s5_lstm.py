"""
Strategy 5: LSTM Direction Prediction
Architecture: Single LSTM layer (32 units) + Dense output
Input: 60-bar lookback window of normalized features
Training: Early stopping, dropout regularization
CPU Optimized: Small model for fast inference
"""

import pickle
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.optim as optim
from sklearn.preprocessing import MinMaxScaler

from base import BaseStrategy, Signal


class LSTMModel(nn.Module):
    """Lightweight LSTM model for direction prediction"""
    
    def __init__(self, input_size: int, hidden_size: int = 32, num_layers: int = 1, dropout: float = 0.2):
        super(LSTMModel, self).__init__()
        
        self.hidden_size = hidden_size
        self.num_layers = num_layers
        
        self.lstm = nn.LSTM(input_size, hidden_size, num_layers, 
                           batch_first=True, dropout=dropout if num_layers > 1 else 0)
        self.dropout = nn.Dropout(dropout)
        self.fc = nn.Linear(hidden_size, 2)  # Binary classification
        self.softmax = nn.Softmax(dim=1)
    
    def forward(self, x):
        # Initialize hidden state
        h0 = torch.zeros(self.num_layers, x.size(0), self.hidden_size)
        c0 = torch.zeros(self.num_layers, x.size(0), self.hidden_size)
        
        # LSTM forward pass
        out, _ = self.lstm(x, (h0, c0))
        
        # Take the last output
        out = self.dropout(out[:, -1, :])
        out = self.fc(out)
        out = self.softmax(out)
        
        return out


class LSTMStrategy(BaseStrategy):
    """LSTM-based direction prediction strategy"""
    
    def __init__(self, config: Dict = None):
        default_config = {
            'sequence_length': 60,
            'hidden_size': 32,
            'num_layers': 1,
            'dropout': 0.2,
            'learning_rate': 0.001,
            'batch_size': 32,
            'epochs': 50,
            'retrain_frequency_days': 7,
            'prediction_threshold': 0.55,
            'min_confidence': 0.55,
            'atr_stop_multiplier': 1.5
        }
        
        if config:
            default_config.update(config)
        
        super().__init__("LSTM_DIRECTION", default_config)
        
        self.model = None
        self.scaler = MinMaxScaler()
        self.feature_columns = None
        self.last_training_date = None
        self.model_path = Path('/app/artifacts/lstm_model.pth')
        self.scaler_path = Path('/app/artifacts/lstm_scaler.pkl')
        self.metadata_path = Path('/app/artifacts/lstm_metadata.pkl')
        
        # Set device (CPU optimized)
        self.device = torch.device('cpu')
        
        # Load existing model if available
        self._load_model()
    
    def generate_signals(self, df: pd.DataFrame) -> List[Signal]:
        """Generate LSTM-based trading signals"""
        
        if len(df) < self.config['sequence_length'] + 100:
            self.logger.warning("Insufficient data for LSTM", records=len(df))
            return []
        
        # Check if model needs retraining
        if self._needs_retraining():
            self.logger.info("Retraining LSTM model")
            self._train_model(df)
        
        if self.model is None:
            self.logger.warning("No trained LSTM model available")
            return []
        
        # Prepare sequences for prediction
        sequences, timestamps, prices, symbols = self._prepare_sequences(df)
        
        if len(sequences) == 0:
            return []
        
        signals = []
        
        # Generate predictions
        self.model.eval()
        with torch.no_grad():
            for i, (sequence, timestamp, price, symbol) in enumerate(zip(sequences, timestamps, prices, symbols)):
                try:
                    # Convert to tensor
                    sequence_tensor = torch.FloatTensor(sequence).unsqueeze(0).to(self.device)
                    
                    # Make prediction
                    prediction = self.model(sequence_tensor)
                    up_probability = prediction[0][1].item()
                    
                    # Generate signal if probability exceeds threshold
                    if up_probability > self.config['prediction_threshold']:
                        signal = self._create_lstm_signal(df.iloc[-(len(sequences)-i)], 'long', 
                                                        up_probability, symbol)
                        if signal:
                            signals.append(signal)
                    
                    elif up_probability < (1 - self.config['prediction_threshold']):
                        signal = self._create_lstm_signal(df.iloc[-(len(sequences)-i)], 'short', 
                                                        1 - up_probability, symbol)
                        if signal:
                            signals.append(signal)
                
                except Exception as e:
                    self.logger.error("Error making LSTM prediction", error=str(e))
                    continue
        
        return signals
    
    def _prepare_sequences(self, df: pd.DataFrame) -> tuple:
        """Prepare sequences for LSTM prediction"""
        
        # Prepare features
        features_df = self._prepare_features(df)
        
        if self.feature_columns is None:
            # Define feature columns
            exclude_cols = ['timestamp', 'symbol', 'open', 'high', 'low', 'close', 'volume']
            self.feature_columns = [col for col in features_df.columns if col not in exclude_cols]
        
        # Extract features
        X = features_df[self.feature_columns].fillna(method='ffill').fillna(0)
        
        # Scale features
        X_scaled = self.scaler.transform(X)
        
        # Create sequences
        sequences = []
        timestamps = []
        prices = []
        symbols = []
        
        seq_len = self.config['sequence_length']
        
        # Only create sequences for recent data (last 10 bars)
        for i in range(max(seq_len, len(X) - 10), len(X)):
            if i >= seq_len:
                sequence = X_scaled[i-seq_len:i]
                sequences.append(sequence)
                timestamps.append(df.iloc[i]['timestamp'] if 'timestamp' in df.columns else datetime.utcnow())
                prices.append(df.iloc[i]['close'])
                symbols.append(df.iloc[i]['symbol'] if 'symbol' in df.columns else 'BTC/USDT')
        
        return sequences, timestamps, prices, symbols
    
    def _prepare_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Prepare features for LSTM model"""
        
        features_df = df.copy()
        
        # Price-based features
        features_df['returns'] = features_df['close'].pct_change()
        features_df['log_returns'] = np.log(features_df['close'] / features_df['close'].shift(1))
        
        # Moving averages (normalized)
        for period in [5, 10, 20]:
            ma = features_df['close'].rolling(period).mean()
            features_df[f'ma_{period}_ratio'] = features_df['close'] / ma
        
        # Volatility
        for period in [5, 10, 20]:
            features_df[f'volatility_{period}'] = features_df['returns'].rolling(period).std()
        
        # RSI (normalized)
        delta = features_df['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rs = gain / loss
        features_df['rsi_norm'] = (100 - (100 / (1 + rs))) / 100  # Normalize to 0-1
        
        # Volume features (normalized)
        volume_ma = features_df['volume'].rolling(20).mean()
        features_df['volume_ratio'] = features_df['volume'] / volume_ma
        
        # Price position in range
        high_20 = features_df['high'].rolling(20).max()
        low_20 = features_df['low'].rolling(20).min()
        features_df['price_position'] = (features_df['close'] - low_20) / (high_20 - low_20)
        
        # Momentum indicators
        for period in [3, 5, 10]:
            features_df[f'momentum_{period}'] = features_df['close'].pct_change(period)
        
        return features_df
    
    def _train_model(self, df: pd.DataFrame):
        """Train LSTM model"""
        
        try:
            # Prepare features and targets
            features_df = self._prepare_features(df)
            
            # Create target (next 5-period direction)
            features_df['target'] = (features_df['close'].pct_change(5).shift(-5) > 0).astype(int)
            
            # Define feature columns
            exclude_cols = ['timestamp', 'symbol', 'open', 'high', 'low', 'close', 'volume', 'target']
            self.feature_columns = [col for col in features_df.columns if col not in exclude_cols]
            
            # Prepare data
            X = features_df[self.feature_columns].fillna(method='ffill').fillna(0)
            y = features_df['target'].fillna(0)
            
            # Scale features
            X_scaled = self.scaler.fit_transform(X)
            
            # Create sequences
            sequences, targets = self._create_training_sequences(X_scaled, y.values)
            
            if len(sequences) < 100:
                self.logger.warning("Insufficient training sequences", sequences=len(sequences))
                return
            
            # Convert to tensors
            X_tensor = torch.FloatTensor(sequences).to(self.device)
            y_tensor = torch.LongTensor(targets).to(self.device)
            
            # Create model
            input_size = X_tensor.shape[2]
            self.model = LSTMModel(
                input_size=input_size,
                hidden_size=self.config['hidden_size'],
                num_layers=self.config['num_layers'],
                dropout=self.config['dropout']
            ).to(self.device)
            
            # Training setup
            criterion = nn.CrossEntropyLoss()
            optimizer = optim.Adam(self.model.parameters(), lr=self.config['learning_rate'])
            
            # Training loop
            batch_size = self.config['batch_size']
            epochs = self.config['epochs']
            
            self.model.train()
            for epoch in range(epochs):
                total_loss = 0
                
                # Mini-batch training
                for i in range(0, len(X_tensor), batch_size):
                    batch_X = X_tensor[i:i+batch_size]
                    batch_y = y_tensor[i:i+batch_size]
                    
                    optimizer.zero_grad()
                    outputs = self.model(batch_X)
                    loss = criterion(outputs, batch_y)
                    loss.backward()
                    optimizer.step()
                    
                    total_loss += loss.item()
                
                if epoch % 10 == 0:
                    avg_loss = total_loss / (len(X_tensor) // batch_size + 1)
                    self.logger.debug(f"Epoch {epoch}, Loss: {avg_loss:.4f}")
            
            # Save model
            self._save_model()
            
            self.last_training_date = datetime.utcnow()
            
            self.logger.info("LSTM model trained successfully",
                           sequences=len(sequences),
                           features=input_size,
                           epochs=epochs)
        
        except Exception as e:
            self.logger.error("Error training LSTM model", error=str(e))
    
    def _create_training_sequences(self, X_scaled: np.ndarray, y: np.ndarray) -> tuple:
        """Create training sequences"""
        
        sequences = []
        targets = []
        
        seq_len = self.config['sequence_length']
        
        for i in range(seq_len, len(X_scaled) - 5):  # -5 for target lookahead
            sequences.append(X_scaled[i-seq_len:i])
            targets.append(y[i])
        
        return np.array(sequences), np.array(targets)
    
    def _create_lstm_signal(self, bar: pd.Series, side: str, confidence: float, symbol: str) -> Optional[Signal]:
        """Create LSTM-based signal"""
        
        if confidence < self.config['min_confidence']:
            return None
        
        entry_price = bar['close']
        atr = bar.get('atr', entry_price * 0.02)  # Fallback ATR
        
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
                'lstm_confidence': confidence,
                'sequence_length': self.config['sequence_length'],
                'atr': atr
            }
        )
    
    def _needs_retraining(self) -> bool:
        """Check if model needs retraining"""
        
        if self.model is None or self.last_training_date is None:
            return True
        
        days_since_training = (datetime.utcnow() - self.last_training_date).days
        return days_since_training >= self.config['retrain_frequency_days']
    
    def _save_model(self):
        """Save trained model and metadata"""
        
        try:
            self.model_path.parent.mkdir(exist_ok=True)
            
            # Save model state
            torch.save(self.model.state_dict(), self.model_path)
            
            # Save scaler
            with open(self.scaler_path, 'wb') as f:
                pickle.dump(self.scaler, f)
            
            # Save metadata
            metadata = {
                'feature_columns': self.feature_columns,
                'last_training_date': self.last_training_date,
                'config': self.config,
                'input_size': len(self.feature_columns) if self.feature_columns else 0
            }
            
            with open(self.metadata_path, 'wb') as f:
                pickle.dump(metadata, f)
            
            self.logger.info("LSTM model saved successfully")
        
        except Exception as e:
            self.logger.error("Error saving LSTM model", error=str(e))
    
    def _load_model(self):
        """Load existing model and metadata"""
        
        try:
            if (self.model_path.exists() and self.scaler_path.exists() and 
                self.metadata_path.exists()):
                
                # Load metadata
                with open(self.metadata_path, 'rb') as f:
                    metadata = pickle.load(f)
                
                self.feature_columns = metadata['feature_columns']
                self.last_training_date = metadata.get('last_training_date')
                input_size = metadata.get('input_size', 10)
                
                # Create model
                self.model = LSTMModel(
                    input_size=input_size,
                    hidden_size=self.config['hidden_size'],
                    num_layers=self.config['num_layers'],
                    dropout=self.config['dropout']
                ).to(self.device)
                
                # Load model state
                self.model.load_state_dict(torch.load(self.model_path, map_location=self.device))
                
                # Load scaler
                with open(self.scaler_path, 'rb') as f:
                    self.scaler = pickle.load(f)
                
                self.logger.info("LSTM model loaded successfully",
                               features=len(self.feature_columns) if self.feature_columns else 0)
        
        except Exception as e:
            self.logger.warning("Could not load existing LSTM model", error=str(e))
            self.model = None