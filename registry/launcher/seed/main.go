// A read-only snapshot for an isolated Galaxy v3 proxy. Restart after changing the volume.
package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"regexp"
	"runtime/debug"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	maxSet      = 12 << 20
	maxExpanded = 256 << 20
	maxFiles    = 64
	maxManifest = 64 << 10
	origin      = "http://seed:8182"
	artifacts   = "/api/v3/artifacts/collections/"
	collections = "/api/v3/collections/"
)

var (
	checksum    = regexp.MustCompile(`^([0-9a-f]{64})  ([a-z_][a-z_0-9]*-[a-z_][a-z_0-9]*-(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.tar\.gz)$`)
	dependency  = regexp.MustCompile(`^[a-z_][a-z_0-9]*\.[a-z_][a-z_0-9]*$`)
	requirement = regexp.MustCompile(`^(\*|((?:==|!=|>=|<=|>|<)?[0-9]+(\.[0-9]+){0,2})(, *(?:==|!=|>=|<=|>|<)?[0-9]+(\.[0-9]+){0,2})*)$`)
	invalid     = errors.New("invalid seed set")
)

type collection struct {
	Namespace    string            `json:"namespace"`
	Name         string            `json:"name"`
	Version      string            `json:"version"`
	Dependencies map[string]string `json:"dependencies"`
}

// All paths are one component below an already opened directory. Never reopen a
// pathname to serve a request, even if the operator has since replaced the set.
func openAt(dir *os.File, name string, flags int) (*os.File, error) {
	fd, err := syscall.Openat(int(dir.Fd()), name, flags|syscall.O_NOFOLLOW|syscall.O_NONBLOCK|syscall.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	return os.NewFile(uintptr(fd), name), nil
}

func readFile(dir *os.File, name string, limit int) ([]byte, error) {
	f, err := openAt(dir, name, os.O_RDONLY)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() < 1 || info.Size() > int64(limit) {
		return nil, invalid
	}
	b := make([]byte, info.Size())
	if _, err := io.ReadFull(f, b); err != nil {
		return nil, err
	}
	if _, err := f.Read(make([]byte, 1)); err != io.EOF {
		return nil, invalid
	}
	return b, nil
}

// Follow no archive entries. Other members, including links, are opaque bytes.
func inspect(data []byte, filename string) (collection, error) {
	var manifest struct {
		Info collection `json:"collection_info"`
	}
	gz, err := gzip.NewReader(bytes.NewReader(data))
	if err != nil {
		return collection{}, invalid
	}
	defer gz.Close()
	stream := &io.LimitedReader{R: gz, N: maxExpanded + 1}
	tr := tar.NewReader(stream)
	found := false
	for {
		h, err := tr.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			return collection{}, invalid
		}
		if h.Name != "MANIFEST.json" {
			continue
		}
		if found || h.Typeflag != tar.TypeReg || h.Size > maxManifest {
			return collection{}, invalid
		}
		found = true
		raw, err := io.ReadAll(tr)
		if err != nil || json.Unmarshal(raw, &manifest) != nil {
			return collection{}, invalid
		}
	}
	// Finish the gzip stream so a truncated trailer or invalid CRC fails at startup.
	if _, err := io.Copy(io.Discard, stream); err != nil || stream.N == 0 {
		return collection{}, invalid
	}
	c := manifest.Info
	if !found || c.Namespace+"-"+c.Name+"-"+c.Version+".tar.gz" != filename || c.Dependencies == nil {
		return collection{}, invalid
	}
	for name, constraint := range c.Dependencies {
		if !dependency.MatchString(name) || !requirement.MatchString(constraint) {
			return collection{}, invalid
		}
	}
	return c, nil
}

type snapshot map[string][]byte

func (s snapshot) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		w.Header().Set("Allow", "GET, HEAD")
		w.WriteHeader(http.StatusMethodNotAllowed)
		return
	}
	path := r.URL.EscapedPath()
	b, ok := s[path]
	if !ok {
		http.NotFound(w, r)
		return
	}
	contentType := "application/json"
	if strings.HasPrefix(path, artifacts) {
		contentType = "application/octet-stream"
	}
	w.Header().Set("Content-Type", contentType)
	w.Header().Set("Content-Length", strconv.Itoa(len(b)))
	if r.Method == http.MethodGet {
		w.Write(b)
	}
}

