package sandbox

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/open-agent-power/auto-research-agentarts/internal/domain"
)

func TestSharedBaseImagesMatchDomainAndDockerfiles(t *testing.T) {
	imgs := SharedBaseImages()
	domainImgs := domain.SharedSWEImages()
	if len(imgs) != 3 || len(domainImgs) != 3 {
		t.Fatalf("expected 3 shared images, got sandbox=%d domain=%d", len(imgs), len(domainImgs))
	}
	for i := range imgs {
		if imgs[i] != domainImgs[i] {
			t.Fatalf("mismatch at index %d: sandbox=%+v domain=%+v", i, imgs[i], domainImgs[i])
		}
		if !imgs[i].NetworkDisabled {
			t.Fatalf("shared image %s must specify NetworkDisabled=true", imgs[i].Stack)
		}
		dfPath, err := DockerfilePathForStack(filepath.Join("..", ".."), imgs[i].Stack)
		if err != nil {
			t.Fatalf("DockerfilePathForStack(%s) failed: %v", imgs[i].Stack, err)
		}
		raw, err := os.ReadFile(dfPath)
		if err != nil {
			t.Fatalf("expected Dockerfile at %s: %v", dfPath, err)
		}
		content := string(raw)
		if !strings.Contains(content, "USER 65532:65532") {
			t.Fatalf("Dockerfile %s must configure non-root USER 65532:65532", dfPath)
		}
		args, err := BuildArgs(imgs[i], dfPath, filepath.Dir(dfPath))
		if err != nil {
			t.Fatalf("BuildArgs(%s) failed: %v", imgs[i].Stack, err)
		}
		if args[0] != "build" || args[3] != imgs[i].ImageRef {
			t.Fatalf("unexpected BuildArgs: %v", args)
		}
	}

	aliases := map[string]string{
		"python":     "ar-base-python:3.12-slim",
		"py":         "ar-base-python:3.12-slim",
		"go":         "ar-base-go:1.26-alpine",
		"golang":     "ar-base-go:1.26-alpine",
		"javascript": "ar-base-node-playwright:22-bookworm",
		"typescript": "ar-base-node-playwright:22-bookworm",
		"ts":         "ar-base-node-playwright:22-bookworm",
	}
	for lang, wantRef := range aliases {
		spec, err := ImageForLanguage(lang)
		if err != nil || spec.ImageRef != wantRef {
			t.Fatalf("ImageForLanguage(%q) = %+v, err=%v; want %s", lang, spec, err, wantRef)
		}
	}
}
