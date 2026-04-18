#!/usr/bin/env python3
import docker
import time
import json
import os
import logging
import tarfile
import io
from datetime import datetime

CONFIG = {
    "cpu_base":       float(os.getenv("CPU_BASE", 50)),
    "cpu_margin":     float(os.getenv("CPU_MARGIN", 10)),
    "min_nodes":      int(os.getenv("MIN_NODES", 2)),
    "max_nodes":      int(os.getenv("MAX_NODES", 6)),
    "check_interval": int(os.getenv("CHECK_INTERVAL", 15)),
    "cooldown":       int(os.getenv("COOLDOWN", 30)),
    "log_file":       "/app/logs/autoscaler.log",
}

os.makedirs(os.path.dirname(CONFIG["log_file"]), exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)8s | %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(CONFIG["log_file"])
    ]
)
log = logging.getLogger("autoscaler")

client = docker.from_env()


def get_webapp_containers():
    all_containers = client.containers.list(filters={"status": "running"})
    containers = [
        c for c in all_containers
        if c.name in [
            "reto3-webapp-1", "reto3-webapp-2", "reto3-webapp-3",
            "reto3-webapp-4", "reto3-webapp-5", "reto3-webapp-6"
        ]
    ]
    return containers


def get_cpu_percent(container):
    try:
        stats = container.stats(stream=False)
        cpu_delta = (
            stats["cpu_stats"]["cpu_usage"]["total_usage"]
            - stats["precpu_stats"]["cpu_usage"]["total_usage"]
        )
        system_delta = (
            stats["cpu_stats"]["system_cpu_usage"]
            - stats["precpu_stats"]["system_cpu_usage"]
        )
        num_cpus = stats["cpu_stats"].get("online_cpus") or len(
            stats["cpu_stats"]["cpu_usage"].get("percpu_usage", [1])
        )
        if system_delta > 0 and cpu_delta >= 0:
            return (cpu_delta / system_delta) * num_cpus * 100.0
        return 0.0
    except Exception as e:
        log.warning(f"No se pudo leer CPU de {container.name}: {e}")
        return 0.0


def update_nginx_config(num_nodes: int):
    try:
        upstream_servers = "\n    ".join(
            [f"server reto3-webapp-{i}:3000;" for i in range(1, num_nodes + 1)]
        )
        nuevo_config = f"""upstream acme_cluster {{
    {upstream_servers}
    keepalive 32;
}}

server {{
    listen 80;
    server_name localhost;

    location / {{
        proxy_pass http://acme_cluster;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_next_upstream error timeout http_500 http_502 http_503;
    }}

    location /nginx_status {{
        stub_status on;
        access_log off;
        allow all;
    }}
}}"""
        nginx_container = client.containers.get("acme_balancer")
        config_bytes = nuevo_config.encode('utf-8')
        tarstream = io.BytesIO()
        with tarfile.open(fileobj=tarstream, mode='w') as tar:
            info = tarfile.TarInfo(name='default.conf')
            info.size = len(config_bytes)
            tar.addfile(info, io.BytesIO(config_bytes))
        tarstream.seek(0)
        nginx_container.put_archive('/etc/nginx/conf.d/', tarstream)
        exit_code, output = nginx_container.exec_run("nginx -s reload")
        if exit_code == 0:
            log.info(f"🔄 Nginx recargado con {num_nodes} nodos en upstream")
        else:
            log.warning(f"⚠️  Nginx reload: {output.decode()}")
    except Exception as e:
        log.error(f"❌ Error actualizando Nginx: {e}")


def scale_to(target: int):
    log.info(f"⚙️  Escalando webapp a {target} réplicas...")
    try:
        current = get_webapp_containers()
        current_count = len(current)

        if target > current_count:
            for i in range(current_count + 1, target + 1):
                container_name = f"reto3-webapp-{i}"
                # Verificar si ya existe
                try:
                    existing = client.containers.get(container_name)
                    if existing.status == "running":
                        log.info(f"   {container_name} ya existe y está corriendo, omitiendo...")
                        continue
                    else:
                        log.info(f"   {container_name} existe pero parado, reiniciando...")
                        existing.start()
                        continue
                except docker.errors.NotFound:
                    pass
                log.info(f"   Creando contenedor {container_name}...")
                client.containers.run(
                    image="acme_webapp:latest",
                    name=container_name,
                    detach=True,
                    environment={"PORT": "3000", "NODE_ID": f"nodo{i}"},
                    network="reto3_acme_net",
                    restart_policy={"Name": "unless-stopped"},
                )

        elif target < current_count:
            containers_sorted = sorted(current, key=lambda c: c.name, reverse=True)
            for c in containers_sorted[:current_count - target]:
                log.info(f"   Eliminando contenedor {c.name}...")
                c.stop()
                c.remove()

        log.info(f"✅ Escalado exitoso a {target} réplicas")
        update_nginx_config(target)
        return True
    except Exception as e:
        log.error(f"❌ Error al escalar: {e}")
        return False


