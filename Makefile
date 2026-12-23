VENV = .venv
PYTHON = $(VENV)/bin/python3
PIP = $(VENV)/bin/pip

define ACTIVATE_VENV
	. $(VENV)/bin/activate
endef
export ACTIVATE_VENV

setup: requirements.txt
	python3 -m venv $(VENV)
	$(PIP) install -r requirements.txt
	$(ACTIVATE_VENV) && echo "Virtual environment activated"

run: docker-up migrate
	$(ACTIVATE_VENV) && $(PYTHON) __main__.py

migrate: docker-up
	$(ACTIVATE_VENV) && $(PYTHON) -m app.migrations migrate

DOCKER_COMPOSE := $(shell command -v docker-compose 2>/dev/null || echo "docker compose")

docker-up:
	docker ps | grep -q "redis-server" || $(DOCKER_COMPOSE) up -d redis
	docker ps | grep -q "mongo-server" || $(DOCKER_COMPOSE) up -d --wait mongodb

test:
	$(ACTIVATE_VENV) && python -m pytest tests/ -x -q

FAST = tests/forms tests/behavioral/scenarios tests/behavioral/golden tests/behavioral/test_harness.py tests/behavioral/contracts

test-fast:
	$(ACTIVATE_VENV) && python -m pytest $(FAST) -m "not slow and not soak" -x -q

.PHONY: logs data repair-birthdays soak command docs yaml-docs test-guard test test-fast lint fix rooms rooms-room rooms-test rooms-deploy

logs:
	$(ACTIVATE_VENV) && python -m scripts.keiko logs $(ARGS)

data:
	$(ACTIVATE_VENV) && python -m scripts.keiko data $(ARGS)

repair-birthdays:
	$(ACTIVATE_VENV) && python -m scripts.keiko birthdays repair $(ARGS)

soak:
	$(ACTIVATE_VENV) && python -m scripts.keiko soak $(SOAK_ARGS)

test-guard:
	$(ACTIVATE_VENV) && python -m scripts.keiko testguard $(ARGS)

command:
	$(ACTIVATE_VENV) && python -m scripts.keiko.command $(name) $(if $(filter yes,$(form)),--form)

docs:
	$(ACTIVATE_VENV) && python -m scripts.keiko docs $(ARGS)

yaml-docs: docs

lint:
	$(ACTIVATE_VENV) && ruff check app/data app/forms app/core/app_commands.py app/core/calendar.py app/core/commands.py app/core/conditions.py app/core/design.py app/core/emoji.py app/core/markdown.py app/core/facts.py app/core/flows.py app/core/tokens.py app/core/dispatch.py app/core/i18n.py app/core/copy_schema.py app/core/groups.py app/core/mentions.py app/core/lives.py app/core/locks.py app/core/posted.py app/core/replies.py app/core/retention.py app/core/ladder.py app/core/tallies.py app/core/cooldowns.py app/core/presence.py app/core/log_cards.py app/integrations/loki.py app/integrations/r2.py app/integrations/youtube/hub.py app/integrations/kick app/integrations/twitch/accounts.py app/commands app/decorators.py app/types/cogs.py app/ui/pagination.py app/ui/control_card.py app/ui/embed.py app/ui/records.py app/ui/step_strip.py app/ui/message_actions.py app/ui/painting.py app/migrations tests/forms tests/core && ruff check --select F401,F821 app && ruff format --check app/data app/forms app/core/app_commands.py app/core/calendar.py app/core/commands.py app/core/conditions.py app/core/design.py app/core/emoji.py app/core/markdown.py app/core/facts.py app/core/flows.py app/core/tokens.py app/core/dispatch.py app/core/i18n.py app/core/copy_schema.py app/core/groups.py app/core/mentions.py app/core/lives.py app/core/locks.py app/core/posted.py app/core/replies.py app/core/retention.py app/core/ladder.py app/core/tallies.py app/core/cooldowns.py app/core/presence.py app/core/log_cards.py app/integrations/loki.py app/integrations/r2.py app/integrations/youtube/hub.py app/integrations/kick app/integrations/twitch/accounts.py app/commands app/decorators.py app/types/cogs.py app/ui/pagination.py app/ui/control_card.py app/ui/embed.py app/ui/records.py app/ui/step_strip.py app/ui/message_actions.py app/ui/painting.py app/migrations tests/forms tests/core && ruff format --check app scripts tests && ruff check --select I,UP006,UP007,UP035,UP045,F401,C901 app scripts tests && mypy

fix:
	$(ACTIVATE_VENV) && ruff check --fix-only --select I,UP006,UP007,UP035,UP045,F401 app scripts tests \
	  && python -m scripts.keiko style fix app scripts tests \
	  && ruff format app scripts tests

rooms/node_modules: rooms/package-lock.json
	cd rooms && npm ci
	@touch rooms/node_modules

rooms: rooms/node_modules
	cd rooms && node scripts/local.mjs $(if $(filter 1 yes,$(TUNNEL)),--tunnel)

rooms-room:
	cd rooms && node scripts/room.mjs $(ARGS)

rooms-test: rooms/node_modules
	cd rooms && npm run typecheck && npm test && npx playwright install chromium && npm run e2e

rooms-deploy: rooms/node_modules
	cd rooms && npm run deploy

clean:
	rm -rf __pycache__
	rm -rf $(VENV)
