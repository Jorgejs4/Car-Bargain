"""Espera a que un commit de main esté desplegado y comprueba web y API.

Uso: python scripts/agente/publicado.py [sha]   (sin sha: lo último de main)
La espera ocurre aquí dentro, sin gastar tokens.
"""
import sys
import time

from comun import WEB, api_url, get, gh

sha = sys.argv[1] if len(sys.argv) > 1 else gh("commits/main")["sha"]
limite = time.time() + 540
while True:
    estados = {s["context"].split("/")[-1]: s["state"] for s in gh(f"commits/{sha}/status")["statuses"]}
    estados |= {c["name"]: c["conclusion"] or "pending" for c in gh(f"commits/{sha}/check-runs")["check_runs"]}
    pendientes = [n for n, e in estados.items() if e == "pending"]
    if (estados and not pendientes) or time.time() > limite:
        break
    time.sleep(20)

malos = {n: e for n, e in estados.items() if e not in ("success", "skipped", "neutral")}
web, _ = get(WEB)
api, salud = get(f"{api_url()}/health")
print(f"commit {sha[:7]}: {len(estados) - len(malos)}/{len(estados)} estados en verde")
for nombre, estado in malos.items():
    print(f"  {nombre}: {estado}")
if not any("service" in n for n in estados):
    print("  ojo: no hay estado de Northflank para la API (a veces se salta un despliegue)")
print(f"web {web} · api {api} {salud.strip()[:80]}")
sys.exit(1 if malos or not estados or web != 200 or api != 200 else 0)
