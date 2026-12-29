# app-openartifact

Run a disposable [OpenArtifact](https://github.com/openartifact/openartifact) registry and prove that a reader can recover an approved collection set after both the registry and PostgreSQL are recreated.

## Run the check

Install Docker with Compose, Python 3.12 or newer and Node.js. The project devcontainer supplies the remaining tooling. From the checkout run these commands.

```sh
make up
make registry-check
make check
```

`make check` and the required core CI job include `registry-check`. Each check starts a unique Docker Compose project on an internal network. There are no published ports, real credentials, host file mounts or external repositories. Docker needs registry access to pull the three pinned images before the test. The check deletes its own containers, network and volumes on exit. If interrupted by a host failure, identify the exact project name from the run log before cleaning up its disposable volumes.

## What the check proves

```mermaid
flowchart LR
  P[Publisher] -->|PUT then read back| O[OpenArtifact]
  O --> D[(PostgreSQL)]
  O --> B[(Blob volume)]
  R[Reader] -->|GET after recreation| O
  R --> V[Verify against independent hashes]
```

**A1 · Storage.** The upstream [Ansible importer](https://github.com/openartifact/openartifact/blob/v0.33.0/pkg/ansible/collection.go#L204-L210) rejects non-regular members such as symlinks. Store entire original tarballs in [hosted raw repositories](https://github.com/openartifact/openartifact/blob/v0.33.0/docs/formats/raw.md). Consumers download and verify the complete set before offline installation. This path provides no Galaxy discovery, version resolution or proxy fallback.

**A2 · Trust.** The test client supplies a random initial administrator password via a file and logs out after provisioning two short-lived service accounts. Only the publisher can write. The local database and service keys are ephemeral test values visible to the Docker daemon. This fixture must never be used as a deployment definition. Keep real credentials, operational addresses, private archives and data recovery outside this project.

**A3 · Integrity.** [transfer.py](registry/transfer.py) routes one explicit namespace to `ansible-firstparty` and the other approved files to `ansible-approved`. The caller supplies a trusted registry origin, headers, an exact requirements SHA-256 and an independently pinned manifest SHA-256. The manifest contains one lowercase SHA-256, two spaces and the archive filename per line. Use a closed set of regular files named `namespace-collection-x.y.z.tar.gz`, one version per collection, up to 64 MiB each. Publication verifies the whole set, reads each write back and writes the completion manifest last. The reader verifies before publishing its local directory. A conflict is accepted only for matching bytes.

**A4 · Scope.** CI uses synthetic byte streams and checks permissions, immutability, retries, missing files and fresh reads after recreation. Real collection installation and a restore from independent backups require separate consumer evidence. Recreating containers reuses the volumes.

See [REPO.md](REPO.md) for the layout, [template docs](docs/template/README.md) for lifecycle commands and [the pinned images](registry/compose.yaml) for versions. Changes require review and green CI. Repository policy is managed through the organisation's approved settings procedure.

## Run the file-input image

**B1 · Build.** Run `make image IMAGE=local/openartifact:check` on the host, then `make registry-image-check IMAGE=local/openartifact:check` to exercise that local image. Omitting IMAGE from the check builds a temporary image and removes it afterwards. The core gate runs both the stock image test and the file-input test. The additional pinned Go image compiles a static launcher. Only its binary enters the pinned upstream image.

**B2 · Inputs.** Mount each file read-only in `/run/secrets` as UID 10001, mode 0400. Supply distinct, randomly generated values. Each file accepts one optional trailing newline. The launcher rejects symlinks, missing files, unsupported environment variables and additional arguments. Keep anonymous reads disabled.

| ID | File | Handoff |
| --- | --- | --- |
| B2a | `registry_admin_password` | Bootstrap password file for first start. Replacing it does not rotate the existing admin password. |
| B2b | `registry_db_password` | Same value as the database's own password file. Supplied to DB_PASSWORD. |
| B2c | `registry_storage_key` | OPENARTIFACT_SECRET_KEY. Retain separately for recovery. |
| B2d | `registry_auth_hmac` | AUTH_HMAC_KEY. Retain separately for recovery. |

Passwords accept 12–1024 printable ASCII characters excluding spaces. Keys accept 64–1024 ASCII letters or digits. All four accept a generated 64-character alphanumeric value. The launcher replaces itself with the stock server. The server's process environment still contains the three values it requires. Restrict host access and avoid process dumps. The integration test looks for the generated values in Docker configuration and logs before and after recreation.

**B3 · Publish.** The manual image workflow tests the local image before publishing a new commit-specific tag from main. It checks the pulled digest against the tested local image. Deployments pin that digest separately.
