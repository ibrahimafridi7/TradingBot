.PHONY: help bootstrap init-db build-features backtest paper live stop logs test clean

# Default target
help:
	@echo "Crypto AI Trading Platform - Available Commands:"
	@echo ""
	@echo "Setup & Initialization:"
	@echo "  bootstrap      - Setup development environment"
	@echo "  init-db        - Initialize database schema"
	@echo ""
	@echo "Data & Features:"
	@echo "  build-features - Generate technical indicators"
	@echo "  backtest       - Run strategy backtests"
	@echo ""
	@echo "Trading:"
	@echo "  paper          - Start paper trading"
	@echo "  live           - Start live trading (USE WITH CAUTION)"
	@echo ""
	@echo "Management:"
	@echo "  stop           - Stop all services"
	@echo "  logs           - View service logs (use SERVICE=name)"
	@echo "  test           - Run unit tests"
	@echo "  clean          - Clean up containers and volumes"
	@echo ""
	@echo "Examples:"
	@echo "  make logs SERVICE=collector"
	@echo "  make backtest SYMBOL=BTC/USDT TF=1m"

# Setup development environment
bootstrap:
	@echo "Setting up development environment..."
	python -m venv venv
	./venv/bin/pip install --upgrade pip
	./venv/bin/pip install -r requirements.txt
	./venv/bin/pre-commit install
	@echo "✅ Development environment ready!"

# Initialize database
init-db:
	@echo "Initializing database..."
	docker-compose up -d postgres redis
	@echo "Waiting for database to be ready..."
	sleep 10
	docker-compose exec postgres psql -U trader -d trader -c "CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;" || true
	docker-compose exec postgres psql -U trader -d trader -f /docker-entrypoint-initdb.d/init.sql || true
	@echo "✅ Database initialized!"

# Build features
build-features:
	@echo "Building technical indicators and features..."
	docker-compose up -d postgres redis
	docker-compose run --rm features python build_features.py
	@echo "✅ Features built!"

# Run backtests
backtest:
	@echo "Running strategy backtests..."
	docker-compose up -d postgres
	docker-compose run --rm strategies python runner.py
	@echo "✅ Backtests completed! Check artifacts/selected_strategy.json"

# Start paper trading
paper:
	@echo "Starting paper trading mode..."
	@if [ ! -f .env ]; then echo "❌ .env file not found! Copy .env.example to .env first."; exit 1; fi
	@grep -q "MODE=paper" .env || (echo "❌ Set MODE=paper in .env file first!"; exit 1)
	docker-compose up -d
	@echo "✅ Paper trading started!"
	@echo "📊 Dashboard: http://localhost:8501"
	@echo "📈 Grafana: http://localhost:3000 (admin/admin)"
	@echo "🔍 API: http://localhost:8000/docs"

# Start live trading (with safety checks)
live:
	@echo "⚠️  STARTING LIVE TRADING MODE ⚠️"
	@if [ ! -f .env ]; then echo "❌ .env file not found!"; exit 1; fi
	@grep -q "MODE=live" .env || (echo "❌ Set MODE=live in .env file first!"; exit 1)
	@grep -q "USE_TESTNET=false" .env || (echo "❌ Set USE_TESTNET=false in .env file first!"; exit 1)
	@if [ ! -f artifacts/selected_strategy.json ]; then echo "❌ No strategy selected! Run 'make backtest' first."; exit 1; fi
	@echo "🔍 Checking strategy validation..."
	@python -c "import json; data=json.load(open('artifacts/selected_strategy.json')); exit(0 if not data.get('paper_only', True) else 1)" || (echo "❌ No strategy passed validation thresholds! Stay in paper mode."; exit 1)
	@echo "✅ Strategy validation passed"
	@echo "⚠️  FINAL WARNING: This will trade with REAL MONEY!"
	@echo "Press Ctrl+C within 10 seconds to abort..."
	@sleep 10
	docker-compose up -d
	@echo "🚀 Live trading started!"

# Stop all services
stop:
	@echo "Stopping all services..."
	docker-compose down
	@echo "✅ All services stopped!"

# View logs
logs:
	@if [ -z "$(SERVICE)" ]; then \
		echo "Usage: make logs SERVICE=<service_name>"; \
		echo "Available services: collector, features, strategies, executor, api, dashboard, alerts"; \
		exit 1; \
	fi
	docker-compose logs -f $(SERVICE)

# Run tests
test:
	@echo "Running unit tests..."
	python -m pytest tests/ -v --cov=apps --cov-report=term-missing
	@echo "✅ Tests completed!"

# Clean up
clean:
	@echo "Cleaning up containers and volumes..."
	docker-compose down -v --remove-orphans
	docker system prune -f
	@echo "✅ Cleanup completed!"

# Development helpers
format:
	@echo "Formatting code..."
	black apps/ tests/
	ruff check --fix apps/ tests/

lint:
	@echo "Linting code..."
	ruff check apps/ tests/
	mypy apps/

# Quick status check
status:
	@echo "Service Status:"
	@docker-compose ps
	@echo ""
	@echo "Recent logs:"
	@docker-compose logs --tail=5 collector executor

# Database utilities
db-shell:
	docker-compose exec postgres psql -U trader -d trader

db-backup:
	@echo "Creating database backup..."
	docker-compose exec postgres pg_dump -U trader trader > backup_$(shell date +%Y%m%d_%H%M%S).sql
	@echo "✅ Backup created!"

# Monitoring shortcuts
grafana:
	@echo "Opening Grafana dashboard..."
	@echo "URL: http://localhost:3000"
	@echo "Login: admin/admin"

dashboard:
	@echo "Opening trading dashboard..."
	@echo "URL: http://localhost:8501"

api-docs:
	@echo "Opening API documentation..."
	@echo "URL: http://localhost:8000/docs"