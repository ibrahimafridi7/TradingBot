"""
Walk-forward analysis for strategy validation
"""

from datetime import datetime, timedelta
from typing import Dict, List

import pandas as pd
import structlog

from base import StrategyMetrics
from metrics import BacktestEngine

logger = structlog.get_logger(__name__)


class WalkForwardAnalysis:
    """Walk-forward analysis for robust strategy validation"""
    
    def __init__(self):
        self.backtest_engine = BacktestEngine()
        
        # Walk-forward parameters
        self.train_window_days = 30  # 30 days training window
        self.test_window_days = 7    # 7 days testing window
        self.step_days = 1           # 1 day step forward
        
        logger.info("Walk-forward analysis initialized",
                   train_window=self.train_window_days,
                   test_window=self.test_window_days,
                   step_days=self.step_days)
    
    def run_walkforward(self, strategy, df: pd.DataFrame) -> Dict:
        """Run walk-forward analysis on a strategy"""
        
        if len(df) < (self.train_window_days + self.test_window_days) * 24 * 60:  # Assuming 1m data
            logger.warning("Insufficient data for walk-forward analysis", records=len(df))
            return {}
        
        logger.info("Starting walk-forward analysis", strategy=strategy.name)
        
        # Create walk-forward splits
        splits = self._create_walkforward_splits(df)
        
        if len(splits) < 5:  # Need minimum number of splits
            logger.warning("Insufficient walk-forward splits", splits=len(splits))
            return {}
        
        # Run analysis on each split
        split_results = []
        
        for i, split in enumerate(splits):
            try:
                result = self._run_split_analysis(strategy, split, i)
                if result:
                    split_results.append(result)
            
            except Exception as e:
                logger.error("Error in walk-forward split", split=i, error=str(e))
        
        if not split_results:
            logger.warning("No valid walk-forward results")
            return {}
        
        # Aggregate results
        aggregated_results = self._aggregate_walkforward_results(split_results)
        
        logger.info("Walk-forward analysis completed",
                   strategy=strategy.name,
                   splits=len(split_results),
                   avg_win_rate=aggregated_results.get('avg_win_rate'),
                   avg_profit_factor=aggregated_results.get('avg_profit_factor'))
        
        return aggregated_results
    
    def _create_walkforward_splits(self, df: pd.DataFrame) -> List[Dict]:
        """Create walk-forward time splits"""
        
        splits = []
        
        # Ensure we have timestamp column
        if 'timestamp' not in df.columns:
            logger.error("DataFrame missing timestamp column")
            return splits
        
        df_sorted = df.sort_values('timestamp').reset_index(drop=True)
        
        start_date = df_sorted['timestamp'].min()
        end_date = df_sorted['timestamp'].max()
        
        current_date = start_date + timedelta(days=self.train_window_days)
        
        while current_date + timedelta(days=self.test_window_days) <= end_date:
            # Define periods
            train_start = current_date - timedelta(days=self.train_window_days)
            train_end = current_date
            test_start = current_date
            test_end = current_date + timedelta(days=self.test_window_days)
            
            # Extract data
            train_mask = (df_sorted['timestamp'] >= train_start) & (df_sorted['timestamp'] < train_end)
            test_mask = (df_sorted['timestamp'] >= test_start) & (df_sorted['timestamp'] < test_end)
            
            train_data = df_sorted[train_mask].copy()
            test_data = df_sorted[test_mask].copy()
            
            # Only include splits with sufficient data
            if len(train_data) > 100 and len(test_data) > 10:
                splits.append({
                    'train_data': train_data,
                    'test_data': test_data,
                    'train_start': train_start,
                    'train_end': train_end,
                    'test_start': test_start,
                    'test_end': test_end
                })
            
            current_date += timedelta(days=self.step_days)
        
        logger.info("Walk-forward splits created", total_splits=len(splits))
        return splits
    
    def _run_split_analysis(self, strategy, split: Dict, split_index: int) -> Dict:
        """Run analysis on a single walk-forward split"""
        
        train_data = split['train_data']
        test_data = split['test_data']
        
        try:
            # Generate signals on test data (using strategy trained on train data if applicable)
            # For ML strategies, they should retrain on train_data
            # For rule-based strategies, they use the same rules
            
            signals = strategy.generate_signals(test_data)
            
            if not signals:
                logger.debug("No signals generated", split=split_index)
                return None
            
            # Simulate trades
            trades = self.backtest_engine.simulate_trades(signals, test_data)
            
            if not trades:
                logger.debug("No trades executed", split=split_index)
                return None
            
            # Calculate metrics
            metrics = StrategyMetrics.calculate_metrics(trades)
            
            result = {
                'split_index': split_index,
                'train_start': split['train_start'],
                'train_end': split['train_end'],
                'test_start': split['test_start'],
                'test_end': split['test_end'],
                'signals': len(signals),
                'trades': len(trades),
                'metrics': metrics
            }
            
            logger.debug("Split analysis completed",
                        split=split_index,
                        trades=len(trades),
                        win_rate=metrics.get('win_rate'))
            
            return result
        
        except Exception as e:
            logger.error("Error in split analysis", split=split_index, error=str(e))
            return None
    
    def _aggregate_walkforward_results(self, split_results: List[Dict]) -> Dict:
        """Aggregate results from all walk-forward splits"""
        
        if not split_results:
            return {}
        
        # Collect metrics from all splits
        all_metrics = [result['metrics'] for result in split_results]
        
        # Calculate aggregate statistics
        aggregated = {
            'total_splits': len(split_results),
            'total_signals': sum(result['signals'] for result in split_results),
            'total_trades': sum(result['trades'] for result in split_results),
        }
        
        # Aggregate key metrics
        metric_keys = ['win_rate', 'profit_factor', 'max_drawdown', 'sharpe_ratio', 
                      'total_pnl', 'avg_win', 'avg_loss', 'avg_risk_reward']
        
        for key in metric_keys:
            values = [m.get(key, 0) for m in all_metrics if m.get(key) is not None]
            
            if values:
                aggregated[f'avg_{key}'] = sum(values) / len(values)
                aggregated[f'std_{key}'] = pd.Series(values).std()
                aggregated[f'min_{key}'] = min(values)
                aggregated[f'max_{key}'] = max(values)
        
        # Calculate consistency metrics
        win_rates = [m.get('win_rate', 0) for m in all_metrics]
        profit_factors = [m.get('profit_factor', 0) for m in all_metrics]
        
        # Percentage of profitable periods
        profitable_periods = sum(1 for pf in profit_factors if pf > 1.0)
        aggregated['profitable_periods_pct'] = profitable_periods / len(profit_factors) if profit_factors else 0
        
        # Consistency score (lower standard deviation is better)
        if len(win_rates) > 1:
            win_rate_consistency = 1 - (pd.Series(win_rates).std() / pd.Series(win_rates).mean()) if pd.Series(win_rates).mean() > 0 else 0
            aggregated['win_rate_consistency'] = max(0, min(1, win_rate_consistency))
        
        # Overall stability score
        stability_factors = [
            aggregated.get('profitable_periods_pct', 0),
            aggregated.get('win_rate_consistency', 0),
            min(1.0, aggregated.get('avg_profit_factor', 0) / 2.0),  # Normalize to 0-1
            max(0, 1 - abs(aggregated.get('avg_max_drawdown', 1)))  # Lower drawdown is better
        ]
        
        aggregated['stability_score'] = sum(stability_factors) / len(stability_factors)
        
        # Add split details
        aggregated['split_results'] = split_results
        
        return aggregated