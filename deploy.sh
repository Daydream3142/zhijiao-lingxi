#!/usr/bin/env bash
set -euo pipefail

COMPOSE="docker-compose"

# Colors for output
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

info()  { echo -e "${GREEN}[INFO]${NC} $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $*"; }
error() { echo -e "${RED}[ERROR]${NC} $*"; exit 1; }

wait_healthy() {
    local service=$1
    local max_wait=${2:-120}
    local elapsed=0

    info "Waiting for ${service} to be healthy..."
    while [ $elapsed -lt $max_wait ]; do
        status=$(${COMPOSE} ps --format json "${service}" 2>/dev/null | grep -o '"Health":"[^"]*"' | head -1 || true)
        if echo "$status" | grep -q "healthy"; then
            info "${service} is healthy."
            return 0
        fi
        sleep 3
        elapsed=$((elapsed + 3))
    done
    error "${service} did not become healthy within ${max_wait}s"
}

cmd_init() {
    info "=== First-time deployment ==="

    # Step 1: Start databases
    info "Starting databases..."
    ${COMPOSE} up -d mysql mongodb neo4j redis
    wait_healthy mysql
    wait_healthy mongodb
    wait_healthy neo4j
    wait_healthy redis

    # Step 2: Start backend
    info "Starting backend..."
    ${COMPOSE} up -d backend
    sleep 5

    # Step 3: Initialize databases and seed data
    info "Initializing MySQL tables and ChromaDB collections..."
    ${COMPOSE} exec backend python scripts/init_db.py

    info "Initializing Neo4j knowledge graph..."
    ${COMPOSE} exec backend python scripts/init_knowledge_graph.py

    info "Seeding data..."
    ${COMPOSE} exec backend python scripts/seed_data.py

    # Step 4: Start frontend
    info "Starting frontend..."
    ${COMPOSE} up -d frontend

    info "=== Deployment complete ==="
    info "Frontend: http://localhost"
    info "Backend API: http://localhost:8000"
    info "Neo4j Browser: http://localhost:7474"
}

cmd_start() {
    info "Starting all services..."
    ${COMPOSE} up -d
    info "All services started."
}

cmd_stop() {
    info "Stopping all services..."
    ${COMPOSE} down
    info "All services stopped."
}

cmd_restart() {
    info "Restarting all services..."
    ${COMPOSE} down
    ${COMPOSE} up -d
    info "All services restarted."
}

cmd_logs() {
    local service=${1:-}
    if [ -n "$service" ]; then
        ${COMPOSE} logs -f "$service"
    else
        ${COMPOSE} logs -f
    fi
}

cmd_status() {
    ${COMPOSE} ps
}

cmd_help() {
    echo "Usage: ./deploy.sh <command> [args]"
    echo ""
    echo "Commands:"
    echo "  init              First-time deployment (start DBs, init, seed, start app)"
    echo "  start             Start all services"
    echo "  stop              Stop all services"
    echo "  restart           Restart all services"
    echo "  logs [service]    View logs (optionally for a specific service)"
    echo "  status            Show service status"
    echo "  help              Show this help message"
}

# Main
case "${1:-help}" in
    init)    cmd_init ;;
    start)   cmd_start ;;
    stop)    cmd_stop ;;
    restart) cmd_restart ;;
    logs)    cmd_logs "${2:-}" ;;
    status)  cmd_status ;;
    help)    cmd_help ;;
    *)       error "Unknown command: $1. Run './deploy.sh help' for usage." ;;
esac
