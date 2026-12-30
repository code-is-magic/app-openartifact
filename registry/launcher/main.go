// Start the pinned server with runtime credentials from protected, read-only mounts.
package main

import (
	"bytes"
	"fmt"
	"io"
	"os"
	"strings"
	"syscall"
)

const (
	base   = "/run/secrets/"
	server = "/app/openartifact"
	uid    = 10001
)

func refuse(reason string) {
	fmt.Fprintln(os.Stderr, "launcher refused:", reason)
	os.Exit(1)
}

func secret(name string, key bool) string {
	file, err := os.OpenFile(base+name, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		refuse(name)
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || info.Mode() != 0400 || info.Sys().(*syscall.Stat_t).Uid != uid {
		refuse(name)
	}
	raw, err := io.ReadAll(io.LimitReader(file, 1026))
	value := bytes.TrimSuffix(raw, []byte("\n"))
	if err != nil || len(value) < 12 || len(value) > 1024 {
		refuse(name)
	}
	for _, b := range value {
		if b < '!' || b > '~' {
			refuse(name)
		}
	}
	if key {
		if len(value) < 64 {
			refuse(name)
		}
		for _, b := range value {
			if !(b >= '0' && b <= '9' || b >= 'a' && b <= 'z' || b >= 'A' && b <= 'Z') {
				refuse(name)
			}
		}
	}
	return string(value)
}

func main() {
	if os.Geteuid() != uid || len(os.Args) != 1 {
		refuse("unexpected uid or arguments")
	}
	env := os.Environ()
	for _, setting := range env {
		name, value, _ := strings.Cut(setting, "=")
		switch name {
		case "OPENARTIFACT_ALLOW_PRIVATE_UPSTREAMS":
			if value != "true" {
				refuse("invalid private upstream setting")
			}
		case "HOME", "HOSTNAME", "PATH", "SSL_CERT_FILE", "OPENARTIFACT_SCANNER_CACHE_DIR",
			"OPENARTIFACT_ROLE", "SERVER_HOST", "SERVER_PORT", "BASE_URL",
			"DB_DRIVER", "DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_SSLMODE",
			"STORAGE_BACKEND", "STORAGE_PATH", "ALLOW_ANONYMOUS_READ":
		default:
			refuse("unexpected environment")
		}
	}
	secret("registry_admin_password", false)
	env = append(env,
		"OPENARTIFACT_BOOTSTRAP_ADMIN_PASSWORD_FILE="+base+"registry_admin_password",
		"DB_PASSWORD="+secret("registry_db_password", false),
		"OPENARTIFACT_SECRET_KEY="+secret("registry_storage_key", true),
		"AUTH_HMAC_KEY="+secret("registry_auth_hmac", true),
	)
	if err := syscall.Exec(server, []string{server}, env); err != nil {
		refuse("cannot start server")
	}
}
