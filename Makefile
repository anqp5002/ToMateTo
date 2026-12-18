PYTHON ?= python

.PHONY: check-identity check-content check-social check-notification check-discovery check-all

check-identity:
	cd backend && $(PYTHON) scripts/check_service.py identity

check-content:
	cd backend && $(PYTHON) scripts/check_service.py content

check-social:
	cd backend && $(PYTHON) scripts/check_service.py social

check-notification:
	cd backend && $(PYTHON) scripts/check_service.py notification

check-discovery:
	cd backend && $(PYTHON) scripts/check_service.py discovery
ifeq ($(DISCOVERY_LIVE),1)
	$(PYTHON) backend/scripts/check_discovery_container.py
endif

check-all: check-identity check-content check-social check-notification check-discovery
