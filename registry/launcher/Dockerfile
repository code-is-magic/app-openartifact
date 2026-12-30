FROM golang:1.27-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS build
WORKDIR /src
COPY main.go .
RUN CGO_ENABLED=0 GOOS=linux GOPROXY=off go build -trimpath -ldflags="-s -w" -o /launch main.go

COPY seed/ ./seed/
RUN CGO_ENABLED=0 GOPROXY=off go test ./seed/*.go && \
    CGO_ENABLED=0 GOOS=linux GOPROXY=off go build -trimpath -ldflags="-s -w" -o /seed seed/main.go

FROM ghcr.io/openartifact/openartifact:0.33.0@sha256:fe995dee0a0f8278aa68102a7a9f6590037a249bbd5ddeacf1fdf8b052534d9e
COPY --from=build /launch /app/launch
COPY --from=build /seed /app/seed
ENTRYPOINT ["/app/launch"]
