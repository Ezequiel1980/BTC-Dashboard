#!/usr/bin/env python3
"""
desplegar.py - despliegue del CÓDIGO de la VM guiado por un manifiesto, con verificación por sha256.

    python deploy/desplegar.py                      # PLAN: compara repo y VM, no cambia nada (código 0 = nada que hacer, 1 = hay diferencias)
    python deploy/desplegar.py --aplicar            # sube lo que cambió: backup en la VM, subida atómica y verificación del hash
    python deploy/desplegar.py --aplicar --incluir-protegidos   # permite tocar bot, motor, sombras y modelo del mapa (ver manifiesto)
    python deploy/desplegar.py --aplicar --cron     # además instala deploy/crontab.vm (con backup del crontab actual)
    python deploy/desplegar.py --solo 'qa/*'        # limita el plan/aplicación a esas rutas del repo
    python deploy/desplegar.py --json               # el plan en JSON

QUÉ HACE Y QUÉ NO
  * Compara el contenido (fin de línea normalizado a LF; el árbol de trabajo en Windows es CRLF) de cada archivo del manifiesto contra la VM.
  * Sólo sube lo que cambió o falta. Antes de reemplazar guarda la copia vieja en ~/deploy-backups/<fecha>/ y después de subir vuelve a leer
    el hash remoto: si no coincide, termina con error.
  * NO reinicia nada, NO corre tests en la VM, NO toca nginx, logrotate, systemd ni Docker, y NO sube el front. Eso sigue en deploy.sh.
  * Los archivos "protegidos" (bot, motor, sombras, modelo del mapa: congelados hasta sus veredictos) NUNCA se suben sin --incluir-protegidos, y si
    hay uno en el plan se aborta TODO antes de subir nada: no queda un deploy a medias.
  * Los "excluidos" del manifiesto tienen un motivo y se informan, no se suben.
  * Lo que hay en la VM y no está en el manifiesto se informa como HUÉRFANO; nunca se borra.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import shlex
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

REPO = Path(__file__).resolve().parent.parent
MANIFIESTO = Path(__file__).resolve().parent / "manifiesto.json"
CRONTAB_VM = Path(__file__).resolve().parent / "crontab.vm"
IGNORAR_EN_VM = {"venv", ".venv", "__pycache__", "node_modules", ".git"}
INVENTARIO_DESTINOS = ("liq", "ciclo", "informe")        # 'home' sólo se mira por archivo (hay mucho más ahí)

Clave = Tuple[str, str]                                   # (destino, ruta relativa al destino)


# ───────────────────────────── puros (con tests) ─────────────────────────────

def sha_contenido(datos: bytes) -> str:
    """sha256 con el fin de línea normalizado a LF."""
    return hashlib.sha256(normalizar(datos)).hexdigest()


def es_protegido(repo: str, patrones: List[str]) -> bool:
    return any(fnmatch.fnmatch(repo, p) for p in patrones)


def cargar_manifiesto(ruta: Optional[Path] = None, repo_dir: Optional[Path] = None) -> dict:
    """Lee el manifiesto, expande los globs contra el repo y valida. Devuelve {'items', 'excluidos', 'destinos', 'protegidos'}."""
    ruta, repo_dir = ruta or MANIFIESTO, repo_dir or REPO          # se resuelven al llamar (no al importar): así se pueden redirigir
    m = json.loads(ruta.read_text(encoding="utf-8"))
    destinos = m["destinos"]
    items: List[dict] = []
    vistos: Dict[Clave, str] = {}
    errores: List[str] = []

    def agregar(repo: str, destino: str, rel: str) -> None:
        if destino not in destinos:
            errores.append(f"{repo}: destino desconocido '{destino}'")
            return
        clave = (destino, rel)
        if clave in vistos:
            errores.append(f"{repo}: el destino {destino}:{rel} ya lo ocupa {vistos[clave]}")
            return
        if not (repo_dir / repo).is_file():
            errores.append(f"{repo}: no existe en el repo")
            return
        vistos[clave] = repo
        items.append({"repo": repo, "destino": destino, "ruta": rel})

    for g in m.get("globs", []):
        encontrados = sorted(p for p in repo_dir.glob(g["repo"]) if p.is_file() and not (set(p.relative_to(repo_dir).parts) & IGNORAR_EN_VM))
        if not encontrados:
            errores.append(f"glob {g['repo']}: no encontró ningún archivo")
        for p in encontrados:
            agregar(p.relative_to(repo_dir).as_posix(), g["destino"], f"{g['carpeta']}/{p.name}")
    for repo, destino, rel in m.get("archivos", []):
        agregar(repo, destino, rel)

    excluidos = m.get("excluidos", [])
    for e in excluidos:
        if (e["destino"], e["ruta"]) in vistos:
            errores.append(f"{e['repo']}: está a la vez en el manifiesto y en excluidos")
    if errores:
        raise ValueError("manifiesto inválido:\n  " + "\n  ".join(errores))
    protegidos = m.get("protegidos", [])
    for it in items:
        it["protegido"] = es_protegido(it["repo"], protegidos)
    return {"items": items, "excluidos": excluidos, "destinos": destinos, "protegidos": protegidos}


def armar_plan(items: List[dict], excluidos: List[dict], repo_hashes: Dict[str, str],
               vm_hashes: Dict[Clave, str], vm_inventario: Set[Clave], solo: Optional[str] = None) -> dict:
    """
    repo_hashes: repo -> sha; vm_hashes: (destino, ruta) -> sha de lo que hay en la VM (sólo los que existen);
    vm_inventario: todo lo .py/.sh que hay en los directorios gestionados de la VM.
    """
    plan: dict = {"igual": [], "actualizar": [], "nuevo": [], "excluidos": [], "huerfanos": []}
    gestionados: Set[Clave] = set()
    for it in items:
        if solo and not fnmatch.fnmatch(it["repo"], solo):
            gestionados.add((it["destino"], it["ruta"]))
            continue
        clave = (it["destino"], it["ruta"])
        gestionados.add(clave)
        mio = repo_hashes[it["repo"]]
        entrada = dict(it, sha_repo=mio, sha_vm=vm_hashes.get(clave))
        if clave not in vm_hashes:
            plan["nuevo"].append(entrada)
        elif vm_hashes[clave] == mio:
            plan["igual"].append(entrada)
        else:
            plan["actualizar"].append(entrada)
    for e in excluidos:
        clave = (e["destino"], e["ruta"])
        gestionados.add(clave)
        plan["excluidos"].append(dict(e, existe_en_vm=clave in vm_hashes))
    plan["huerfanos"] = sorted(c for c in vm_inventario if c not in gestionados)
    return plan


def bloqueados_por_proteccion(plan: dict, incluir_protegidos: bool) -> List[str]:
    """Rutas protegidas que el plan quiere tocar. Con --incluir-protegidos no bloquea nada."""
    if incluir_protegidos:
        return []
    return sorted(e["repo"] for e in plan["actualizar"] + plan["nuevo"] if e["protegido"])


# Líneas del crontab de la VM que son de la instancia REAL del bot (correr_bot_real.sh, datos en ~/liq-real). No viven en
# deploy/crontab.vm: se agregan a mano cuando la instancia real se habilita (ver deploy/bot_real/crontab-bot-real.txt). Sin esta
# protección, `--cron` reemplazaba TODO el crontab por crontab.vm y las borraba: el bot real dejaba de correr sin ningún aviso.
MARCAS_CRON_REAL = ("correr_bot_real.sh", "/liq-real/", "liq-real-")


def es_cron_real(linea: str) -> bool:
    return any(m in linea for m in MARCAS_CRON_REAL)


def _lineas_cron(t: str) -> List[str]:
    return [l.strip() for l in t.splitlines() if l.strip() and not l.strip().startswith("#")]


def crons_reales(actual: str) -> List[str]:
    """Las líneas de cron de la instancia real que hay hoy en la VM (se preservan al instalar)."""
    return [l for l in _lineas_cron(actual) if es_cron_real(l)]


def diferencias_crontab(actual: str, deseado: str) -> dict:
    """Compara líneas de cron (sin comentarios ni vacías, sin importar el orden). Las de la instancia real no cuentan como
    "sólo en la VM": son esperadas y se preservan."""
    a, d = _lineas_cron(actual), _lineas_cron(deseado)
    return {"solo_en_vm": sorted({l for l in a if not es_cron_real(l)} - set(d)), "solo_en_archivo": sorted(set(d) - set(a)),
            "duplicadas_en_vm": sorted({l for l in a if a.count(l) > 1})}


def crontab_a_instalar(actual: str, deseado: str) -> str:
    """crontab.vm más, al final, las líneas de la instancia real que ya estaban en la VM (para no borrarlas)."""
    ya = set(_lineas_cron(deseado))
    reales = [l for l in crons_reales(actual) if l not in ya]
    if not reales:
        return deseado
    cabecera = "# --- instancia REAL del bot: líneas preservadas de la VM (no se gestionan desde crontab.vm) ---"
    return deseado.rstrip("\n") + "\n" + cabecera + "\n" + "\n".join(reales) + "\n"


# ───────────────────────────── transporte ─────────────────────────────

class DestinoSSH:
    """La VM por ssh. Todas las rutas son relativas a ~ (se ejecuta con `cd ~`)."""

    def __init__(self, host: str, destinos: Dict[str, str]):
        self.host = host
        self.base = {k: v[2:] if v.startswith("~/") else ("" if v == "~" else v) for k, v in destinos.items()}

    def _ssh(self, cmd: str, datos: Optional[bytes] = None) -> bytes:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", self.host, f"cd ~ && {cmd}"], input=datos, capture_output=True, timeout=300)
        if r.returncode != 0:
            raise RuntimeError(f"ssh falló ({r.returncode}): {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
        return r.stdout

    def _ruta(self, destino: str, rel: str) -> str:
        b = self.base[destino]
        return f"{b}/{rel}" if b else rel

    def leer_estado(self, items: List[dict]) -> Tuple[Dict[Clave, str], Set[Clave]]:
        """Un solo ssh: hash de cada archivo del manifiesto y inventario de .py/.sh de los directorios gestionados."""
        pedidos = [self._ruta(it["destino"], it["ruta"]) for it in items]
        dirs = [self.base[d] for d in INVENTARIO_DESTINOS if self.base.get(d)]
        prune = " -o ".join(f"-name {n}" for n in sorted(IGNORAR_EN_VM))
        script = (
            "h(){ [ -f \"$1\" ] && echo \"$(sed 's/\\r$//' \"$1\" | sha256sum | cut -d' ' -f1)  $1\"; }; "
            f"for f in {' '.join(shlex.quote(p) for p in pedidos)}; do h \"$f\"; done; echo ---INVENTARIO; "
            f"for d in {' '.join(shlex.quote(d) for d in dirs)}; do find \"$d\" -maxdepth 3 \\( {prune} \\) -prune -o -type f \\( -name '*.py' -o -name '*.sh' \\) -print; done"
        )
        salida = self._ssh(script).decode("utf-8", "replace").splitlines()
        inv_texto: List[str] = []
        hashes: Dict[str, str] = {}
        en_inv = False
        for l in salida:
            if l == "---INVENTARIO":
                en_inv = True
            elif en_inv:
                inv_texto.append(l.strip())
            elif len(l) > 66:
                hashes[l[66:].strip()] = l[:64]
        por_ruta = {self._ruta(it["destino"], it["ruta"]): (it["destino"], it["ruta"]) for it in items}
        vm_hashes = {por_ruta[r]: h for r, h in hashes.items() if r in por_ruta}
        inventario: Set[Clave] = set()
        for r in inv_texto:
            for d in INVENTARIO_DESTINOS:
                b = self.base.get(d)
                if b and r.startswith(b + "/"):
                    inventario.add((d, r[len(b) + 1:]))
        return vm_hashes, inventario

    def hash_remoto(self, destino: str, rel: str) -> Optional[str]:
        r = self._ruta(destino, rel)
        out = self._ssh(f"[ -f {shlex.quote(r)} ] && sed 's/\\r$//' {shlex.quote(r)} | sha256sum | cut -d' ' -f1 || true").decode().strip()
        return out or None

    def subir(self, destino: str, rel: str, datos: bytes, ejecutable: bool, backup_dir: str) -> None:
        r = self._ruta(destino, rel)
        carpeta = r.rsplit("/", 1)[0] if "/" in r else "."
        bk = f"{backup_dir}/{r}"
        q = shlex.quote
        nuevo = r + ".new"
        if ejecutable:
            modo = f"chmod 755 {q(nuevo)}"
        else:                                           # conserva el modo del archivo que reemplaza; si es nuevo, 644
            modo = f"if [ -f {q(r)} ]; then chmod --reference={q(r)} {q(nuevo)}; else chmod 644 {q(nuevo)}; fi"
        cmd = (
            f"mkdir -p {q(carpeta)} && "
            f"if [ -f {q(r)} ]; then mkdir -p {q(bk.rsplit('/', 1)[0])} && cp -p {q(r)} {q(bk)}; fi && "
            f"cat > {q(nuevo)} && {modo} && mv {q(nuevo)} {q(r)}"
        )
        self._ssh(cmd, datos)

    def crontab(self) -> str:
        return self._ssh("crontab -l 2>/dev/null || true").decode("utf-8", "replace")

    def instalar_crontab(self, texto: str, backup: str) -> None:
        self._ssh(f"crontab -l > {shlex.quote(backup)} 2>/dev/null; cat > /tmp/crontab.nuevo && crontab /tmp/crontab.nuevo && rm -f /tmp/crontab.nuevo", texto.encode("utf-8"))


# ───────────────────────────── CLI ─────────────────────────────

def normalizar(datos: bytes) -> bytes:
    """Fin de línea LF: es lo que se compara y lo que se sube."""
    return datos.replace(b"\r\n", b"\n")


def _leer_repo(items: List[dict], repo_dir: Path) -> Tuple[Dict[str, str], Dict[str, bytes]]:
    hashes, datos = {}, {}
    for it in items:
        b = normalizar((repo_dir / it["repo"]).read_bytes())
        datos[it["repo"]] = b
        hashes[it["repo"]] = sha_contenido(b)
    return hashes, datos


def _imprimir(plan: dict, bloqueados: List[str], cron: Optional[dict]) -> None:
    print(f"IGUAL: {len(plan['igual'])} · ACTUALIZAR: {len(plan['actualizar'])} · NUEVO: {len(plan['nuevo'])} · "
          f"EXCLUIDOS: {len(plan['excluidos'])} · HUÉRFANOS en la VM: {len(plan['huerfanos'])}")
    for titulo, lista in (("ACTUALIZAR (el repo difiere de la VM)", plan["actualizar"]), ("NUEVO (falta en la VM)", plan["nuevo"])):
        if lista:
            print(f"\n{titulo}:")
            for e in lista:
                print(f"  {'[PROTEGIDO] ' if e['protegido'] else ''}{e['repo']}  ->  {e['destino']}:{e['ruta']}")
    if plan["excluidos"]:
        print("\nEXCLUIDOS a propósito:")
        for e in plan["excluidos"]:
            print(f"  {e['repo']}  ({'existe' if e['existe_en_vm'] else 'no existe'} en la VM): {e['motivo']}")
    if plan["huerfanos"]:
        print("\nHUÉRFANOS (en la VM, fuera del manifiesto; no se tocan):")
        for d, r in plan["huerfanos"]:
            print(f"  {d}:{r}")
    if bloqueados:
        print("\n!! Hay archivos PROTEGIDOS en el plan (bot, motor, sombras o modelo): --aplicar los rechaza sin --incluir-protegidos.")
    if cron is not None:
        print("\nCRONTAB vs deploy/crontab.vm:")
        if not (cron["solo_en_vm"] or cron["solo_en_archivo"] or cron["duplicadas_en_vm"]):
            print("  idéntico")
        if cron.get("reales_en_vm"):
            print(f"  ({len(cron['reales_en_vm'])} línea(s) de la instancia REAL: se preservan, no se tocan)")
        for k, t in (("solo_en_vm", "sólo en la VM"), ("solo_en_archivo", "sólo en el archivo"), ("duplicadas_en_vm", "duplicadas en la VM")):
            for l in cron[k]:
                print(f"  {t}: {l}")


def main(argv: Optional[List[str]] = None, fabrica=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--aplicar", action="store_true", help="sube lo que cambió (por defecto sólo se planifica)")
    ap.add_argument("--incluir-protegidos", action="store_true", help="permite tocar bot, motor, sombras y modelo del mapa")
    ap.add_argument("--cron", action="store_true", help="con --aplicar: instala deploy/crontab.vm (backup del actual)")
    ap.add_argument("--solo", help="patrón (fnmatch) de rutas del repo a considerar, p. ej. 'qa/*'")
    ap.add_argument("--json", action="store_true", help="imprime el plan en JSON")
    ap.add_argument("--host", default="openclaw-vm2")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    try:
        man = cargar_manifiesto()
        repo_hashes, repo_datos = _leer_repo(man["items"], REPO)
        vm = (fabrica or DestinoSSH)(a.host, man["destinos"])
        # los excluidos también se miran (para informar si existen), aunque nunca se suban
        pedidos = man["items"] + [{"destino": e["destino"], "ruta": e["ruta"]} for e in man["excluidos"]]
        vm_hashes, inventario = vm.leer_estado(pedidos)
        plan = armar_plan(man["items"], man["excluidos"], repo_hashes, vm_hashes, inventario, a.solo)
        cron = diferencias_crontab(vm.crontab(), CRONTAB_VM.read_text(encoding="utf-8")) if CRONTAB_VM.exists() else None
        if cron is not None:
            cron["reales_en_vm"] = crons_reales(vm.crontab())
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    bloqueados = bloqueados_por_proteccion(plan, a.incluir_protegidos)
    if a.json:
        print(json.dumps({"plan": {k: v for k, v in plan.items()}, "crontab": cron, "bloqueados": bloqueados}, ensure_ascii=False, indent=1, default=list))
    else:
        _imprimir(plan, bloqueados, cron)
    hay_cambios = bool(plan["actualizar"] or plan["nuevo"])
    hay_cron = bool(cron and (cron["solo_en_vm"] or cron["solo_en_archivo"]))
    if not a.aplicar:
        return 1 if (hay_cambios or hay_cron) else 0

    if bloqueados:
        print(f"\nABORTADO: {len(bloqueados)} archivo(s) protegido(s) en el plan y no se pidió --incluir-protegidos. No se subió nada.", file=sys.stderr)
        return 3
    sello = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = f"deploy-backups/{sello}"
    fallos = 0
    for e in plan["actualizar"] + plan["nuevo"]:
        datos = repo_datos[e["repo"]]
        try:
            vm.subir(e["destino"], e["ruta"], datos, e["ruta"].endswith(".sh"), backup)
            remoto = vm.hash_remoto(e["destino"], e["ruta"])
        except (RuntimeError, subprocess.SubprocessError) as ex:
            print(f"  FALLÓ {e['repo']}: {ex}", file=sys.stderr)
            fallos += 1
            continue
        ok = remoto == e["sha_repo"]
        print(f"  {'OK   ' if ok else 'ERROR'} {e['repo']} -> {e['destino']}:{e['ruta']}{'' if ok else '  (el hash remoto no coincide)'}")
        fallos += 0 if ok else 1
    if hay_cambios:
        print(f"\nBackup de lo reemplazado en la VM: ~/{backup}/")
    if a.cron and CRONTAB_VM.exists() and hay_cron:
        try:
            deseado = CRONTAB_VM.read_text(encoding="utf-8")
            actual = vm.crontab()
            vm.instalar_crontab(crontab_a_instalar(actual, deseado), f"crontab.bak-{sello}")
            if crons_reales(actual):
                print(f"  OK    {len(crons_reales(actual))} línea(s) de cron de la instancia REAL preservadas")
            de = diferencias_crontab(vm.crontab(), CRONTAB_VM.read_text(encoding="utf-8"))
            if de["solo_en_vm"] or de["solo_en_archivo"]:
                print("  ERROR el crontab instalado no coincide con deploy/crontab.vm", file=sys.stderr)
                fallos += 1
            else:
                print(f"  OK    crontab instalado (backup del anterior: ~/crontab.bak-{sello})")
        except (RuntimeError, subprocess.SubprocessError) as ex:
            print(f"  FALLÓ crontab: {ex}", file=sys.stderr)
            fallos += 1
    print("\nTERMINADO" + (f" con {fallos} error(es)" if fallos else " sin errores"))
    return 4 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
