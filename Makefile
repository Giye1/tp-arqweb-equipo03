PYTHON ?= python3
EXAMEN_VENV ?= .venv-examen
EXAMEN_PYTHON = $(abspath $(EXAMEN_VENV))/bin/python
EXAMEN_DEPS = $(EXAMEN_VENV)/.examen-deps

.PHONY: examen-deps examen-test examen-e2e

examen-deps: $(EXAMEN_DEPS)

$(EXAMEN_DEPS): cna/services/requirements.lock cna/services/notify-requirements.in cna/services/export-requirements.lock cna/services/media-requirements.lock
	$(PYTHON) -m venv --without-pip "$(EXAMEN_VENV)"
	@if ! "$(EXAMEN_PYTHON)" -m pip --version >/dev/null 2>&1; then \
		"$(EXAMEN_PYTHON)" -m ensurepip --upgrade || { \
			curl --fail --silent --show-error --location https://bootstrap.pypa.io/pip/pip.pyz -o "$(EXAMEN_VENV)/pip.pyz" && \
			"$(EXAMEN_PYTHON)" "$(EXAMEN_VENV)/pip.pyz" install pip; \
		}; \
	fi
	$(EXAMEN_PYTHON) -m pip install -r cna/services/notify-requirements.in -r cna/services/export-requirements.lock -r cna/services/media-requirements.lock
	touch "$@"

examen-test:
	mkdir -p resultados
	$(PYTHON) -B examen/junit.py --clear resultados/unit.xml resultados/verificacion.json
	@test -f "$(EXAMEN_DEPS)" && test -x "$(EXAMEN_PYTHON)" || { printf '%s\n' 'Ejecuta make examen-deps para preparar el entorno.' >&2; exit 1; }
	"$(EXAMEN_PYTHON)" -B -m unittest discover -s examen -p test_verificar.py
	cd cna/services && $(EXAMEN_PYTHON) -B ../../examen/junit.py ../../resultados/unit.xml discover tests

examen-e2e:
	mkdir -p resultados
	python3 examen/junit.py --clear resultados/gateway.xml resultados/deliveries.xml resultados/verificacion.json
	@test -f "$(EXAMEN_DEPS)" && test -x "$(EXAMEN_PYTHON)" || { printf '%s\n' 'Ejecuta make examen-deps para preparar el entorno.' >&2; exit 1; }
	NOTIFY_TEST_PYTHON="$(EXAMEN_PYTHON)" NOTIFY_RESULTS_DIR="$(CURDIR)/resultados" bash examen/test-deliveries-compose.sh
