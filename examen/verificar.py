"""Collect verifiable test outcomes. Missing reports or cases never pass."""
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def inspect_report(path):
    if not path.is_file():
        return {"estado": "no_ejecutado", "archivo": path.name, "casos": {}}
    data = path.read_bytes()
    result = {"archivo": path.name, "sha256": hashlib.sha256(data).hexdigest(), "casos": {}}
    try:
        root = ET.fromstring(data)
        if root.tag != "testsuite" or not len(root.findall("testcase")):
            raise ValueError("Informe vacío o inesperado")
        result["entorno"] = root.get("environment", "sin_indicar")
        for case in root.findall("testcase"):
            case_id = f"{case.attrib['classname']}.{case.attrib['name']}"
            if case_id in result["casos"] or not all(tag.tag in {"failure", "error", "skipped"} for tag in case):
                raise ValueError("Caso duplicado o con resultado desconocido")
            if case.find("failure") is not None or case.find("error") is not None:
                state = "fallido"
            elif case.find("skipped") is not None:
                state = "omitido"
            else:
                state = "aprobado"
            result["casos"][case_id] = state
        counts = {"tests": len(result["casos"])}
        for count, tag in (("failures", "failure"), ("errors", "error"), ("skipped", "skipped")):
            counts[count] = len(root.findall(f"testcase/{tag}"))
        if any(int(root.attrib[key]) != count for key, count in counts.items()):
            raise ValueError("Recuento inconsistente")
    except (ET.ParseError, ValueError, KeyError):
        return result | {"estado": "invalido", "casos": {}}
    result["estado"] = "aprobado" if all(
        state == "aprobado" for state in result["casos"].values()
    ) else "fallido"
    return result


def main(directory):
    reports = {name: inspect_report(directory / f"{name}.xml")
               for name in ("unit", "gateway", "deliveries")}
    cases = {
        "r1_unit": ("unit", "test_notify.SubscriptionTests.test_create_encrypt_list_and_delete"),
        "r1_gateway": ("gateway", "test_gateway.GatewayTests.test_subscription_lifecycle"),
        "r1_invalid": ("gateway", "test_gateway.GatewayTests.test_invalid_entries_and_private_backend_routes"),
        "t1": ("deliveries", "test_deliveries.Deliveries.test_t1_exact_signed_bytes_and_altered_signature"),
        "t2": ("deliveries", "test_deliveries.Deliveries.test_t2_backoff_then_success"),
        "t3": ("deliveries", "test_deliveries.Deliveries.test_t3_permanent_failure_and_slow_receiver_isolation"),
        "t4": ("deliveries", "test_deliveries.Deliveries.test_t4_restart_pending_and_duplicate_event"),
        "dlq_429": ("deliveries", "test_deliveries.Deliveries.test_429_and_exhausted_dlq"),
        "conexion": ("deliveries", "test_deliveries.Deliveries.test_transient_disconnect_retries"),
        "reserva": ("deliveries", "test_deliveries.Deliveries.test_expired_reservation_recovers_after_restart"),
        "observabilidad": ("deliveries", "test_deliveries.Deliveries.test_r5_observability"),
    }
    coverage = {
        "R1": ("r1_unit", "r1_gateway", "r1_invalid"),
        "R2": ("t1", "t4"),
        "R3": ("t2", "t3", "dlq_429", "conexion"),
        "R4": ("t4", "reserva"),
        "R5": ("observabilidad",),
        "T1": ("t1",), "T2": ("t2",), "T3": ("t3",), "T4": ("t4",),
    }
    verification = {}
    for requirement, keys in coverage.items():
        evidence = []
        for key in keys:
            suite, case_id = cases[key]
            report = reports[suite]
            state = report["casos"].get(case_id, "no_ejecutado")
            if report["estado"] == "invalido":
                state = "invalido"
            evidence.append({"archivo": report["archivo"], "caso": case_id, "estado": state})
        states = {entry["estado"] for entry in evidence}
        state = ("invalido" if "invalido" in states else "fallido" if "fallido" in states
                 else "omitido" if "omitido" in states
                 else "no_ejecutado" if "no_ejecutado" in states else "aprobado")
        verification[requirement] = {"estado": state, "evidencias": evidence}
    requirements = [
        {
            "id": requirement,
            "resultado": "pasa" if entry["estado"] == "aprobado" else "falla",
            "detalle": "; ".join(
                f"{item['archivo']} / {item['caso']} ({item['estado']})"
                for item in entry["evidencias"]
            ),
        }
        for requirement, entry in verification.items()
        if requirement.startswith("R")
    ]
    passed = all(entry["estado"] == "aprobado" for entry in [*reports.values(), *verification.values()])
    output = {"resultado": "aprobado" if passed else "incompleto_o_fallido",
              "requisitos": requirements, "informes": reports, "verificaciones": verification}
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "verificacion.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
