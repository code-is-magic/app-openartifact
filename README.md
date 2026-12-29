# app-openartifact

Run a disposable [OpenArtifact](https://github.com/openartifact/openartifact) registry and prove that a reader can recover an approved collection set after both the registry and PostgreSQL are recreated.

## Run the check

Install Docker with Compose, Python 3 and Node.js. The project devcontainer supplies the remaining tooling. From the checkout run these commands.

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
