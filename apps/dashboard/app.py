#!/usr/bin/env python3
"""
Streamlit Dashboard for Crypto AI Trading Platform
"""

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots

# Add shared modules to path
sys.path.append('/app')

from shared.storage.db import DatabaseManager
from shared.utils.logging import setup_logging

# Setup
setup_logging()
st.set_page_config(
    page_title="Crypto AI Trading Platform",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Initialize database manager
@st.cache_resource
def get_db_manager():
    return DatabaseManager()

db_manager = get_db_manager()

# Helper functions
@st.cache_data(ttl=60)  # Cache for 1 minute
def fetch_api_data(endpoint: str):
    """Fetch data from API"""
    try:
        api_url = os.getenv('API_URL', 'http://api:8000')
        response = requests.get(f"{api_url}{endpoint}", timeout=10)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        st.error(f"Error fetching data from {endpoint}: {str(e)}")
        return None

async def fetch_db_data(query: str, params=None):
    """Fetch data directly from database"""
    try:
        if not hasattr(db_manager, 'pool') or db_manager.pool is None:
            await db_manager.initialize()
        
        async with db_manager.pool.acquire() as conn:
            rows = await conn.fetch(query, *(params or []))
            return [dict(row) for row in rows]
    except Exception as e:
        st.error(f"Database error: {str(e)}")
        return []

def load_strategy_selection():
    """Load strategy selection from artifacts"""
    try:
        strategy_file = Path('/app/artifacts/selected_strategy.json')
        if strategy_file.exists():
            with open(strategy_file, 'r') as f:
                return json.load(f)
    except Exception as e:
        st.error(f"Error loading strategy selection: {str(e)}")
    return None

# Main dashboard
def main():
    st.title("🚀 Crypto AI Trading Platform")
    st.markdown("---")
    
    # Sidebar
    with st.sidebar:
        st.header("📊 Dashboard Controls")
        
        # Mode indicator
        mode = os.getenv('MODE', 'paper')
        if mode == 'paper':
            st.success("📝 Paper Trading Mode")
        else:
            st.warning("🔴 Live Trading Mode")
        
        # Refresh button
        if st.button("🔄 Refresh Data"):
            st.cache_data.clear()
            st.rerun()
        
        # Strategy selection info
        st.subheader("🎯 Strategy Status")
        strategy_data = load_strategy_selection()
        
        if strategy_data:
            selected = strategy_data.get('selected_strategy')
            paper_only = strategy_data.get('paper_only', True)
            
            if selected and not paper_only:
                st.success(f"✅ Active: {selected}")
            elif selected and paper_only:
                st.info(f"📝 Paper Only: {selected}")
            else:
                st.warning("⚠️ No Strategy Selected")
        else:
            st.error("❌ No Strategy Data")
    
    # Main content
    col1, col2, col3, col4 = st.columns(4)
    
    # Key metrics
    with col1:
        st.metric("Account Equity", f"${float(os.getenv('ACCOUNT_EQUITY_USDT', '1000')):,.2f}")
    
    with col2:
        # Get current P&L
        pnl_data = fetch_api_data('/pnl')
        if pnl_data:
            total_pnl = pnl_data.get('total_pnl', 0)
            st.metric("Total P&L", f"${total_pnl:,.2f}", 
                     delta=f"{(total_pnl/float(os.getenv('ACCOUNT_EQUITY_USDT', '1000'))*100):+.2f}%")
        else:
            st.metric("Total P&L", "$0.00")
    
    with col3:
        # Get open positions
        positions = fetch_api_data('/positions')
        if positions:
            st.metric("Open Positions", len(positions))
        else:
            st.metric("Open Positions", "0")
    
    with col4:
        # Get trading metrics
        metrics = fetch_api_data('/metrics/trading')
        if metrics:
            win_rate = metrics.get('win_rate', 0) * 100
            st.metric("Win Rate", f"{win_rate:.1f}%")
        else:
            st.metric("Win Rate", "0.0%")
    
    st.markdown("---")
    
    # Charts section
    col1, col2 = st.columns(2)
    
    with col1:
        st.subheader("📈 Equity Curve")
        
        # Create equity curve chart
        try:
            # Fetch closed positions for equity curve
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            positions_data = loop.run_until_complete(
                fetch_db_data("""
                    SELECT closed_at, pnl 
                    FROM positions 
                    WHERE status = 'closed' 
                    ORDER BY closed_at ASC
                """)
            )
            
            if positions_data:
                df = pd.DataFrame(positions_data)
                df['cumulative_pnl'] = df['pnl'].cumsum()
                
                fig = go.Figure()
                fig.add_trace(go.Scatter(
                    x=df['closed_at'],
                    y=df['cumulative_pnl'],
                    mode='lines',
                    name='Cumulative P&L',
                    line=dict(color='green', width=2)
                ))
                
                fig.update_layout(
                    title="Cumulative P&L Over Time",
                    xaxis_title="Date",
                    yaxis_title="P&L (USDT)",
                    height=400
                )
                
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("No trading history available yet")
        
        except Exception as e:
            st.error(f"Error creating equity curve: {str(e)}")
    
    with col2:
        st.subheader("📊 Performance Metrics")
        
        if metrics:
            # Create metrics table
            metrics_df = pd.DataFrame([
                ["Total Trades", metrics.get('total_trades', 0)],
                ["Win Rate", f"{metrics.get('win_rate', 0)*100:.1f}%"],
                ["Profit Factor", f"{metrics.get('profit_factor', 0):.2f}"],
                ["Avg Win", f"${metrics.get('avg_win', 0):.2f}"],
                ["Avg Loss", f"${metrics.get('avg_loss', 0):.2f}"],
                ["Max Drawdown", f"{metrics.get('max_drawdown', 0)*100:.1f}%"],
                ["Sharpe Ratio", f"{metrics.get('sharpe_ratio', 0):.2f}"],
            ], columns=["Metric", "Value"])
            
            st.dataframe(metrics_df, use_container_width=True, hide_index=True)
        else:
            st.info("No performance metrics available yet")
    
    st.markdown("---")
    
    # Positions and Orders
    col1, col2 = st.columns(2)
    
    with col1:
        st.subheader("💼 Open Positions")
        
        if positions:
            positions_df = pd.DataFrame(positions)
            # Select relevant columns
            display_cols = ['symbol', 'side', 'size', 'entry_price', 'pnl', 'strategy']
            available_cols = [col for col in display_cols if col in positions_df.columns]
            
            if available_cols:
                st.dataframe(positions_df[available_cols], use_container_width=True)
            else:
                st.dataframe(positions_df, use_container_width=True)
        else:
            st.info("No open positions")
    
    with col2:
        st.subheader("📋 Recent Orders")
        
        orders = fetch_api_data('/orders?limit=10')
        if orders:
            orders_df = pd.DataFrame(orders)
            # Select relevant columns
            display_cols = ['symbol', 'side', 'quantity', 'status', 'created_at']
            available_cols = [col for col in display_cols if col in orders_df.columns]
            
            if available_cols:
                st.dataframe(orders_df[available_cols], use_container_width=True)
            else:
                st.dataframe(orders_df, use_container_width=True)
        else:
            st.info("No recent orders")
    
    st.markdown("---")
    
    # Risk Management Status
    st.subheader("⚠️ Risk Management Status")
    
    risk_status = fetch_api_data('/risk/status')
    if risk_status:
        col1, col2, col3 = st.columns(3)
        
        with col1:
            daily_pnl = risk_status.get('daily_pnl', 0)
            daily_limit = risk_status.get('daily_loss_limit', 0)
            
            if daily_pnl < -daily_limit * 0.8:  # 80% of limit
                st.error(f"Daily P&L: ${daily_pnl:.2f} (Limit: ${-daily_limit:.2f})")
            elif daily_pnl < 0:
                st.warning(f"Daily P&L: ${daily_pnl:.2f} (Limit: ${-daily_limit:.2f})")
            else:
                st.success(f"Daily P&L: ${daily_pnl:.2f} (Limit: ${-daily_limit:.2f})")
        
        with col2:
            consecutive_losses = risk_status.get('consecutive_losses', 0)
            max_losses = risk_status.get('max_consecutive_losses', 3)
            
            if consecutive_losses >= max_losses:
                st.error(f"Consecutive Losses: {consecutive_losses}/{max_losses}")
            elif consecutive_losses >= max_losses * 0.8:
                st.warning(f"Consecutive Losses: {consecutive_losses}/{max_losses}")
            else:
                st.success(f"Consecutive Losses: {consecutive_losses}/{max_losses}")
        
        with col3:
            circuit_breaker = risk_status.get('circuit_breaker_active', False)
            
            if circuit_breaker:
                st.error("🚨 Circuit Breaker Active")
            else:
                st.success("✅ Circuit Breaker Inactive")
    
    # Footer
    st.markdown("---")
    st.markdown(
        "**⚠️ Disclaimer**: This is experimental trading software. "
        "Past performance does not guarantee future results. "
        "Trade at your own risk."
    )

if __name__ == "__main__":
    main()