#!/usr/bin/env python3
"""
FastAPI REST API for trading platform
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import structlog
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from starlette.responses import Response

from schemas import *
from services import TradingService
from shared.storage.db import DatabaseManager
from shared.utils.logging import setup_logging

# Setup logging
setup_logging()
logger = structlog.get_logger(__name__)

# Initialize FastAPI app
app = FastAPI(
    title="Crypto AI Trading Platform API",
    description="REST API for crypto AI trading platform",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize services
db_manager = DatabaseManager()
trading_service = TradingService(db_manager)


@app.on_event("startup")
async def startup_event():
    """Initialize services on startup"""
    await db_manager.initialize()
    logger.info("API server started successfully")


@app.on_event("shutdown")
async def shutdown_event():
    """Cleanup on shutdown"""
    await db_manager.close()
    logger.info("API server shutdown")


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Health check endpoint"""
    
    db_healthy = await db_manager.is_healthy()
    
    return HealthResponse(
        status="healthy" if db_healthy else "unhealthy",
        timestamp=datetime.utcnow(),
        services={
            "database": db_healthy,
            "api": True
        }
    )


@app.get("/metrics")
async def metrics():
    """Prometheus metrics endpoint"""
    return Response(
        content=generate_latest().decode('utf-8'),
        media_type=CONTENT_TYPE_LATEST
    )


@app.get("/symbols", response_model=List[str])
async def get_symbols():
    """Get available trading symbols"""
    symbols = os.getenv('SYMBOLS', 'BTC/USDT,ETH/USDT').split(',')
    return symbols


@app.get("/positions", response_model=List[PositionResponse])
async def get_positions():
    """Get current open positions"""
    try:
        positions = await trading_service.get_open_positions()
        return [PositionResponse(**pos) for pos in positions]
    except Exception as e:
        logger.error("Error getting positions", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/positions/{symbol}", response_model=Optional[PositionResponse])
async def get_position(symbol: str):
    """Get position for specific symbol"""
    try:
        position = await trading_service.get_position(symbol)
        return PositionResponse(**position) if position else None
    except Exception as e:
        logger.error("Error getting position", symbol=symbol, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/orders", response_model=List[OrderResponse])
async def get_orders(limit: int = 100):
    """Get recent orders"""
    try:
        orders = await trading_service.get_recent_orders(limit)
        return [OrderResponse(**order) for order in orders]
    except Exception as e:
        logger.error("Error getting orders", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/pnl", response_model=PnLResponse)
async def get_pnl():
    """Get P&L summary"""
    try:
        pnl_data = await trading_service.get_pnl_summary()
        return PnLResponse(**pnl_data)
    except Exception as e:
        logger.error("Error getting P&L", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/metrics/trading", response_model=TradingMetricsResponse)
async def get_trading_metrics():
    """Get trading performance metrics"""
    try:
        metrics = await trading_service.get_trading_metrics()
        return TradingMetricsResponse(**metrics)
    except Exception as e:
        logger.error("Error getting trading metrics", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/strategy/selected", response_model=StrategySelectionResponse)
async def get_selected_strategy():
    """Get currently selected strategy"""
    try:
        strategy_file = Path('/app/artifacts/selected_strategy.json')
        
        if not strategy_file.exists():
            return StrategySelectionResponse(
                selected_strategy=None,
                paper_only=True,
                timestamp=datetime.utcnow(),
                status="No strategy selected"
            )
        
        with open(strategy_file, 'r') as f:
            strategy_data = json.load(f)
        
        return StrategySelectionResponse(
            selected_strategy=strategy_data.get('selected_strategy'),
            paper_only=strategy_data.get('paper_only', True),
            timestamp=datetime.fromisoformat(strategy_data.get('timestamp', datetime.utcnow().isoformat())),
            status="Active" if strategy_data.get('selected_strategy') else "No qualified strategy",
            selection_criteria=strategy_data.get('selection_criteria'),
            results_summary=strategy_data.get('results_summary')
        )
    
    except Exception as e:
        logger.error("Error getting selected strategy", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/toggle/paper", response_model=Dict[str, str])
async def toggle_paper_mode():
    """Toggle between paper and live trading mode"""
    try:
        current_mode = os.getenv('MODE', 'paper')
        new_mode = 'live' if current_mode == 'paper' else 'paper'
        
        # In a real implementation, this would update the environment
        # For now, just return the current mode
        
        logger.info("Mode toggle requested", current=current_mode, requested=new_mode)
        
        return {
            "status": "Mode toggle requested",
            "current_mode": current_mode,
            "note": "Restart services to apply mode change"
        }
    
    except Exception as e:
        logger.error("Error toggling mode", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/signals/preview", response_model=List[SignalResponse])
async def preview_signals(symbol: str = "BTC/USDT", limit: int = 10):
    """Preview recent trading signals"""
    try:
        signals = await trading_service.get_recent_signals(symbol, limit)
        return [SignalResponse(**signal) for signal in signals]
    except Exception as e:
        logger.error("Error getting signals", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/market/data/{symbol}")
async def get_market_data(symbol: str, timeframe: str = "1m", limit: int = 100):
    """Get recent market data"""
    try:
        data = await trading_service.get_market_data(symbol, timeframe, limit)
        return data
    except Exception as e:
        logger.error("Error getting market data", symbol=symbol, error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/risk/status", response_model=RiskStatusResponse)
async def get_risk_status():
    """Get current risk management status"""
    try:
        risk_status = await trading_service.get_risk_status()
        return RiskStatusResponse(**risk_status)
    except Exception as e:
        logger.error("Error getting risk status", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)