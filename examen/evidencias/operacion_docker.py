"""Captura complementaria E1 con quince páginas nuevas y un receptor Docker."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import signal
import socket
import ssl
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, build_opener
from uuid import uuid4

from operacion import NoRedirect, SUBSCRIPTIONS, http, wait_for
from conciliar_intentos import parse_attempts

IMAGE = "python:3.13-slim-bookworm"
STUB = Path(__file__).resolve().parents[1] / "stubs" / "receptor-operativo.py"
PORT = 18090
OUTAGE = 60
EDIT_AT = 54
TERMINAL = {"delivered", "failed"}


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bookstack", default="https://bookstack.local")
    parser.add_argument("--gateway", default="https://api.bookstack.local")
    parser.add_argument("--receptor-ip", required=True)
    parser.add_argument("--bookstack-token-file", type=Path, required=True)
    parser.add_argument("--audit-key-file", type=Path, required=True)
    parser.add_argument("--ca", type=Path)
    parser.add_argument("--confirmar-ediciones", action="store_true", required=True)
    args = parser.parse_args()
    for value in (args.bookstack, args.gateway):
        url = urlsplit(value)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.query or url.fragment or url.path not in ("", "/")):
            parser.error("BookStack y gateway requieren un origen HTTPS sin credenciales")
    try:
        args.receptor_ip = str(IPv4Address(args.receptor_ip))
    except ValueError:
        parser.error("--receptor-ip requiere una IPv4 de VM1 alcanzable desde notify-svc")
    return args


def docker(*args, include_stderr=False):
    command = subprocess.run(
        ["sudo", "-n", "docker", *args], stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if include_stderr else subprocess.PIPE, timeout=25,
    )
    if command.returncode:
        raise RuntimeError(f"Docker {args[0]} falló (código {command.returncode})")
    return command.stdout


class Receiver:
    def __init__(self, name, ip, capture):
        self.name = name
        self.ip = ip
        self.capture = capture
        self.client = None

    def create(self, image_id):
        docker("create", "--pull=never", "--interactive", "--network=host",
               "--name", self.name,
               "--mount", f"type=bind,source={STUB},target=/receptor.py,readonly",
               image_id, "python", "-B", "/receptor.py", self.ip, str(PORT))

    def start(self, secret):
        with self.capture.open("ab") as output:
            self.client = subprocess.Popen(
                ["sudo", "-n", "docker", "start", "--attach", "--interactive", self.name],
                stdin=subprocess.PIPE, stdout=output, stderr=subprocess.DEVNULL,
            )
        self.client.stdin.write(secret.encode() + b"\n")
        self.client.stdin.flush()

    def healthy(self):
        if self.client.poll() is not None:
            raise RuntimeError("El contenedor receptor terminó durante el arranque")
        opener = build_opener(ProxyHandler({}), NoRedirect())
        try:
            with opener.open(f"http://{self.ip}:{PORT}/health", timeout=0.5) as response:
                return response.status == 200
        except (URLError, TimeoutError):
            return False

    def stop(self):
        docker("stop", "--time", "1", self.name)
        self.reap()

    def reap(self):
        if self.client:
            try:
                self.client.wait(timeout=5)
            finally:
                self.client.stdin.close()


def receipts(path):
    # El proceso puede estar escribiendo la última línea durante una consulta.
    return [json.loads(line) for line in path.read_bytes().splitlines(keepends=True)
            if line.endswith(b"\n")]


def attempt_logs(subscription_id, event_ids, since):
    # StreamHandler() de notify-svc escribe en stderr, también con --raw.
    raw = docker("service", "logs", "--raw", "--since", since, "cna_notify", include_stderr=True)
    return parse_attempts(raw, subscription_id, event_ids)


def run(args):
    os.umask(0o077)
    started = datetime.now().astimezone().isoformat()
    run_id = uuid4().hex
    output = STUB.parents[1] / "evidencias" / "salidas" / f"EX-B-E1-02-{run_id}"
    output.mkdir(parents=True)
    receiver = Receiver(f"ex-b-e1-{run_id}", args.receptor_ip, output / "recepciones.jsonl")
    report = {"resultado": "incompleto", "libro_id": 2, "contenedor": receiver.name,
              "imagen": IMAGE, "paginas": [], "limpieza": {}}
    subscription = None
    container = False
    def gateway(path, method="GET", data=None, headers=None):
        return http(args.gateway, path, opener, method, data, headers)

    def book(path, method="GET", data=None):
        return http(args.bookstack, path, opener, method, data, book_headers)

    def audit(record):
        rows = gateway(f"/v2/audit?entity=page&id={record['page_id']}&limit=100",
                       headers=audit_headers)["items"]
        return {row["event_id"] for row in rows if row.get("type") == "bookstack.page.updated"
                or row.get("action") == "updated"}

    def edit(record):
        record["inicio"] = time.time()
        record["inicio_monotonico"] = time.monotonic()
        book(f"/api/pages/{record['page_id']}", "PUT", {"html": f"<p>Edición {record['nombre']}</p>"})
        record["edicion_confirmada"] = time.time()
        record["confirmacion_monotonica"] = time.monotonic()

    def correlate(record):
        events = wait_for(lambda: audit(record), 15)
        if len(events) != 1:
            raise RuntimeError(f"Correlación ambigua en página {record['page_id']}")
        record["event_id"] = events.pop()

    def collect(records):
        def observe():
            history = {row["event_id"]: row for row in gateway(subscription + "/deliveries")}
            received = receipts(receiver.capture)
            for record in records:
                event_id = record["event_id"]
                record["entrega"] = history.get(event_id)
                record["recepciones"] = [
                    row for row in received if row["event_id"] == event_id
                    and row["page_id"] == record["page_id"] and row["hmac_valido"]
                ]
                if record["recepciones"]:
                    first = record["recepciones"][0]["received_at"]
                    record["latencia_edicion_a_recepcion_ms"] = round((first - record["inicio"]) * 1000, 3)
            return all(row["entrega"] and row["entrega"]["state"] in TERMINAL
                       and (row["entrega"]["state"] == "failed" or row["recepciones"]) for row in records)
        wait_for(observe, 40)

    try:
        opener = build_opener(ProxyHandler({}),
                              HTTPSHandler(context=ssl.create_default_context(cafile=args.ca)), NoRedirect())
        token = args.bookstack_token_file.read_text().strip()
        key = args.audit_key_file.read_text().strip()
        if not token or not key:
            raise RuntimeError("Los archivos de credenciales deben contener valores")
        book_headers = {"Authorization": "Token " + token}
        audit_headers = {"X-API-Key": key}
        image_id = docker("image", "inspect", "--format", "{{.Id}}", IMAGE).decode().strip()
        report["imagen_id"] = image_id
        docker("service", "logs", "--raw", "--since", started, "cna_notify")
        book("/api/books/2")
        gateway("/v2/audit?entity=page&id=1&limit=1", headers=audit_headers)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind((args.receptor_ip, PORT))
            except OSError:
                raise RuntimeError("El puerto del receptor no está disponible en la IP indicada") from None
        receiver.create(image_id)
        container = True
        created = gateway(SUBSCRIPTIONS, "POST", {"target_url": f"http://{args.receptor_ip}:{PORT}/webhook",
                                                 "events": ["bookstack.page.updated"]})
        report["subscription_id"] = created["id"]
        subscription = SUBSCRIPTIONS + "/" + created["id"]
        secret = created["secret"]
        receiver.start(secret)
        wait_for(receiver.healthy, 15)

        for index in range(1, 16):
            name = f"EX-B-E1-02 {run_id} {index:02d}"
            page = book("/api/pages", "POST", {"book_id": 2, "name": name, "html": "<p>Preparación E1</p>"})
            report["paginas"].append({"indice": index, "nombre": name, "page_id": page["id"],
                                      "fase": "activo" if index <= 10 else "corte"})
        active, late = report["paginas"][:10], report["paginas"][10:]
        for record in active:
            edit(record)
            correlate(record)
            collect([record])
            if record["entrega"]["state"] != "delivered":
                raise RuntimeError(f"Falló una entrega de control en página {record['page_id']}")

        receiver.stop()
        stopped = time.monotonic()
        report["receptor_detenido"] = time.time()
        with ThreadPoolExecutor(max_workers=5) as pool:
            time.sleep(max(0, stopped + EDIT_AT - time.monotonic()))
            futures = [pool.submit(edit, record) for record in late]
            time.sleep(max(0, stopped + OUTAGE - time.monotonic()))
            report["receptor_reinicio_solicitado"] = time.time()
            receiver.start(secret)
            wait_for(receiver.healthy, 15)
            report["interrupcion_segundos"] = round(time.monotonic() - stopped, 3)
            report["receptor_restaurado"] = time.time()
            for future in futures:
                future.result()
            list(pool.map(correlate, late))
        for record in late:
            record["confirmada_durante_corte"] = record["confirmacion_monotonica"] < stopped + OUTAGE
        collect(late)
        report["resultado"] = "capturado"
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired, KeyboardInterrupt) as error:
        report["error"] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        raise
    finally:
        try:
            ids = {row["event_id"] for row in report["paginas"] if "event_id" in row}
            if ids:
                evidence = attempt_logs(report["subscription_id"], ids, started)
                for row in report["paginas"]:
                    if "event_id" not in row:
                        continue
                    attempts = sorted(evidence[row["event_id"]], key=lambda item: item["attempt"])
                    row["intentos"] = attempts
                    expected = (row.get("entrega") or {}).get("attempts")
                    row["intentos_conciliados"] = (expected == len(attempts)
                                                  and 1 <= len(attempts) <= 5
                                                  and [item["attempt"] for item in attempts]
                                                  == list(range(1, len(attempts) + 1)))
                    if not row["intentos_conciliados"]:
                        report["resultado"] = "incompleto"
                    if row["fase"] == "corte" and "receptor_restaurado" in report:
                        row["intentos_fallidos_durante_corte"] = [
                            item["attempt"] for item in attempts if item["result"] != "delivered"
                            and report["receptor_detenido"] <= datetime.fromisoformat(item["timestamp"]).timestamp()
                            < report["receptor_reinicio_solicitado"]
                        ]
                        row["entregada_tras_corte"] = any(
                            item["received_at"] >= report["receptor_reinicio_solicitado"]
                            for item in row.get("recepciones", [])
                        ) and (row.get("entrega") or {}).get("state") == "delivered"
                        row["recuperacion_con_reintento"] = bool(
                            row.get("confirmada_durante_corte") and row["intentos_conciliados"]
                            and row["intentos_fallidos_durante_corte"] and row["entregada_tras_corte"]
                        )
        except (RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired):
            report["resultado"] = "incompleto"
            report["error_intentos"] = True
        for resource, cleanup in (
            ("suscripcion_desactivada", lambda: gateway(subscription, "DELETE") if subscription else None),
            ("contenedor_eliminado", lambda: docker("rm", "--force", receiver.name) if container else None),
            ("cliente_receptor_finalizado", receiver.reap),
        ):
            try:
                cleanup()
                report["limpieza"][resource] = True
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                report["limpieza"][resource] = False
                report["resultado"] = "incompleto"
        pages = report["paginas"]
        report["resumen"] = {
            "paginas_creadas": len(pages),
            "ediciones_confirmadas": sum("edicion_confirmada" in row for row in pages),
            "entregadas_con_hmac": sum(bool(row.get("recepciones"))
                                       and (row.get("entrega") or {}).get("state") == "delivered" for row in pages),
            "fallidas": sum((row.get("entrega") or {}).get("state") == "failed" for row in pages),
            "intentos_observados": sum(len(row.get("intentos", [])) for row in pages),
            "recuperadas_con_reintento": sum(row.get("recuperacion_con_reintento", False) for row in pages),
        }
        (output / "operacion.json").write_text(json.dumps(report, indent=2) + "\n")
        print(f"Evidencias operativas: {output}")
    if report["resultado"] != "capturado":
        raise RuntimeError("La evidencia quedó incompleta")


if __name__ == "__main__":
    def terminate(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)
    try:
        run(parse_args())
    except RuntimeError as error:
        sys.exit(str(error))
    except (KeyboardInterrupt, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        sys.exit(f"Ejecución interrumpida ({type(error).__name__})")