func load(root string) (snapshot, error) {
	base, err := os.OpenFile(root, os.O_RDONLY|syscall.O_DIRECTORY|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return nil, err
	}
	defer base.Close()
	s := snapshot{"/health": []byte(`{"status":"ok"}`)}
	dir, err := openAt(base, "current", os.O_RDONLY|syscall.O_DIRECTORY)
	if errors.Is(err, os.ErrNotExist) {
		return s, nil
	}
	if err != nil {
		return nil, err
	}
	defer dir.Close()
	sums, err := readFile(dir, "SHA256SUMS", maxManifest)
	if err != nil {
		return nil, err
	}
	lines := strings.Split(strings.TrimSuffix(string(sums), "\n"), "\n")
	files, err := dir.Readdirnames(maxFiles + 2)
	if err != nil || len(lines) > maxFiles || len(files) != len(lines)+1 {
		return nil, invalid
	}
	remaining := maxSet
	lists := map[string][]map[string]string{}
	for _, line := range lines {
		fields := checksum.FindStringSubmatch(line)
		if fields == nil {
			return nil, invalid
		}
		digest, name := fields[1], fields[2]
		if s[artifacts+name] != nil {
			return nil, invalid
		}
		data, err := readFile(dir, name, remaining)
		if err != nil || fmt.Sprintf("%x", sha256.Sum256(data)) != digest {
			return nil, invalid
		}
		remaining -= len(data)
		c, err := inspect(data, name)
		if err != nil {
			return nil, err
		}
		path := collections + c.Namespace + "/" + c.Name + "/versions/"
		lists[path] = append(lists[path], map[string]string{"version": c.Version})
		detail, err := json.Marshal(map[string]any{
			"version": c.Version, "name": c.Name,
			"namespace":  map[string]string{"name": c.Namespace},
			"collection": map[string]string{"name": c.Name},
			"metadata":   map[string]any{"dependencies": c.Dependencies},
			"signatures": []string{}, "download_url": origin + artifacts + name,
			"artifact": map[string]any{"filename": name, "size": len(data), "sha256": digest},
		})
		if err != nil {
			return nil, err
		}
		s[artifacts+name], s[path+c.Version+"/"] = data, detail
	}
	for path, versions := range lists {
		list, err := json.Marshal(map[string]any{
			"meta":  map[string]int{"count": len(versions)},
			"links": map[string]any{"next": nil}, "data": versions,
		})
		if err != nil {
			return nil, err
		}
		s[path] = list
	}
	return s, nil
}

func main() {
	if len(os.Args) == 2 && os.Args[1] == "-healthcheck" {
		client := &http.Client{Timeout: 2 * time.Second, Transport: &http.Transport{}}
		resp, err := client.Get("http://127.0.0.1:8182/health")
		if err != nil || resp.StatusCode != http.StatusOK {
			fmt.Fprintln(os.Stderr, "seed health check failed")
			os.Exit(1)
		}
		resp.Body.Close()
		return
	}
	if len(os.Args) != 1 || os.Geteuid() != 10001 || os.Getegid() != 10001 {
		fmt.Fprintln(os.Stderr, "seed requires uid/gid 10001 and no arguments")
		os.Exit(1)
	}
	debug.SetMemoryLimit(40 << 20)
	s, err := load("/seed")
	if err != nil {
		fmt.Fprintln(os.Stderr, "missing seed mount or invalid current snapshot")
		os.Exit(1)
	}
	server := http.Server{
		Addr: ":8182", Handler: s, ReadTimeout: 5 * time.Second,
		WriteTimeout: 30 * time.Second, IdleTimeout: 15 * time.Second, MaxHeaderBytes: 8192,
	}
	if server.ListenAndServe() != nil {
		fmt.Fprintln(os.Stderr, "seed HTTP server stopped")
		os.Exit(1)
	}
}
