#!/usr/bin/env python3
"""
Strategy Runner - Backtests all strategies and selects the best one
"""

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

import pandas as pd
import structlog
from prometheus_client import Counter, Histogram, start_http_server

from base import StrategyMetrics
from metrics import BacktestEngine
from s1_ema_rsi_macd import EmaRsiMacdStrategy
from s2_atr_breakout import AtrBreakoutStrategy
from s3_bb_meanrev import BollingerMeanRevStrategy
from s4_xgb import XGBoostStrategy
from s5_lstm import LSTMStrategy
from shared.storage.db import DatabaseManager
from shared.utils.logging import setup_logging
from walkforward import WalkForwardAnalysis

logger = structlog.get_logger(__name__)

# Prometheus metrics
BACKTESTS_RUN = Counter('backtests_run_total', 'Backtests executed', ['strategy', 'status'])
BACKTEST_TIME = Histogram('backtest_duration_seconds', 'Backtest execution time', ['strategy'])


class StrategyRunner:
    """Runs backtests on all strategies and selects the best one"""
    
    def __init__(self):
        self.db_manager = DatabaseManager()
        self.backtest_engine = BacktestEngine()
        self.walkforward = WalkForwardAnalysis()
        
        # Configuration
        self.symbols = os.getenv('SYMBOLS', 'BTC/USDT,ETH/USDT').split(',')
        self.timeframe = os.getenv('TIMEFRAME', '1m')
        self.lookback_months = int(os.getenv('BACKTEST_LOOKBACK_MONTHS', '6'))
        
        # Selection criteria (HARD THRESHOLDS)
        self.selection_criteria = {
            'min_win_rate': float(os.getenv('MIN_WIN_RATE', '0.52')),
            'min_profit_factor': float(os.getenv('MIN_PROFIT_FACTOR', '1.2')),
            'max_drawdown': float(os.getenv('MAX_DRAWDOWN', '0.20')),
            'min_sharpe': float(os.getenv('MIN_SHARPE', '1.0')),
            'min_trades': int(os.getenv('MIN_TRADES', '50')),
            'min_avg_rr': float(os.getenv('MIN_AVG_RR', '1.8'))
        }
        
        # Output paths
        self.artifacts_dir = Path('/app/artifacts')
        self.reports_dir = Path('/app/reports')
        
        # Create directories
        self.artifacts_dir.mkdir(exist_ok=True)
        self.reports_dir.mkdir(exist_ok=True)
        
        logger.info("Strategy runner initialized", 
                   symbols=self.symbols,
                   timeframe=self.timeframe,
                   lookback_months=self.lookback_months,
                   selection_criteria=self.selection_criteria)
    
    async def run_all_backtests(self):
        """Run backtests on all strategies and select the best one"""
        
        logger.info("Starting comprehensive strategy backtesting")
        
        await self.db_manager.initialize()
        
        try:
            # Initialize strategies
            strategies = self._initialize_strategies()
            
            # Fetch market data
            market_data = await self._fetch_market_data()
            
            if not market_data:
                logger.error("No market data available for backtesting")
                self._create_fallback_selection()
                return
            
            # Run backtests for each strategy
            backtest_results = {}
            
            for strategy_name, strategy in strategies.items():
                logger.info("Running backtest", strategy=strategy_name)
                
                try:
                    with BACKTEST_TIME.labels(strategy=strategy_name).time():
                        result = await self._run_strategy_backtest(strategy, market_data)
                    
                    if result:
                        backtest_results[strategy_name] = result
                        BACKTESTS_RUN.labels(strategy=strategy_name, status='success').inc()
                        
                        logger.info("Backtest completed", 
                                  strategy=strategy_name,
                                  total_trades=result['metrics']['total_trades'],
                                  win_rate=result['metrics']['win_rate'],
                                  profit_factor=result['metrics']['profit_factor'])
                    else:
                        BACKTESTS_RUN.labels(strategy=strategy_name, status='failed').inc()
                
                except Exception as e:
                    logger.error("Backtest failed", strategy=strategy_name, error=str(e))
                    BACKTESTS_RUN.labels(strategy=strategy_name, status='error').inc()
            
            # Select best strategy
            selected_strategy = self._select_best_strategy(backtest_results)
            
            # Generate reports
            self._generate_reports(backtest_results, selected_strategy)
            
            # Save selection decision
            self._save_strategy_selection(selected_strategy, backtest_results)
            
            logger.info("Strategy selection completed", 
                       selected_strategy=selected_strategy['name'] if selected_strategy else None,
                       total_strategies_tested=len(backtest_results))
        
        except Exception as e:
            logger.error("Strategy runner failed", error=str(e))
            self._create_fallback_selection()
            raise
        finally:
            await self.db_manager.close()
    
    def _initialize_strategies(self) -> Dict:
        """Initialize all trading strategies"""
        
        # Load strategy configurations from config file
        config_path = Path('/app/configs/config.yaml')
        strategy_configs = {}
        
        if config_path.exists():
            import yaml
            with open(config_path, 'r') as f:
                config = yaml.safe_load(f)
                strategy_configs = config.get('strategies', {})
        
        strategies = {
            's1_ema_rsi_macd': EmaRsiMacdStrategy(strategy_configs.get('s1_ema_rsi_macd')),
            's2_atr_breakout': AtrBreakoutStrategy(strategy_configs.get('s2_atr_breakout')),
            's3_bb_meanrev': BollingerMeanRevStrategy(strategy_configs.get('s3_bb_meanrev')),
            's4_xgb': XGBoostStrategy(strategy_configs.get('s4_xgb')),
            's5_lstm': LSTMStrategy(strategy_configs.get('s5_lstm'))
        }
        
        logger.info("Strategies initialized", strategies=list(strategies.keys()))
        return strategies
    
    async def _fetch_market_data(self) -> Dict[str, pd.DataFrame]:
        """Fetch market data for backtesting"""
        
        market_data = {}
        
        # Calculate date range
        end_date = datetime.utcnow()
        start_date = end_date - timedelta(days=self.lookback_months * 30)
        
        for symbol in self.symbols:
            try:
                async with self.db_manager.pool.acquire() as conn:
                    rows = await conn.fetch("""
                        SELECT timestamp, open, high, low, close, volume
                        FROM ohlcv 
                        WHERE symbol = $1 AND timeframe = $2 
                        AND timestamp >= $3 AND timestamp <= $4
                        ORDER BY timestamp ASC
                    """, symbol, self.timeframe, start_date, end_date)
                    
                    if rows:
                        df = pd.DataFrame([dict(row) for row in rows])
                        df['symbol'] = symbol
                        market_data[symbol] = df
                        
                        logger.info("Market data loaded", 
                                  symbol=symbol, 
                                  records=len(df),
                                  start_date=df['timestamp'].min(),
                                  end_date=df['timestamp'].max())
                    else:
                        logger.warning("No market data found", symbol=symbol)
            
            except Exception as e:
                logger.error("Error fetching market data", symbol=symbol, error=str(e))
        
        return market_data
    
    async def _run_strategy_backtest(self, strategy, market_data: Dict[str, pd.DataFrame]) -> Dict:
        """Run backtest for a single strategy"""
        
        all_trades = []
        all_signals = []
        
        for symbol, df in market_data.items():
            if len(df) < 100:  # Minimum data requirement
                continue
            
            try:
                # Generate signals
                signals = strategy.generate_signals(df)
                all_signals.extend(signals)
                
                # Run backtest
                trades = self.backtest_engine.simulate_trades(signals, df)
                all_trades.extend(trades)
                
            except Exception as e:
                logger.error("Error in strategy backtest", 
                           strategy=strategy.name, 
                           symbol=symbol, 
                           error=str(e))
        
        if not all_trades:
            logger.warning("No trades generated", strategy=strategy.name)
            return None
        
        # Calculate metrics
        metrics = StrategyMetrics.calculate_metrics(all_trades)
        
        return {
            'strategy': strategy.name,
            'config': strategy.get_strategy_params(),
            'signals': len(all_signals),
            'trades': all_trades,
            'metrics': metrics
        }
    
    def _select_best_strategy(self, backtest_results: Dict) -> Dict:
        """Select the best strategy based on criteria"""
        
        logger.info("Selecting best strategy", 
                   candidates=len(backtest_results),
                   criteria=self.selection_criteria)
        
        qualified_strategies = []
        
        for strategy_name, result in backtest_results.items():
            metrics = result['metrics']
            
            # Check if strategy meets all criteria
            meets_criteria = (
                metrics.get('win_rate', 0) >= self.selection_criteria['min_win_rate'] and
                metrics.get('profit_factor', 0) >= self.selection_criteria['min_profit_factor'] and
                abs(metrics.get('max_drawdown', 1)) <= self.selection_criteria['max_drawdown'] and
                metrics.get('sharpe_ratio', 0) >= self.selection_criteria['min_sharpe'] and
                metrics.get('total_trades', 0) >= self.selection_criteria['min_trades'] and
                metrics.get('avg_risk_reward', 0) >= self.selection_criteria['min_avg_rr']
            )
            
            if meets_criteria:
                qualified_strategies.append({
                    'name': strategy_name,
                    'result': result,
                    'score': self._calculate_strategy_score(metrics)
                })
                
                logger.info("Strategy qualified", 
                          strategy=strategy_name,
                          win_rate=metrics.get('win_rate'),
                          profit_factor=metrics.get('profit_factor'),
                          max_drawdown=metrics.get('max_drawdown'),
                          sharpe_ratio=metrics.get('sharpe_ratio'))
            else:
                logger.info("Strategy disqualified", 
                          strategy=strategy_name,
                          win_rate=metrics.get('win_rate'),
                          profit_factor=metrics.get('profit_factor'),
                          max_drawdown=metrics.get('max_drawdown'),
                          sharpe_ratio=metrics.get('sharpe_ratio'))
        
        if not qualified_strategies:
            logger.warning("No strategies met the qualification criteria")
            return None
        
        # Select strategy with highest score
        best_strategy = max(qualified_strategies, key=lambda x: x['score'])
        
        logger.info("Best strategy selected", 
                   strategy=best_strategy['name'],
                   score=best_strategy['score'])
        
        return best_strategy
    
    def _calculate_strategy_score(self, metrics: Dict) -> float:
        """Calculate composite score for strategy ranking"""
        
        # Weighted scoring system
        score = (
            metrics.get('win_rate', 0) * 0.2 +
            min(metrics.get('profit_factor', 0) / 2, 1.0) * 0.3 +
            max(0, 1 - abs(metrics.get('max_drawdown', 1))) * 0.2 +
            min(metrics.get('sharpe_ratio', 0) / 2, 1.0) * 0.2 +
            min(metrics.get('avg_risk_reward', 0) / 3, 1.0) * 0.1
        )
        
        return score
    
    def _save_strategy_selection(self, selected_strategy: Dict, all_results: Dict):
        """Save strategy selection decision"""
        
        selection_data = {
            'timestamp': datetime.utcnow().isoformat(),
            'selection_criteria': self.selection_criteria,
            'total_strategies_tested': len(all_results),
            'qualified_strategies': 1 if selected_strategy else 0,
            'selected_strategy': selected_strategy['name'] if selected_strategy else None,
            'paper_only': selected_strategy is None,  # CRITICAL: Stay in paper if no strategy qualifies
            'results_summary': {}
        }
        
        # Add summary of all results
        for strategy_name, result in all_results.items():
            selection_data['results_summary'][strategy_name] = {
                'metrics': result['metrics'],
                'qualified': strategy_name == (selected_strategy['name'] if selected_strategy else None)
            }
        
        # Add selected strategy details
        if selected_strategy:
            selection_data['selected_strategy_details'] = {
                'config': selected_strategy['result']['config'],
                'metrics': selected_strategy['result']['metrics'],
                'score': selected_strategy['score']
            }
        
        # Save to artifacts
        output_file = self.artifacts_dir / 'selected_strategy.json'
        with open(output_file, 'w') as f:
            json.dump(selection_data, f, indent=2, default=str)
        
        logger.info("Strategy selection saved", 
                   output_file=str(output_file),
                   paper_only=selection_data['paper_only'])
    
    def _create_fallback_selection(self):
        """Create fallback selection when backtesting fails"""
        
        fallback_data = {
            'timestamp': datetime.utcnow().isoformat(),
            'selected_strategy': None,
            'paper_only': True,  # SAFETY: Always paper mode on failure
            'error': 'Backtesting failed - staying in paper mode for safety',
            'selection_criteria': self.selection_criteria
        }
        
        output_file = self.artifacts_dir / 'selected_strategy.json'
        with open(output_file, 'w') as f:
            json.dump(fallback_data, f, indent=2)
        
        logger.warning("Fallback selection created - paper mode only")
    
    def _generate_reports(self, backtest_results: Dict, selected_strategy: Dict):
        """Generate backtest reports"""
        
        try:
            # Create summary report
            summary = {
                'timestamp': datetime.utcnow().isoformat(),
                'strategies_tested': len(backtest_results),
                'selected_strategy': selected_strategy['name'] if selected_strategy else None,
                'results': {}
            }
            
            for strategy_name, result in backtest_results.items():
                summary['results'][strategy_name] = result['metrics']
            
            # Save summary
            with open(self.reports_dir / 'backtest_summary.json', 'w') as f:
                json.dump(summary, f, indent=2, default=str)
            
            logger.info("Backtest reports generated", 
                       report_dir=str(self.reports_dir))
        
        except Exception as e:
            logger.error("Error generating reports", error=str(e))


async def main():
    """Main entry point"""
    setup_logging()
    
    # Start Prometheus metrics server
    start_http_server(8004)
    
    runner = StrategyRunner()
    
    try:
        await runner.run_all_backtests()
        logger.info("Strategy runner completed successfully")
    except Exception as e:
        logger.error("Strategy runner failed", error=str(e))
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())