def log_scale_event(event_type, from_n, to_n, avg_cpu, reason):
    arrow = "📈 SCALE UP" if to_n > from_n else "📉 SCALE DOWN"
    log.info("=" * 65)
    log.info(f"{arrow} | {from_n} → {to_n} nodos")
    log.info(f"   CPU Promedio : {avg_cpu:.1f}%")
    log.info(f"   Umbral       : base={CONFIG['cpu_base']}%, margen={CONFIG['cpu_margin']}%")
    log.info(f"   Razón        : {reason}")
    log.info(f"   Timestamp    : {datetime.now().isoformat()}")
    log.info("=" * 65)

    events_file = os.path.join(os.path.dirname(CONFIG["log_file"]), "scale_events.json")
    event = {
        "timestamp": datetime.now().isoformat(),
        "type": event_type,
        "from_nodes": from_n,
        "to_nodes": to_n,
        "avg_cpu_percent": round(avg_cpu, 2),
        "reason": reason,
    }
    events = []
    if os.path.exists(events_file):
        with open(events_file) as f:
            try:
                events = json.load(f)
            except Exception:
                events = []
    events.append(event)
    with open(events_file, "w") as f:
        json.dump(events, f, indent=2, ensure_ascii=False)


def main():
    log.info("🚀 Autoscaler ACME iniciado")
    log.info(f"   Config: CPU base={CONFIG['cpu_base']}%, margen=±{CONFIG['cpu_margin']}%")
    log.info(f"   Rango nodos: {CONFIG['min_nodes']} - {CONFIG['max_nodes']}")
    log.info(f"   Intervalo de chequeo: {CONFIG['check_interval']}s")
    log.info(f"   Cooldown: {CONFIG['cooldown']}s")

    last_scale_time = 0

    while True:
        try:
            containers = get_webapp_containers()
            current_scale = len(containers)

            if not containers:
                log.warning("⚠️  No se encontraron contenedores webapp activos")
                time.sleep(CONFIG["check_interval"])
                continue

            cpu_values = [get_cpu_percent(c) for c in containers]
            avg_cpu = sum(cpu_values) / len(cpu_values) if cpu_values else 0

            up_threshold   = CONFIG["cpu_base"] + CONFIG["cpu_margin"]
            down_threshold = CONFIG["cpu_base"] - CONFIG["cpu_margin"]

            log.info(f"📊 Estado | Nodos: {current_scale} | CPU prom: {avg_cpu:.1f}% | Umbral ↑{up_threshold:.0f}% ↓{down_threshold:.0f}%")

            now = time.time()
            in_cooldown = (now - last_scale_time) < CONFIG["cooldown"]

            if in_cooldown:
                remaining = int(CONFIG["cooldown"] - (now - last_scale_time))
                log.info(f"⏳ Cooldown activo — {remaining}s restantes")

            elif avg_cpu > up_threshold and current_scale < CONFIG["max_nodes"]:
                new_scale = min(current_scale + 1, CONFIG["max_nodes"])
                reason = f"CPU {avg_cpu:.1f}% > umbral {up_threshold:.0f}%"
                log_scale_event("scale_up", current_scale, new_scale, avg_cpu, reason)
                if scale_to(new_scale):
                    last_scale_time = time.time()

            elif avg_cpu < down_threshold and current_scale > CONFIG["min_nodes"]:
                new_scale = max(current_scale - 1, CONFIG["min_nodes"])
                reason = f"CPU {avg_cpu:.1f}% < umbral {down_threshold:.0f}%"
                log_scale_event("scale_down", current_scale, new_scale, avg_cpu, reason)
                if scale_to(new_scale):
                    last_scale_time = time.time()

            else:
                log.info("✔️  CPU dentro del rango — sin cambios")

        except Exception as e:
            log.error(f"❌ Error en ciclo del autoscaler: {e}", exc_info=True)

        time.sleep(CONFIG["check_interval"])


if __name__ == "__main__":
    main()