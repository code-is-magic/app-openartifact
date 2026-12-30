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

**B1 · Build.** Run `make image IMAGE=local/openartifact:check` on the host, then `make registry-image-check IMAGE=local/openartifact:check` to exercise that local image. Omitting IMAGE from the check builds a temporary image and removes it afterwards. The core gate runs both the stock image test and the file-input test. The additional pinned Go image compiles the launcher and the optional seed service. Only the two binaries enter the pinned upstream image.

**B2 · Inputs.** Mount each file read-only in `/run/secrets` as UID 10001, mode 0400. Supply distinct, randomly generated values. Each file accepts one optional trailing newline. The launcher rejects symlinks, missing files, unsupported environment variables and additional arguments. Keep anonymous reads disabled.

| ID | File | Handoff |
| --- | --- | --- |
| B2a | `registry_admin_password` | Bootstrap password file for first start. Replacing it does not rotate the existing admin password. |
| B2b | `registry_db_password` | Same value as the database's own password file. Supplied to DB_PASSWORD. |
| B2c | `registry_storage_key` | OPENARTIFACT_SECRET_KEY. Retain separately for recovery. |
| B2d | `registry_auth_hmac` | AUTH_HMAC_KEY. Retain separately for recovery. |

Passwords accept 12–1024 printable ASCII characters excluding spaces. Keys accept 64–1024 ASCII letters or digits. All four accept a generated 64-character alphanumeric value. The launcher replaces itself with the stock server. The server's process environment still contains the three values it requires. Restrict host access and avoid process dumps. The integration test looks for the generated values in Docker configuration and logs before and after recreation.

**B3 · Publish.** The manual image workflow tests the local image before publishing a new commit-specific tag from main. It checks the pulled digest against the tested local image. Deployments pin that digest separately.

## Optional emergency Galaxy origin

**C1 · Isolation.** The default entrypoint still starts only the registry. To serve an offline set, use the same image in a separate, unprivileged service named `seed`. Override the entrypoint with `/app/seed`. Run as 10001:10001 with a read-only root, all capabilities dropped, no credentials, no published ports and only a read-only volume mounted at `/seed`. Any client on its network can read the set. Keep that network private. Use `/app/seed -healthcheck` to test `GET /health`.

**C2 · Input.** An approved operator verifies the source and independent checksums first. Stage a directory of original, unmodified tarballs and a trusted `SHA256SUMS` file, readable by the service. Each line has one lowercase SHA-256 digest, two spaces and a basename of the form `namespace-name-x.y.z.tar.gz`. Use lowercase collection identifiers and stable releases. Include every required dependency in the seed or another reachable repository. No extra files, subdirectories or filesystem links. The service accepts up to 64 files totalling 12 MiB compressed, 256 MiB expanded per archive and 64 KiB each for the checksum file and each manifest. It reads only the regular root `MANIFEST.json` inside each archive and never extracts or follows archive links.

**C3 · Activation.** Stop only the seed service while swapping the fully staged directory into `/seed/current`. Keep the previous directory outside `current` for rollback. Restart the service to validate the entire set and load an in-memory snapshot. A missing `current` starts healthy with no archives. Any invalid set prevents startup. Verify each required version, dependency and digest through the proxy before use. To roll back, restore the previous directory and restart. The service ignores changes on disk until restart.

**C4 · Registry.** The origin `http://seed:8182` serves Galaxy v3 version lists, version details and exact downloads over GET and HEAD. Point a dedicated Ansible proxy at it. The launcher accepts the optional registry setting `OPENARTIFACT_ALLOW_PRIVATE_UPSTREAMS=true` only with that exact value. It is absent by default. Enabling it allows private upstreams across the instance, so review all upstreams and restrict network access and repository administration first. The seed has no publication dates or signatures and cannot enforce a minimum upstream age. Keep ordinary publication and version choice independent of this emergency input.

**C5 · Check.** The pinned build runs Go tests. `make registry-image-check` also tests empty startup, a restart with a synthetic set, denied writes, dependency metadata and byte identity directly and through the real proxy. No real collections enter the build or test context.
