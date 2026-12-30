# This project's own make targets (seeded by template-core; yours to change). Document each with
# `## ` so `make help` lists it. Keep recipes to single tool or script invocations (logic goes in
# tools/ or a stack's code). The root Makefile includes this file on the host and in the
# devcontainer, before the bridge:
# - most targets go inside the `ifeq` below: on the host, the bridge re-runs them in the devcontainer;
# - a target that must run on the host (it needs your git or gh credentials, or Docker as you) goes
#   outside it, listed in HOST_TARGETS.
#
# HOST_TARGETS += release
# .PHONY: release
# release: ## host: tag and push a release: VERSION=v1.2.3
# 	python3 tools/dev.py dk release tag $(VERSION)

# What targets in the devcontainer get from the host, as environment variables (nothing else reaches
# them; docs/template/core.md, "Passing a setting or a secret"). A secret is named by where 1Password
# keeps it, never by its value:
# FORWARD_ENV += E2E_PORT
# SECRET_API_KEY := op://<vault>/<item>/<field>
# SECRETS_FOR_seed := API_KEY

# A check of your own that a PR has to pass in CI, beside the template's (docs/template/core.md, "An
# end-to-end check of your own"):
# SMOKE_CHECKS += e2e

ifeq ($(IN_DEVCONTAINER),1)
# .PHONY: seed
# seed: ## load example data
# 	uv --directory python run python -m mypackage.seed
endif

# Fresh, isolated registry. The core job runs the same check as a developer.
SMOKE_CHECKS += registry-check
ifeq ($(IN_DEVCONTAINER),1)
.PHONY: registry-check
registry-check: ## check the upstream registry with disposable data
	python3 -B registry/verify.py
endif

HOST_TARGETS += image
.PHONY: image
image: ## build and label the file-input image locally with IMAGE=<tag>
	revision=$${GITHUB_SHA:-$$(git rev-parse HEAD)} && docker build \
		--label org.opencontainers.image.source=https://github.com/code-is-magic/app-openartifact \
		--label org.opencontainers.image.revision="$$revision" \
		--tag "$${IMAGE:?set IMAGE to a local image tag}" registry/launcher

SMOKE_CHECKS += registry-image-check
HOST_TARGETS += registry-image-check
.PHONY: registry-image-check
registry-image-check: ## check mounted credentials on a fresh build or an existing local IMAGE
	python3 -B registry/verify.py --image

HOST_TARGETS += seed-format
.PHONY: seed-format
seed-format: ## format Go sources with the same pinned builder used by the image
	docker run --rm --network none --user "$$(id -u):$$(id -g)" \
		-v "$(CURDIR)/registry/launcher:/src" -w /src \
		"$$(awk 'NR==1 {print $$2}' registry/launcher/Dockerfile)" gofmt -w main.go seed
