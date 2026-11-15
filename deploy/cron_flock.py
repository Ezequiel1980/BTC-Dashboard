#!/usr/bin/env python3
"""Envuelve cada línea del crontab con `flock -n /tmp/liq-<nombre>.lock -c '...'` para que una corrida no se pise con la anterior.

Excepciones (no se tocan): comentarios y variables, las que ya tienen flock, el ciclo del modelo (ciclo_eventos.sh tiene el suyo),
el ciclo del bot (execution.bloqueo), la vigía (tiene que correr siempre) y el gzip de archivo.
Uso: cron_flock.py < crontab_actual > crontab_nuevo
"""
import re
import sys

EXCEPTO = ("flock", "ciclo_eventos.sh", "correr_bot.sh ciclo", "correr_bot.sh vigia", "correr_bot.sh vencidas", "gzip ")


def nombre(cmd: str) -> str:
    m = re.search(r"([\w.-]+\.(?:py|sh))(?:\s+([\w-]+))?", cmd)
    if not m:
        return "tarea"
    base = re.sub(r"\.(py|sh)$", "", m.group(1))
    d = re.search(r"cd /home/ubuntu/([\w.-]+)", cmd)
    if d and d.group(1) != "liq-collector":          # tres colectores se llaman collector.py: que no compartan candado
        base = d.group(1) + "-" + base
    arg = m.group(2) or ""
    if m.group(1).endswith(".sh") and arg and not arg.startswith("-"):
        base += "-" + arg
    return re.sub(r"[^\w-]", "", base)


def main() -> int:
    for linea in sys.stdin.read().splitlines():
        s = linea.strip()
        if not s or s.startswith("#") or re.match(r"^[A-Za-z_]+=", s) or any(e in s for e in EXCEPTO):
            print(linea)
            continue
        partes = s.split(None, 5)
        if len(partes) < 6 or "'" in partes[5]:
            print(linea)               # forma rara: no se toca
            continue
        sched, cmd = " ".join(partes[:5]), partes[5]
        print(f"{sched} flock -n /tmp/liq-{nombre(cmd)}.lock -c '{cmd}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
