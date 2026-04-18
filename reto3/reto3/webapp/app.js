const express = require('express');
const os = require('os');
const { Worker, isMainThread, parentPort, workerData } = require('worker_threads');

const app = express();
const NODE_ID = process.env.NODE_ID || 'nodo1';
const PORT = process.env.PORT || 3000;

function stressWorker(durationMs, intensidad) {
  return new Promise((resolve) => {
    const code = `
      const { parentPort, workerData } = require('worker_threads');
      const end = Date.now() + workerData.duration;
      let result = 0;
      while (Date.now() < end) {
        for (let i = 0; i < workerData.carga; i++) {
          result += Math.sqrt(i) * Math.sin(i) * Math.cos(i);
        }
      }
      parentPort.postMessage(result);
    `;
    const worker = new Worker(code, {
      eval: true,
      workerData: { duration: durationMs, carga: intensidad }
    });
    worker.on('message', resolve);
    worker.on('error', resolve);
  });
}

app.get('/', (req, res) => {
  const nodeNumber = NODE_ID.replace('nodo', '');
  const html = `
<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Servidor ${NODE_ID}</title>
  <style>
    * { margin: 0; padding: 0; box-sizing: border-box; }

    body {
      font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
      background: #f0f2f5;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
    }

    .contenedor {
      background: white;
      border-radius: 12px;
      box-shadow: 0 4px 20px rgba(0,0,0,0.08);
      padding: 40px 50px;
      max-width: 480px;
      width: 90%;
    }

    .encabezado {
      border-bottom: 2px solid #f0f2f5;
      padding-bottom: 20px;
      margin-bottom: 28px;
    }

    .etiqueta-servidor {
      font-size: 0.75rem;
      font-weight: 600;
      color: #888;
      text-transform: uppercase;
      letter-spacing: 1.5px;
      margin-bottom: 6px;
    }

    .nombre-servidor {
      font-size: 2rem;
      font-weight: 700;
      color: #1a1a2e;
    }

    .nombre-servidor span {
      color: #3b82f6;
    }

    .indicador {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      background: #f0fdf4;
      border: 1px solid #bbf7d0;
      border-radius: 20px;
      padding: 4px 12px;
      font-size: 0.78rem;
      color: #16a34a;
      font-weight: 500;
      margin-top: 10px;
    }

    .punto-verde {
      width: 7px;
      height: 7px;
      background: #22c55e;
      border-radius: 50%;
      animation: parpadeo 1.8s infinite;
    }

    @keyframes parpadeo {
      0%, 100% { opacity: 1; }
      50% { opacity: 0.3; }
    }

    .datos {
      display: flex;
      flex-direction: column;
      gap: 14px;
    }

    .fila {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 14px 16px;
      background: #f8fafc;
      border-radius: 8px;
      border: 1px solid #e8ecf0;
    }

    .fila .clave {
      font-size: 0.82rem;
      color: #666;
      font-weight: 500;
    }

    .fila .valor {
      font-size: 0.88rem;
      color: #1a1a2e;
      font-weight: 600;
    }

    .pie {
      margin-top: 28px;
      padding-top: 18px;
      border-top: 1px solid #f0f2f5;
      font-size: 0.75rem;
      color: #aaa;
      text-align: center;
    }
  </style>
</head>
<body>
  <div class="contenedor">

    <div class="encabezado">
      <div class="etiqueta-servidor">Servidor activo</div>
      <div class="nombre-servidor">Nodo <span>${nodeNumber}</span></div>
      <div class="indicador">
        <span class="punto-verde"></span>
        En linea
      </div>
    </div>

    <div class="datos">
      <div class="fila">
        <span class="clave">Hostname</span>
        <span class="valor">${os.hostname()}</span>
      </div>
      <div class="fila">
        <span class="clave">Nucleos de CPU</span>
        <span class="valor">${os.cpus().length} nucleos</span>
      </div>
      <div class="fila">
        <span class="clave">Hora actual</span>
        <span class="valor" id="hora">${new Date().toLocaleTimeString('es-CO')}</span>
      </div>
    </div>

  </div>

  <script>
    setInterval(() => {
      document.getElementById('hora').textContent = new Date().toLocaleTimeString('es-CO');
    }, 1000);
  </script>
</body>
</html>`;
  res.send(html);
});

app.get('/health', (req, res) => {
  res.json({
    status: 'ok',
    node: NODE_ID,
    hostname: os.hostname(),
    cpus: os.cpus().length,
    uptime: process.uptime(),
    timestamp: new Date().toISOString()
  });
});

app.get('/stress', async (req, res) => {
  const seconds = Math.min(parseInt(req.query.seconds) || 5, 15);
  const durationMs = seconds * 1000;
  const totalCpus = os.cpus().length;
  const nucleosAUsar = Math.max(1, Math.floor(totalCpus * 0.7));
  const intensidad = 50000;
  const inicio = Date.now();
  const promesas = [];
  for (let i = 0; i < nucleosAUsar; i++) {
    promesas.push(stressWorker(durationMs, intensidad));
  }
  await Promise.all(promesas);
  const tiempoReal = ((Date.now() - inicio) / 1000).toFixed(2);
  res.json({
    node: NODE_ID,
    stressed: true,
    seconds: tiempoReal,
    nucleos_usados: nucleosAUsar,
    total_nucleos: totalCpus
  });
});

app.listen(PORT, () => {
  console.log(`[${NODE_ID}] Servidor corriendo en puerto ${PORT}`);
});