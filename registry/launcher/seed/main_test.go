package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const filename = "demo-base-1.0.0.tar.gz"
const document = `{"collection_info":{"namespace":"demo","name":"base","version":"1.0.0","dependencies":{}}}`

func check(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func archive(t *testing.T, manifests ...string) []byte {
	var b bytes.Buffer
	g := gzip.NewWriter(&b)
	w := tar.NewWriter(g)
	for _, doc := range manifests {
		check(t, w.WriteHeader(&tar.Header{Name: "MANIFEST.json", Size: int64(len(doc))}))
		_, err := w.Write([]byte(doc))
		check(t, err)
	}
	check(t, w.WriteHeader(&tar.Header{Name: "opaque", Typeflag: tar.TypeSymlink, Linkname: "MANIFEST.json"}))
	check(t, w.Close())
	check(t, g.Close())
	return b.Bytes()
}

func TestMissingCurrent(t *testing.T) {
	root := t.TempDir()
	s, err := load(root)
	check(t, err)
	if len(s) != 1 || s["/health"] == nil {
		t.Fatal("expected health only")
	}
	check(t, os.Symlink(t.TempDir(), filepath.Join(root, "current")))
	if _, err := load(root); err == nil {
		t.Fatal("accepted directory symlink")
	}
}

func TestManifest(t *testing.T) {
	good := archive(t, document)
	if _, err := inspect(good, filename); err != nil {
		t.Fatal(err)
	}
	for name, raw := range map[string][]byte{
		"missing": archive(t), "duplicate": archive(t, document, document),
		"malformed": archive(t, "{"), "truncated": good[:len(good)-1],
		"identity":     archive(t, strings.Replace(document, "demo", "other", 1)),
		"dependencies": archive(t, strings.Replace(document, "{}", `{"bad":"*"}`, 1)),
		"bad operator": archive(t, strings.Replace(document, "{}", `{"demo.other":"!!1.0.0"}`, 1)),
		"oversize":     archive(t, document+strings.Repeat(" ", maxManifest)),
	} {
		if _, err := inspect(raw, filename); err == nil {
			t.Errorf("accepted %s", name)
		}
	}
}

func TestIncompleteOrInvalid(t *testing.T) {
	data := archive(t, document)
	row := fmt.Sprintf("%x  %s\n", sha256.Sum256(data), filename)
	for _, name := range []string{"missing sums", "missing archive", "bad hash", "bad name", "duplicate", "extra", "link", "link sums", "oversize"} {
		t.Run(name, func(t *testing.T) {
			root := t.TempDir()
			dir := filepath.Join(root, "current")
			check(t, os.Mkdir(dir, 0700))
			sums := filepath.Join(dir, "SHA256SUMS")
			file := filepath.Join(dir, filename)
			check(t, os.WriteFile(sums, []byte(row), 0600))
			check(t, os.WriteFile(file, data, 0600))
			switch name {
			case "missing sums":
				check(t, os.Remove(sums))
			case "missing archive":
				check(t, os.Remove(file))
			case "bad hash":
				check(t, os.WriteFile(file, []byte("mismatch"), 0600))
			case "bad name":
				check(t, os.WriteFile(sums, []byte(strings.Replace(row, filename, "../"+filename, 1)), 0600))
			case "duplicate":
				check(t, os.WriteFile(sums, []byte(row+row), 0600))
				check(t, os.WriteFile(file+".extra", data, 0600))
			case "extra":
				check(t, os.WriteFile(file+".extra", data, 0600))
			case "link", "link sums":
				if name == "link sums" {
					file = sums
				}
				dest := filepath.Join(root, "other")
				check(t, os.Rename(file, dest))
				check(t, os.Symlink(dest, file))
			case "oversize":
				check(t, os.Truncate(file, maxSet+1))
			}
			if _, err := load(root); err == nil {
				t.Fatal("accepted invalid snapshot")
			}
		})
	}
}

func TestImmutableSnapshot(t *testing.T) {
	root := t.TempDir()
	dir := filepath.Join(root, "current")
	check(t, os.Mkdir(dir, 0700))
	data := archive(t, document)
	check(t, os.WriteFile(filepath.Join(dir, filename), data, 0600))
	check(t, os.WriteFile(filepath.Join(dir, "SHA256SUMS"), fmt.Appendf(nil, "%x  %s\n", sha256.Sum256(data), filename), 0600))
	s, err := load(root)
	check(t, err)
	check(t, os.Rename(dir, filepath.Join(root, "previous")))
	w := httptest.NewRecorder()
	s.ServeHTTP(w, httptest.NewRequest(http.MethodGet, artifacts+filename, nil))
	if w.Code != 200 || !bytes.Equal(data, w.Body.Bytes()) {
		t.Fatal("lost verified bytes")
	}
}
