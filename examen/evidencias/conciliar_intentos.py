"""Concilia los registros recuperados de E1-02 sin modificar los originales."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
from statistics import mean


def parse_attempts(raw, subscription_id, event_ids):
    fields = ("timestamp", "event_id", "subscription_id", "attempt",
              "duration_seconds", "result", "http_status")
    result = {event_id: [] for event_id in event_ids}
    for line in raw.splitlines():
        try:
            entry = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if (isinstance(entry, dict) and entry.get("message") == "webhook_attempt"
                and entry.get("subscription_id") == subscription_id
                and entry.get("event_id") in result):
            result[entry["event_id"]].append({field: entry[field] for field in fields})
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def reconcile(folder):
    report = json.loads((folder / "operacion.json").read_text())
    pages = report["paginas"]
    ids = {page["event_id"] for page in pages}
    phases = Counter(page["fase"] for page in pages)
    require(phases == {"activo": 10, "corte": 5} and len(ids) == len(pages)
            and len({page["page_id"] for page in pages}) == len(pages),
            "Se requieren diez controles y cinco ediciones de corte con IDs distintos")
    rows = [json.loads(line) for line in (folder / "recepciones.jsonl").read_bytes().splitlines()]
    received = {row["event_id"]: row for row in rows}
    require(len(rows) == len(ids) and set(received) == ids, "Recepciones ausentes o duplicadas")
    subscription = report["subscription_id"]
    attempts = parse_attempts((folder / "intentos.jsonl").read_bytes(), subscription, ids)
    stopped = report["receptor_detenido"]
    restarting = report["receptor_reinicio_solicitado"]
    restored = report["receptor_restaurado"]
    require(stopped + 60 <= restarting <= restored
            and round(restored - stopped, 3) == report["interrupcion_segundos"],
            "Cronología de interrupción inconsistente")
    latencies = []
    counts = Counter()
    reconciled = []
    for page in pages:
        event_id = page["event_id"]
        history = page["entrega"]
        receipt = received[event_id]
        group = sorted(attempts[event_id], key=lambda row: row["attempt"])
        count = history["attempts"]
        require(history["event_id"] == event_id and history["state"] == "delivered"
                and history["last_http_status"] == receipt["http_status"] == 200
                and receipt["hmac_valido"] is True and receipt["page_id"] == page["page_id"]
                and page["recepciones"] == [receipt], f"Historial o recepción inconsistente para {event_id}")
        require(1 <= count <= 5 and [row["attempt"] for row in group] == list(range(1, count + 1))
                and group[-1]["result"] == "delivered" and group[-1]["http_status"] == 200,
                f"Intentos ausentes, duplicados o inconsistentes para {event_id}")
        latency = round((receipt["received_at"] - page["inicio"]) * 1000, 3)
        require(0 <= latency == page["latencia_edicion_a_recepcion_ms"],
                f"Latencia inconsistente para {event_id}")
        recovered = page["fase"] == "corte"
        if recovered:
            require(stopped <= page["inicio"] <= page["edicion_confirmada"] < restarting
                    and receipt["received_at"] >= restored and count == 4
                    and all(row["result"] == "connection_error" and row["http_status"] is None
                            and stopped <= datetime.fromisoformat(row["timestamp"]).timestamp() < restarting
                            for row in group[:-1]),
                    f"Recuperación no acreditada para {event_id}")
        else:
            require(count == 1 and receipt["received_at"] < stopped,
                    f"Control inconsistente para {event_id}")
            latencies.append(latency)
        counts.update(row["result"] for row in group)
        reconciled.append({"event_id": event_id, "page_id": page["page_id"], "estado": history["state"],
                           "hmac_valido": True, "recuperada": recovered,
                           "latencia_ms": latency, "intentos": group})
    return {"resultado_original": report["resultado"], "resultado_conciliacion": "verificado",
            "subscription_id": subscription, "ediciones": len(pages), "intentos_por_resultado": dict(counts),
            "intentos_totales": sum(counts.values()), "entregas_hmac_validas": len(received),
            "recuperadas": phases["corte"], "interrupcion_segundos": report["interrupcion_segundos"],
            "latencia_normal_ms": {"promedio": round(mean(latencies), 3),
                                   "minima": min(latencies), "maxima": max(latencies)},
            "entregas": reconciled}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("carpeta", nargs="?", type=Path, default=Path(__file__).parent / "EX-B-E1-02")
    args = parser.parse_args()
    try:
        result = reconcile(args.carpeta)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f"Conciliación fallida ({type(error).__name__})\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
