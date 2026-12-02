"""Render the versioned gateway and monitoring files for the exam subnet."""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = (
    "deploy/b5-gateway/cna-api.conf",
    "observability/cna-observabilidad-interna.conf",
    "observability/prometheus.yml",
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directorio", type=Path)
    output = parser.parse_args().directorio
    output.mkdir(parents=True, exist_ok=True)
    for filename in FILES:
        source = ROOT / filename
        config = source.read_text().replace("192.168.145.129", "192.168.95.128")
        config = config.replace("192.168.145.130", "192.168.95.129")
        (output / source.name).write_text(config)


if __name__ == "__main__":
    main()
