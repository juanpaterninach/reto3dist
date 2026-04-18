#!/bin/bash
# ╔══════════════════════════════════════════════════════════════╗
# ║   SCRIPT DE PRUEBAS DE ESTRÉS - ACME Web Distribuido        ║
# ║   Reto 3 - Sistemas Distribuidos 2026                        ║
# ╚══════════════════════════════════════════════════════════════╝

TARGET=${1:-"http://localhost"}
DURATION=${2:-60}       # segundos de estrés
CONCURRENCY=${3:-50}    # peticiones concurrentes

echo "╔══════════════════════════════════════════════════╗"
echo "║       PRUEBA DE ESTRÉS - ACME Cluster            ║"
echo "╠══════════════════════════════════════════════════╣"
echo "║  Target     : $TARGET"
echo "║  Duración   : ${DURATION}s"
echo "║  Concurrencia: $CONCURRENCY usuarios"
echo "╚══════════════════════════════════════════════════╝"
echo ""

# Verificar que el cluster esté activo
echo "🔍 Verificando disponibilidad del cluster..."
if ! curl -sf "$TARGET/health" > /dev/null 2>&1; then
    echo "❌ El cluster no responde en $TARGET"
    echo "   Asegúrate de que esté corriendo con: docker compose up -d"
    exit 1
fi
echo "✅ Cluster disponible"
echo ""

# ─── TEST 1: Verificar Round Robin ───────────────────────────────────────────
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "📌 TEST 1: Verificación de Round Robin"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "Enviando 10 peticiones y viendo qué nodo responde..."
echo ""

for i in $(seq 1 10); do
    NODE=$(curl -sf "$TARGET/health" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('node','?'))" 2>/dev/null || echo "error")
    echo "  Petición $i → $NODE"
    sleep 0.2
done
echo ""

# ─── TEST 2: Carga normal con Apache Bench ───────────────────────────────────
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "📌 TEST 2: Carga normal (previa al estrés)"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

if command -v ab &> /dev/null; then
    ab -n 500 -c 10 -q "$TARGET/" 2>&1 | grep -E "Requests per second|Time per request|Failed requests|Concurrency Level"
elif command -v hey &> /dev/null; then
    hey -n 500 -c 10 "$TARGET/"
else
    echo "⚠️  ab y hey no encontrados. Instalando hey..."
    if command -v go &> /dev/null; then
        go install github.com/rakyll/hey@latest
    else
        echo "   Usando curl para carga básica..."
        for i in $(seq 1 50); do curl -sf "$TARGET/" > /dev/null & done
        wait
        echo "   50 peticiones enviadas en paralelo"
    fi
fi
echo ""

# ─── TEST 3: ESTRÉS - Activar autoescalamiento ───────────────────────────────
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "📌 TEST 3: ESTRÉS - Activar autoescalamiento (SCALE UP)"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "⚡ Iniciando ${DURATION}s de carga pesada con $CONCURRENCY usuarios concurrentes..."
echo "   (Observa el autoscaler en otra terminal: docker compose logs -f autoscaler)"
echo ""

START_TIME=$(date +%s)

# Estrés vía endpoint /stress de la app
stress_worker() {
    local end=$(($(date +%s) + DURATION))
    while [ $(date +%s) -lt $end ]; do
        curl -sf "$TARGET/stress?seconds=2" > /dev/null 2>&1
    done
}

# Lanzar workers concurrentes
for i in $(seq 1 $CONCURRENCY); do
    stress_worker &
done

# Mostrar progreso
for i in $(seq 1 $DURATION); do
    NODOS=$(docker compose ps --services --filter "status=running" 2>/dev/null | grep webapp | wc -l)
    printf "\r⏱️  %3ds | Nodos activos: %d | $(date +%H:%M:%S)" $i "$NODOS"
    sleep 1
done

wait  # Esperar a que todos los workers terminen
echo ""
echo ""
echo "✅ Fase de estrés completada"
echo ""

# ─── TEST 4: Cooldown - Verificar Scale Down ─────────────────────────────────
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "📌 TEST 4: Cooldown - Verificar Scale Down"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "Esperando reducción de carga... (observa el autoscaler)"
echo ""

for i in $(seq 1 60); do
    NODOS=$(docker compose ps 2>/dev/null | grep webapp | grep -c "Up" || echo "?")
    printf "\r⏳ Cooldown: %3ds | Nodos activos: %s" $i "$NODOS"
    sleep 1
done
echo ""
echo ""

# ─── REPORTE FINAL ───────────────────────────────────────────────────────────
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "📋 REPORTE FINAL"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

echo ""
echo "Contenedores en ejecución:"
docker compose ps 2>/dev/null || docker ps --filter "name=reto3"

echo ""
echo "Eventos de escalamiento registrados:"
if [ -f "./logs/scale_events.json" ]; then
    python3 -c "
import json
with open('./logs/scale_events.json') as f:
    events = json.load(f)
print(f'Total de eventos: {len(events)}')
for e in events:
    arrow = '📈' if e['type'] == 'scale_up' else '📉'
    print(f\"{arrow} {e['timestamp'][:19]} | {e['from_nodes']} → {e['to_nodes']} nodos | CPU: {e['avg_cpu_percent']:.1f}% | {e['reason']}\")
"
else
    echo "  (Archivo de eventos no encontrado — puede estar dentro del contenedor autoscaler)"
fi

echo ""
echo "╔══════════════════════════════════════════════════╗"
echo "║  ✅ Pruebas completadas                          ║"
echo "║                                                  ║"
echo "║  Dashboard Prometheus: http://localhost:9090     ║"
echo "║  Dashboard Grafana:    http://localhost:3001     ║"
echo "║  (admin / acme2026)                              ║"
echo "║  cAdvisor:             http://localhost:8080     ║"
echo "╚══════════════════════════════════════════════════╝"
