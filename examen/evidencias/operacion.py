"""Perform and correlate 15 authorized edits on a dedicated real BookStack page."""
import argparse
import json
import os
import shlex
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener, urlopen
from uuid import uuid4

SUBSCRIPTIONS = "/v2/subscriptions"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http(base, path, opener, method="GET", data=None, headers=None):
    request = Request(base.rstrip("/") + path, method=method,
                      data=json.dumps(data).encode() if data is not None else None,
                      headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with opener.open(request, timeout=5) as response:
            body = response.read()
            return json.loads(body) if body else None
    except HTTPError as error:
        raise RuntimeError(f"{method} {path.split('?')[0]}: HTTP {error.code}") from None
    except URLError:
        raise RuntimeError(f"{method} {path.split('?')[0]}: conexión fallida") from None


def wait_for(check, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.2)
    raise RuntimeError("La evidencia esperada no apareció dentro del plazo")


def json_lines(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bookstack", required=True)
    parser.add_argument("--gateway", required=True)
    parser.add_argument("--pagina", required=True, type=int)
    parser.add_argument("--bookstack-token-file", type=Path, required=True)
    parser.add_argument("--audit-key-file", type=Path, required=True)
    parser.add_argument("--ca", type=Path)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=18090)
    parser.add_argument("--receptor-url", required=True, help="URL accesible desde notify-svc, incluye /webhook")
    parser.add_argument("--notify-log-command", required=True)
    parser.add_argument("--confirmar-ediciones", action="store_true")
    args = parser.parse_args()
    if not args.confirmar_ediciones:
        parser.error("Confirma las 15 ediciones con --confirmar-ediciones en una página exclusiva de pruebas")
    for value in (args.bookstack, args.gateway):
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
            parser.error("BookStack y gateway requieren URLs HTTPS sin credenciales, query ni fragmentos")
    return args


def run(args):
    os.umask(0o077)
    run_id = uuid4().hex
    output = Path(__file__).resolve().parent / "salidas" / run_id
    output.mkdir(parents=True)
    receiver_file = output / "recepciones.jsonl"
    opener = build_opener(HTTPSHandler(context=ssl.create_default_context(cafile=args.ca)), NoRedirect())
    edit_headers = {"Authorization": "Token " + args.bookstack_token_file.read_text().strip()}
    audit_headers = {"X-API-Key": args.audit_key_file.read_text().strip()}
    page_path = f"/api/pages/{args.pagina}"
    audit_path = f"/v2/audit?entity=page&id={args.pagina}&limit=100"
    report = {"resultado": "incompleto", "pagina": args.pagina, "ediciones": []}
    process = None
    timer = None
    subscription_path = None

    def api(path, method="GET", data=None):
        return http(args.gateway, path, opener, method, data)

    def audit():
        rows = http(args.gateway, audit_path, opener, headers=audit_headers)["items"]
        return {row["event_id"] for row in rows if row.get("type") == "bookstack.page.updated"
                or row.get("action") == "updated"}

    def start_receiver():
        nonlocal process
        stub = Path(__file__).resolve().parents[1] / "stubs" / "receptor-operativo.py"
        with receiver_file.open("ab") as capture:
            process = subprocess.Popen(
                [sys.executable, "-B", str(stub), args.bind, str(args.port)],
                stdin=subprocess.PIPE, stdout=capture,
            )
            process.stdin.write(secret.encode() + b"\n")
            process.stdin.close()

    def stop_receiver():
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=5)

    def receiver_health():
        host = "127.0.0.1" if args.bind == "0.0.0.0" else args.bind
        try:
            with urlopen(f"http://{host}:{args.port}/health", timeout=1) as response:
                return response.status == 200
        except URLError:
            return False

    def edit(index, phase, outage_deadline=None):
        previous = audit()
        page = http(args.bookstack, page_path, opener, headers=edit_headers)
        field = "markdown" if page.get("markdown") else "html"
        marker = f"Examen {run_id} edición {index}"
        suffix = f"\n\n{marker}\n" if field == "markdown" else f"<p>{marker}</p>"
        record = {"indice": index, "fase": phase, "inicio": time.time()}
        report["ediciones"].append(record)
        http(args.bookstack, page_path, opener, "PUT", {field: page[field] + suffix}, edit_headers)
        record["edicion_confirmada"] = time.time()
        if outage_deadline and time.monotonic() >= outage_deadline:
            raise RuntimeError("Una edición no pudo completarse dentro de los 60 segundos")
        events = wait_for(lambda: audit() - previous, 8)
        if len(events) != 1:
            raise RuntimeError("No fue posible atribuir un único evento de auditoría a la edición")
        record["event_id"] = events.pop()
        return record

    def history(record, terminal=None):
        rows = api(subscription_path + "/deliveries")
        return next((row for row in rows if row["event_id"] == record["event_id"]
                     and (terminal is None or row["state"] == terminal)), None)

    try:
        created = api(SUBSCRIPTIONS, "POST", {"target_url": args.receptor_url,
                                             "events": ["bookstack.page.updated"]})
        secret = created["secret"]
        report["subscription_id"] = created["id"]
        subscription_path = SUBSCRIPTIONS + "/" + created["id"]
        start_receiver()
        wait_for(receiver_health, 30)
        for index in range(1, 11):
            record = edit(index, "receptor_activo")
            received = wait_for(lambda: next((entry for entry in json_lines(receiver_file)
                                if entry["event_id"] == record["event_id"]
                                and entry["page_id"] == args.pagina), None), 8)
            record["recepcion"] = received
            record["latencia_edicion_a_recepcion_ms"] = round((received["received_at"] - record["inicio"]) * 1000, 3)
            record["entrega"] = wait_for(lambda: history(record, "delivered"), 8)

        stop_receiver()
        report["receptor_detenido"] = time.time()
        outage_deadline = time.monotonic() + 60

        def restart():
            report["receptor_arranque"] = time.time()
            start_receiver()

        timer = threading.Timer(60, restart)
        timer.start()
        for index in range(11, 16):
            edit(index, "receptor_detenido", outage_deadline)
        timer.join()
        wait_for(receiver_health, 30)
        report["receptor_restaurado"] = time.time()
        report["interrupcion_segundos"] = round(report["receptor_restaurado"] - report["receptor_detenido"], 3)
        for record in report["ediciones"][10:]:
            def terminal():
                entry = history(record)
                return entry if entry and entry["state"] in {"failed", "delivered"} else None
            record["entrega"] = wait_for(terminal, 25)
        ids = {entry["event_id"] for entry in report["ediciones"]}
        evidence = []
        logs = subprocess.check_output(shlex.split(args.notify_log_command), timeout=20,
                                       stderr=subprocess.STDOUT)
        fields = ("timestamp", "event_id", "subscription_id", "attempt",
                  "duration_seconds", "result", "http_status")
        for line in logs.splitlines():
            try:
                entry = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if (isinstance(entry, dict) and entry.get("message") == "webhook_attempt"
                    and entry.get("subscription_id") == created["id"] and entry.get("event_id") in ids):
                evidence.append({field: entry[field] for field in fields})
        for record in report["ediciones"]:
            record["intentos"] = sorted((item for item in evidence if item["event_id"] == record["event_id"]),
                                        key=lambda item: item["attempt"])
            if len(record["intentos"]) != record["entrega"]["attempts"]:
                raise RuntimeError("El historial y los logs de intentos no coinciden")
        report["resultado"] = "capturado"
    finally:
        if timer:
            timer.join()
        stop_receiver()
        (output / "operacion.json").write_text(json.dumps(report, indent=2) + "\n")
        print(f"Evidencias operativas: {output}")
        if subscription_path:
            api(subscription_path, "DELETE")


if __name__ == "__main__":
    try:
        run(parse_args())
    except RuntimeError as error:
        print(error, file=sys.stderr)
        raise SystemExit(1) from None
