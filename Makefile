IMAGE ?= voiceguard:local

.PHONY: run server test evaluate demo

run:
	docker build --target verify --tag $(IMAGE) .
	docker run --rm $(IMAGE)

server:
	docker compose --profile server up --build voiceguard-server

test:
	uv run --frozen pytest -q

evaluate:
	uv run --frozen python -m voiceguard.evaluation

demo:
	uv run --frozen python -m voiceguard.demo
